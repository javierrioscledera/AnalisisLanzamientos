# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Servidor local de la app: recibe el vídeo, lanza el análisis y guarda los resultados.

Solo escucha en este PC. El acceso desde el móvil se abre al pulsar el botón de la app y pide una clave.
"""
import datetime, hashlib, io, json, os, queue, re, secrets, shutil, socket, subprocess, sys, threading, time, uuid
from flask import Flask, abort, jsonify, make_response, redirect, request, send_from_directory

import entrenador, revision_claude

AQUI = os.path.dirname(os.path.abspath(__file__))
DATOS = os.environ.get('PESO_DATOS') or os.path.join(os.path.expanduser('~'), 'AnalisisPeso', 'lanzamientos')
CONFIG = os.path.join(DATOS, 'config.json')
PUERTO, PUERTO_MOVIL = int(os.environ.get('PESO_PUERTO', 8765)), int(os.environ.get('PESO_PUERTO_MOVIL', 8766))
SIN_VENTANA = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
VIDEO = {'.mp4', '.mov', '.m4v', '.avi', '.mkv', '.webm', '.3gp'}
EVENTOS = ('loff', 'ron', 'lon', 'suelta')
os.makedirs(DATOS, exist_ok=True)

app = Flask(__name__, static_folder=None)
app.config['MAX_CONTENT_LENGTH'] = 4 * 1024**3
cola, cerrojo, proceso = queue.Queue(), threading.RLock(), {'p': None}
movil = {'activo': False}


class ErrorAnalisis(Exception):
    pass


# ---------- datos en disco
def leer_json(p, defecto=None):
    try:
        with open(p, encoding='utf8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def guardar_json(p, d):
    with cerrojo:
        tmp = f'{p}.{uuid.uuid4().hex[:6]}'
        with open(tmp, 'w', encoding='utf8') as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        for i in range(10):                 # Windows bloquea el archivo si otro hilo lo está leyendo
            try:
                return os.replace(tmp, p)
            except PermissionError:
                time.sleep(.05)
        os.replace(tmp, p)


def carpeta(i):
    if not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{4}', i) or not os.path.isdir(os.path.join(DATOS, i)):
        abort(404)
    return os.path.join(DATOS, i)


def meta(i, **cambios):
    p = os.path.join(DATOS, i, 'meta.json')
    with cerrojo:
        m = leer_json(p, {})
        if cambios:
            m.update(cambios)
            guardar_json(p, m)
    return m


def dia_del_titulo(nombre):
    """Día que aparece en el título: «WhatsApp Video 2024-05-18 at…», «VID-20240518-WA0001», «18-05-2024»…"""
    for patron, orden in ((r'(?<!\d)(20\d\d)[-_. ]?(\d\d)[-_. ]?(\d\d)(?!\d)', (1, 2, 3)),
                          (r'(?<!\d)(\d\d?)[-_. ](\d\d?)[-_. ](20\d\d)(?!\d)', (3, 2, 1))):
        for g in re.finditer(patron, nombre):
            try:
                f = datetime.date(*(int(g[k]) for k in orden))
            except ValueError:
                continue
            if f <= datetime.date.today():
                return f.isoformat()
    return None


def dia_de(m):
    return m.get('dia') or dia_del_titulo(m['nombre']) or m['fecha'][:10]


def leer_dia(v):
    try:
        f = datetime.date.fromisoformat(str(v or ''))
    except ValueError:
        abort(make_response(jsonify(error='Indica de qué día es el lanzamiento.'), 400))
    if not datetime.date(2000, 1, 1) <= f <= datetime.date.today():
        abort(make_response(jsonify(error='El día no puede ser posterior a hoy.'), 400))
    return f.isoformat()


def ajuste_personal():
    """Corrige la caída estimada con las marcas reales del usuario: (factor, número de marcas).

    Parte de 1 y se acerca a la media real/estimada según se acumulan marcas (como si ya hubiera dos que aciertan),
    para que una sola medida no lo desvíe.
    """
    r = []
    for i in os.listdir(DATOS):
        d = os.path.join(DATOS, i)
        m, med = leer_json(os.path.join(d, 'meta.json')), leer_json(os.path.join(d, 'medidas.json'))
        if m and med and m.get('marca') and entrenador.salida_fiable(med, leer_json(os.path.join(d, 'eventos.json'), {})):
            x = m['marca'] / med['caida']['marca_estimada']
            if .75 < x < 1.25:
                r.append(x)
    return round((2 + sum(r)) / (2 + len(r)), 4), len(r)


def huella(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def config(**cambios):
    with cerrojo:
        c = leer_json(CONFIG, {})
        if 'clave' not in c or cambios:
            c.setdefault('clave', secrets.token_urlsafe(12))
            c.update(cambios)
            guardar_json(CONFIG, c)
    return c


# ---------- análisis (uno cada vez, en segundo plano)
FASES = {'rapida': ('Buscando el lanzamiento', 0, .2), 'fina': ('Midiendo tu postura', .2, .65),
         'peso': ('Siguiendo el peso', .65, .85), 'camara': ('Corrigiendo el movimiento de la cámara', .85, .95)}


def ejecutar(i, args):
    env = dict(os.environ, PYTHONUTF8='1', PYTHONUNBUFFERED='1')
    exe = os.path.join(os.path.dirname(sys.executable), 'python.exe')
    p = subprocess.Popen([exe if os.path.exists(exe) else sys.executable, *args], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding='utf8', errors='replace', env=env,
                         creationflags=SIN_VENTANA)
    proceso['p'] = p
    ult, lineas = 0, []
    for l in p.stdout:
        if l.startswith('@@'):
            _, fase, x = l.split()
            if time.time() - ult > .7 and fase in FASES:
                ult = time.time()
                txt, a, b = FASES[fase]
                meta(i, paso=txt, progreso=round(a + (b - a) * float(x), 3))
        else:
            lineas.append(l)
            if 'Descargando' in l:
                meta(i, paso='Descargando los modelos (solo la primera vez)')
    p.wait()
    proceso['p'] = None
    with open(os.path.join(DATOS, i, 'registro.txt'), 'a', encoding='utf8') as f:
        f.write(''.join(lineas) + '\n')
    if p.returncode:
        ult = next((l.strip() for l in reversed(lineas) if l.strip()), '')
        conocido = ult.startswith('No se')
        raise ErrorAnalisis(ult if conocido else 'El análisis ha fallado. Detalle: ' + ult[:200])


def analizar(i):
    m, d = meta(i), os.path.join(DATOS, i)
    args = [os.path.join(AQUI, 'motor', 'analizar.py'), os.path.join(d, m['video']), d, '--altura', str(m['altura'])]
    if m.get('fps_real'): args += ['--fps-real', str(m['fps_real'])]
    if m.get('centro'): args += ['--centro', str(m['centro'])]
    if m.get('marca'): args += ['--marca', str(m['marca'])]
    for k, v in (m.get('eventos_manual') or {}).items():
        args += [f'--{k}', str(v)]
    if m.get('peso_manual'):
        guardar_json(os.path.join(d, 'peso_manual.json'), m['peso_manual'])
        args += ['--balon-manual', os.path.join(d, 'peso_manual.json')]
    ejecutar(i, args)


def anotar(i, inf):
    """Guarda el informe y dibuja las fichas con sus textos."""
    d = os.path.join(DATOS, i)
    spec = leer_json(os.path.join(d, 'spec_base.json'))
    for k, (it, f) in enumerate(zip(spec['imagenes'], inf['fichas'])):
        it.update({c: f[c] for c in ('estado', 'haces', 'mejorar', 'bien', 'corto')}, marcas=entrenador.marcas(k))
    guardar_json(os.path.join(d, 'spec.json'), spec)
    sal = os.path.join(d, 'anotadas')
    shutil.rmtree(sal, ignore_errors=True)
    ejecutar(i, [os.path.join(AQUI, 'motor', 'anotar.py'), os.path.join(d, 'spec.json'), sal])
    guardar_json(os.path.join(d, 'informe.json'), inf)


def informe_automatico(i):
    d = os.path.join(DATOS, i)
    meta(i, paso='Escribiendo el informe', progreso=.97)
    anotar(i, entrenador.informe(leer_json(os.path.join(d, 'medidas.json')), leer_json(os.path.join(d, 'eventos.json')),
                                 meta(i)['altura']))


def con_claude(i):
    d, m = os.path.join(DATOS, i), meta(i)
    ev = leer_json(os.path.join(d, 'eventos.json'))
    if not m.get('eventos_manual'):         # si ya los corrigió el usuario, se respetan
        meta(i, paso='Claude revisa los apoyos', progreso=.15)
        r = revision_claude.revisar_eventos(d, ev)
        nuevos = {k: r[k] for k in EVENTOS if r[k] != ev.get(k) and r[k] > 0}
        val = {**ev, **nuevos}
        if nuevos and (val['loff'] or 0) < val['lon'] and val['ron'] < val['lon'] < val['suelta']:
            meta(i, eventos_manual={k: val[k] for k in EVENTOS if val.get(k)}, paso='Recalculando', progreso=.4)
            try:
                analizar(i)
            except ErrorAnalisis:
                meta(i, eventos_manual=None)
                analizar(i)
            informe_automatico(i)
            ev = leer_json(os.path.join(d, 'eventos.json'))
    meta(i, paso='Claude escribe el informe', progreso=.55)
    med = leer_json(os.path.join(d, 'medidas.json'))
    inf = revision_claude.redactar(d, med, ev, leer_json(os.path.join(d, 'spec_base.json'))['imagenes'], m['altura'])
    for e in inf['errores']:
        e['nivel'] = 'principal'
    inf.update(autor='claude', dudas=entrenador.dudas(med, ev))
    anotar(i, inf)


def trabajador():
    while True:
        i, tipo = cola.get()
        if not os.path.isdir(os.path.join(DATOS, i)):
            continue
        meta(i, estado='analizando', error=None, progreso=0, paso='Preparando')
        tiene = os.path.exists(os.path.join(DATOS, i, 'informe.json'))
        try:
            if tipo == 'claude':
                con_claude(i)
            else:
                analizar(i)
                informe_automatico(i)
            meta(i, estado='listo', progreso=1, paso='', version=int(time.time()))
        except (ErrorAnalisis, revision_claude.ErrorClaude) as e:
            meta(i, estado='listo' if tiene else 'error', error=str(e), version=int(time.time()))
        except Exception as e:
            import traceback
            with open(os.path.join(DATOS, i, 'registro.txt'), 'a', encoding='utf8') as f:
                traceback.print_exc(file=f)
            meta(i, estado='listo' if tiene else 'error', error=f'Error inesperado: {e}', version=int(time.time()))


def encolar(i, tipo='analisis'):
    meta(i, estado='en cola', error=None, progreso=0, paso='En cola')
    cola.put((i, tipo))


# ---------- acceso
def es_local():
    return request.environ.get('SERVER_PORT') == str(PUERTO)


@app.before_request
def proteger():
    if es_local():
        # solo nombres locales: evita que una web cualquiera use la app a través del navegador
        if request.host not in (f'127.0.0.1:{PUERTO}', f'localhost:{PUERTO}'):
            abort(403)
    else:
        if not movil['activo']:
            abort(403)
        k, clave = request.args.get('k', ''), config()['clave']
        if request.path == '/' and secrets.compare_digest(k.encode(), clave.encode()):
            r = make_response(redirect('/'))
            r.set_cookie('clave', clave, max_age=365 * 86400, httponly=True, samesite='Lax')
            return r
        if not secrets.compare_digest(request.cookies.get('clave', '').encode(), clave.encode()):
            return 'Escanea el código QR que muestra la app del PC para entrar.', 403
    if request.method != 'GET' and request.headers.get('X-App') != '1':
        abort(403)


@app.after_request
def cabeceras(r):
    r.headers['X-Content-Type-Options'] = 'nosniff'
    r.headers['X-Frame-Options'] = 'DENY'
    return r


# ---------- páginas y API
@app.get('/')
def inicio():
    return send_from_directory(os.path.join(AQUI, 'web'), 'index.html', max_age=0)


@app.get('/web/<path:p>')
def web(p):
    return send_from_directory(os.path.join(AQUI, 'web'), p, max_age=0)


@app.get('/archivos/<i>/<path:p>')
def archivos(i, p):
    if not re.fullmatch(r'(video\.\w+|trayectoria\.jpg|hoja_eventos\.jpg|anotadas/[\w.]+|esqueleto/[fp]_\d+\.jpg)', p):
        abort(404)
    return send_from_directory(carpeta(i), p, conditional=True, max_age=0)


def numero(v, a, b, nombre, entero=False):
    if v in (None, ''):
        return None
    try:
        x = float(str(v).replace(',', '.'))
    except ValueError:
        abort(make_response(jsonify(error=f'{nombre}: no es un número.'), 400))
    if not a <= x <= b:
        abort(make_response(jsonify(error=f'{nombre}: tiene que estar entre {a} y {b}.'), 400))
    return int(x) if entero else x


def parametros(med, ev, apoyos_ok):
    """Medidas para comparar entrenamientos. Las que no son fiables en este vídeo van a None."""
    f, lat = med.get('fases', {}), entrenador.lateral(ev) and apoyos_ok
    n = lambda k: f.get(k) if lat and f.get(k) is not None and f.get(k) == f.get(k) else None
    k0, kmin, sub = n('rodilla_izq_en_Lon'), n('rodilla_izq_min_Lon_a_salida'), n('subida_cadera_antes_de_Lon_m')
    return dict(rodilla=n('rodilla_der_en_Lon'), recorrido=n('recorrido_mano_m'),
                cede=None if None in (k0, kmin) else round(max(0, k0 - kmin), 1), subida=None if sub is None else round(sub * 100, 1))


@app.get('/api/lanzamientos')
def lista():
    res, k = [], ajuste_personal()[0]
    for i in sorted(os.listdir(DATOS), reverse=True):
        m = leer_json(os.path.join(DATOS, i, 'meta.json'))
        if not m:
            continue
        med = leer_json(os.path.join(DATOS, i, 'medidas.json')) or {}
        s, f, inf = med.get('salida', {}), med.get('fases', {}), leer_json(os.path.join(DATOS, i, 'informe.json')) or {}
        ev = leer_json(os.path.join(DATOS, i, 'eventos.json'), {})
        fiable, t = bool(s) and entrenador.salida_fiable(med, ev), f.get('t_Ron_Lon')
        ev['manual'] = ev.get('manual') or bool(m.get('eventos_manual'))
        res.append(dict(parametros(med, ev, entrenador.tiempo_fiable(t, ev)), lateral=bool(med) and entrenador.lateral(ev), mejor=bool(m.get('mejor')),
                        id=i, nombre=m['nombre'], fecha=m['fecha'], dia=dia_de(m), estado=m['estado'], marca=m.get('marca'),
                        t=t if entrenador.tiempo_fiable(t, ev) else None, v=s.get('v') if fiable else None, angulo=s.get('angulo') if fiable else None,
                        caida=round(med['caida']['marca_estimada'] * k, 2) if fiable else None,
                        foco=(inf.get('errores') or [{}])[0].get('titulo')))
    return jsonify(res)


@app.post('/api/lanzamientos')
def nuevo():
    v = request.files.get('video')
    ext = os.path.splitext(v.filename or '')[1].lower() if v else ''
    if ext not in VIDEO:
        return jsonify(error='Elige un vídeo (mp4, mov, avi, mkv, webm o 3gp).'), 400
    altura = numero(request.form.get('altura'), 1.2, 2.3, 'Estatura') or 1.8
    fps = numero(request.form.get('fps_real'), 10, 1000, 'Imágenes por segundo')
    marca = numero(request.form.get('marca'), 1, 25, 'Marca')
    dia = leer_dia(request.form.get('dia'))
    i = time.strftime('%Y%m%d-%H%M%S-') + secrets.token_hex(2)
    d = os.path.join(DATOS, i)
    os.makedirs(d)
    v.save(os.path.join(d, 'video' + ext))
    h = huella(os.path.join(d, 'video' + ext))
    for j in os.listdir(DATOS):             # el mismo archivo con otro nombre (WhatsApp lo hace al reenviar)
        o = leer_json(os.path.join(DATOS, j, 'meta.json'))
        if o and j != i and 'huella' not in o and os.path.exists(os.path.join(DATOS, j, o['video'])):
            o = meta(j, huella=huella(os.path.join(DATOS, j, o['video'])))
        if o and j != i and o.get('huella') == h:
            shutil.rmtree(d)
            return jsonify(error=f'Este vídeo ya está analizado como «{o["nombre"]}».', repetido=j), 409
    meta(i, huella=h, dia=dia, nombre=os.path.splitext(v.filename)[0][:80], fecha=time.strftime('%Y-%m-%dT%H:%M'), video='video' + ext,
         altura=altura, fps_real=fps, marca=marca)
    encolar(i)
    return jsonify(id=i)


def cuerpos(d):
    """Dónde está el atleta en cada fotograma: [centro x, pies, alto] en píxeles, para ampliar las imágenes."""
    import csv
    r = {}
    with open(os.path.join(d, 'kp.csv'), encoding='utf8') as f:
        for x in csv.DictReader(f):
            ys = [float(v) for k, v in x.items() if k.endswith('_y')]
            xs = [float(x[k]) for k in ('lhip_x', 'rhip_x', 'lank_x', 'rank_x')]
            r[int(x['frame'])] = [round((min(xs) + max(xs)) / 2), round(max(ys)), round(max(ys) - min(ys))]
    return r


@app.get('/api/lanzamientos/<i>')
def detalle(i):
    d = carpeta(i)
    m = meta(i)
    r = dict(id=i, meta=dict(m, dia=dia_de(m)), local=es_local())
    inf = leer_json(os.path.join(d, 'informe.json'))
    if inf and r['meta']['estado'] == 'listo':      # mientras recalcula, los archivos están a medio escribir
        med = leer_json(os.path.join(d, 'medidas.json'))
        spec = leer_json(os.path.join(d, 'spec_base.json'))
        an = os.path.join(d, 'anotadas')
        k, n = ajuste_personal()
        c = med['caida']
        c.update(marca_estimada=round(c['marca_estimada'] * k, 2), intervalo_90=[round(x * k, 2) for x in c['intervalo_90']],
                 marca_real=m.get('marca'), diferencia_con_real=m.get('marca') and round(c['marca_estimada'] * k - m['marca'], 2), marcas_usadas=n)
        r.update(cuerpos=cuerpos(d), informe=inf, eventos=leer_json(os.path.join(d, 'eventos.json')),
                 medidas={k: med.get(k) for k in ('info', 'escala', 'salida', 'fases', 'caida', 'y_si', 'referencia_altura_salida')},
                 salida_fiable=entrenador.salida_fiable(med, leer_json(os.path.join(d, 'eventos.json'))),
                 fichas=[dict(titulo=x['titulo'], frame=x['frame']) for x in spec['imagenes']],
                 imagenes=sorted(os.listdir(an)) if os.path.isdir(an) else [],
                 trayectoria=os.path.exists(os.path.join(d, 'trayectoria.jpg')),
                 fotogramas=sorted(int(x[2:-4]) for x in os.listdir(os.path.join(d, 'esqueleto')) if x.startswith('p_')))
    return jsonify(r)


@app.post('/api/lanzamientos/<i>/recalcular')
def recalcular(i):
    d, b = carpeta(i), request.get_json()
    if meta(i)['estado'] in ('analizando', 'en cola'):
        return jsonify(error='Este lanzamiento ya se está analizando.'), 409
    c, antes = {}, meta(i)
    if 'dia' in b: c['dia'] = leer_dia(b['dia'])
    if 'altura' in b: c['altura'] = numero(b['altura'], 1.2, 2.3, 'Estatura') or 1.8
    if 'marca' in b: c['marca'] = numero(b['marca'], 1, 25, 'Marca')
    if 'eventos' in b:
        e = {k: numero(b['eventos'].get(k), 1, 10**6, k, True) for k in EVENTOS}
        e = {k: v for k, v in e.items() if v}
        if not {'ron', 'lon', 'suelta'} <= set(e) or not e['ron'] < e['lon'] < e['suelta']:
            return jsonify(error='El orden debe ser: apoya el derecho, apoya el izquierdo y salida del peso.'), 400
        c['eventos_manual'] = e
    if 'peso' in b:
        pts = [[int(p[0]), float(p[1]), float(p[2])] for p in b['peso']]
        if pts and len(pts) < 4:
            return jsonify(error='Marca el peso en al menos 4 fotogramas.'), 400
        c['peso_manual'] = sorted(pts) or None
    if 'fps_real' in b or 'segundo' in b:
        v, nuevo_ = meta(i), {}
        if 'fps_real' in b:
            nuevo_['fps_real'] = numero(b['fps_real'], 10, 1000, 'Imágenes por segundo')
        if 'segundo' in b:
            import cv2
            cap = cv2.VideoCapture(os.path.join(d, v['video']))
            nuevo_['centro'] = max(1, round(numero(b['segundo'], 0, 36000, 'Segundo') * (cap.get(cv2.CAP_PROP_FPS) or 30)))
            cap.release()
        if any(v.get(k) != x for k, x in nuevo_.items()):   # cambia el tramo analizado: hay que empezar de cero
            c.update(nuevo_, eventos_manual=None, peso_manual=None)
            for x in os.listdir(d):
                if x not in ('meta.json', v['video']):
                    q = os.path.join(d, x)
                    shutil.rmtree(q, ignore_errors=True) if os.path.isdir(q) else os.remove(q)
    meta(i, **c)
    if set(c) <= {'dia', 'marca', 'altura', 'fps_real'} and all(antes.get(k) == c[k] for k in c if k not in ('dia', 'marca')):
        return jsonify(ok=True)             # el día y la marca no cambian las medidas: se conserva el informe
    encolar(i)
    return jsonify(ok=True)


@app.post('/api/lanzamientos/<i>/mejor')
def elegir_mejor(i):
    """Elige a mano el lanzamiento que representa al día (o vuelve a la elección automática)."""
    carpeta(i)
    si, dia = bool(request.get_json().get('mejor')), dia_de(meta(i))
    for j in os.listdir(DATOS):
        o = leer_json(os.path.join(DATOS, j, 'meta.json'))
        if o and dia_de(o) == dia and (o.get('mejor') or j == i):
            meta(j, mejor=si and j == i)
    return jsonify(ok=True)


@app.post('/api/lanzamientos/<i>/claude')
def claude(i):
    d = carpeta(i)
    if meta(i)['estado'] != 'listo' or not os.path.exists(os.path.join(d, 'informe.json')):
        return jsonify(error='Espera a que termine el análisis.'), 409
    if not revision_claude.conectado():
        return jsonify(error='sin_sesion', instalado=bool(revision_claude.programa())), 409
    encolar(i, 'claude')
    return jsonify(ok=True)


@app.delete('/api/lanzamientos/<i>')
def borrar(i):
    d = carpeta(i)
    if meta(i)['estado'] in ('analizando', 'en cola'):
        return jsonify(error='Espera a que termine el análisis para borrarlo.'), 409
    shutil.rmtree(d)
    return jsonify(ok=True)


@app.post('/api/lanzamientos/<i>/abrir')
def abrir(i):
    if not es_local():
        abort(403)
    os.startfile(carpeta(i))
    return jsonify(ok=True)


# ---------- móvil
def ip_local():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('192.0.2.1', 9))         # no envía nada: solo pregunta qué red se usaría
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


@app.post('/api/movil')
def abrir_movil():
    if not es_local():
        abort(403)
    if not request.get_json().get('activo'):
        movil['activo'] = False
        return jsonify(activo=False)
    ip = ip_local()
    if not ip:
        return jsonify(error='El PC no está conectado a ninguna red.'), 400
    if not movil.get('servidor'):
        from waitress import create_server
        try:
            movil['servidor'] = create_server(app, host='0.0.0.0', port=PUERTO_MOVIL, threads=8,
                                              max_request_body_size=4 * 1024**3)
        except OSError:
            return jsonify(error=f'El puerto {PUERTO_MOVIL} está ocupado.'), 500
        threading.Thread(target=movil['servidor'].run, daemon=True).start()
    movil['activo'] = True
    import segno
    url, b = f'http://{ip}:{PUERTO_MOVIL}/?k={config()["clave"]}', io.BytesIO()
    segno.make(url).save(b, kind='svg', scale=6, border=2, dark='#111', light='#fff', xmldecl=False)
    return jsonify(activo=True, direccion=f'http://{ip}:{PUERTO_MOVIL}', qr=b.getvalue().decode())


def arrancar():
    """Prepara los datos y sirve la app en este PC (bloquea)."""
    from waitress import serve
    for i in os.listdir(DATOS):             # análisis que quedaron a medias al cerrar la app
        m = leer_json(os.path.join(DATOS, i, 'meta.json'))
        if m and m.get('estado') in ('analizando', 'en cola'):
            encolar(i)
    threading.Thread(target=trabajador, daemon=True).start()
    serve(app, host='127.0.0.1', port=PUERTO, threads=8, max_request_body_size=4 * 1024**3)


def parar():
    if proceso['p']:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(proceso['p'].pid)], capture_output=True, creationflags=SIN_VENTANA)


if __name__ == '__main__':
    arrancar()
