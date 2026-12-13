# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Servidor local de la app: recibe el vídeo, lanza el análisis y guarda los resultados.

Solo escucha en este PC.
"""
import csv, datetime, glob, hashlib, json, os, queue, re, secrets, shutil, subprocess, sys, threading, time, uuid
from flask import Flask, abort, jsonify, make_response, request, send_from_directory

import comparador, entrenador, entrenador_disco, revision_claude

AQUI = os.path.dirname(os.path.abspath(__file__))
DATOS = os.environ.get('PESO_DATOS') or os.path.join(os.path.expanduser('~'), 'AnalisisPeso', 'lanzamientos')
PUERTO = int(os.environ.get('PESO_PUERTO', 8765))
SIN_VENTANA = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
VIDEO = {'.mp4', '.mov', '.m4v', '.avi', '.mkv', '.webm', '.3gp'}
EVENTOS = ('loff', 'ron', 'lon', 'suelta')
MODALIDADES = ('peso', 'disco')
APOYOS, LADOS = ('dos', 'uno', 'ninguno'), ('diestro', 'zurdo')
NULOS = ('sector', 'circulo')
os.makedirs(DATOS, exist_ok=True)

app = Flask(__name__, static_folder=None)
app.config['MAX_CONTENT_LENGTH'] = 4 * 1024**3
cola, cerrojo, proceso = queue.Queue(), threading.RLock(), {'p': None}


class ErrorAnalisis(Exception):
    pass


# ---------- datos en disco
def leer_json(p, defecto=None):
    try:
        with open(p, encoding='utf8') as f:
            return json.load(f, parse_constant=lambda _: None)     # NaN (punto que no se ve) → sin dato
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


def es_disco(m):
    return m.get('modalidad') == 'disco'        # los lanzamientos de antes de añadir el disco no lo llevan: son de peso


def motor(m):
    # se ejecuta directamente la skill, sin copia: así la app y la skill son siempre iguales
    return os.path.join(AQUI, '..', 'skill', 'analisis-tecnica-disco' if es_disco(m) else 'analisis-tecnica-peso', 'scripts')


def version_motor():
    """Identifica la versión de la skill de peso: lo calculado con otra no se puede aprovechar ni mezclar."""
    h = hashlib.sha256()
    for p in sorted(glob.glob(os.path.join(motor({}), '*.py'))):
        with open(p, 'rb') as f:
            h.update(f.read().replace(b'\r\n', b'\n'))
    return h.hexdigest()[:12]


def eventos_de(m):
    return ('roff',) + EVENTOS if es_disco(m) else EVENTOS


def opcion(v, validas, nombre):
    if v and v not in validas:
        abort(make_response(jsonify(error=f'{nombre}: opción desconocida.'), 400))
    return v or None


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


def leer_nulo(v):
    if v and v not in NULOS:
        abort(make_response(jsonify(error='Tipo de nulo desconocido.'), 400))
    return v or None


def calibracion(i):
    """Pares estimada:real para la skill: los que ya trae y los de los lanzamientos nuevos con marca real (None si no hay nuevos).

    La distancia medida de un nulo también vale: el peso llegó hasta ahí.
    """
    casos = leer_json(os.path.join(motor({}), '..', 'references', 'casos_prueba.json'), {})
    pares, nuevos, v = casos.get('calibracion_actual', {}).get('pares', []), [], version_motor()
    ya = [tuple(map(float, p.split(':'))) for p in pares]
    for j in os.listdir(DATOS):
        d = os.path.join(DATOS, j)
        m, med = leer_json(os.path.join(d, 'meta.json')), leer_json(os.path.join(d, 'medidas.json'))
        if j == i or not m or not med or es_disco(m) or not m.get('marca') or m.get('motor') != v:
            continue
        if entrenador.salida_fiable(med, leer_json(os.path.join(d, 'eventos.json'), {})) and not med['caida'].get('orientativa'):
            e, r = med['caida']['marca_estimada'], m['marca']
            if .75 < r / e < 1.25 and not any(abs(r - y) < .01 and abs(e / x - 1) < .05 for x, y in ya):
                nuevos.append(f'{e}:{r}')
    return ','.join(pares + nuevos) if nuevos else None


def huella(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


# ---------- análisis (uno cada vez, en segundo plano)
FASES = {'rapida': ('Buscando el lanzamiento', 0, .2), 'fina': ('Midiendo tu postura', .2, .65),
         'peso': ('Siguiendo el peso', .65, .85), 'disco': ('Siguiendo el disco', .7, .95), 'camara': ('Corrigiendo el movimiento de la cámara', .85, .95)}
FASES_PESO = dict(FASES, rapida=('Buscando el lanzamiento', 0, .1), fina=('Midiendo tu postura', .1, .75),
                  camara=('Corrigiendo el movimiento de la cámara', .75, .85), peso=('Siguiendo el peso', .85, .95))


def ejecutar(i, args):
    env = dict(os.environ, PYTHONUTF8='1', PYTHONUNBUFFERED='1', ANALISIS_PROGRESO='1')
    exe = os.path.join(os.path.dirname(sys.executable), 'python.exe')
    p = subprocess.Popen([exe if os.path.exists(exe) else sys.executable, *args], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding='utf8', errors='replace', env=env,
                         creationflags=SIN_VENTANA)
    proceso['p'] = p
    ult, lineas, disco, tope = 0, [], es_disco(meta(i)), 0
    for l in p.stdout:
        if l.startswith('@@'):
            _, fase, x = l.split()
            if fase == 'peso' and disco:
                fase = 'disco'
            if time.time() - ult > .7 and fase in FASES:
                ult = time.time()
                txt, a, b = (FASES if disco else FASES_PESO)[fase]
                v = round(a + (b - a) * float(x), 3)
                tope = v if disco else max(tope, v)     # en peso la cámara y el peso se miran en varias tandas
                meta(i, paso=txt, progreso=tope)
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


def apartar(i):
    """Guarda en _anterior lo calculado con otra versión de la skill, para empezar de cero sin perderlo si falla."""
    d = os.path.join(DATOS, i)
    v, seguir = os.path.join(d, '_anterior'), {'meta.json', 'registro.txt', '_anterior', meta(i)['video']}
    primera = not os.path.isdir(v)              # si ya existe, la app se cerró a medias: lo de fuera está incompleto
    os.makedirs(v, exist_ok=True)
    for x in os.listdir(d):
        p = os.path.join(d, x)
        if x in seguir: continue
        if primera: shutil.move(p, v)
        elif os.path.isdir(p): shutil.rmtree(p)
        else: os.remove(p)


def analizar(i):
    if es_disco(meta(i)):
        return medir(i)
    d, v = os.path.join(DATOS, i), version_motor()
    ant = os.path.join(d, '_anterior')
    if meta(i).get('motor') == v:
        return medir(i)
    apartar(i)
    try:
        medir(i)
    except Exception:
        apartar(i)                              # quita lo que haya quedado a medias y vuelve a lo anterior
        for x in os.listdir(ant):
            shutil.move(os.path.join(ant, x), d)
        os.rmdir(ant)
        raise
    meta(i, motor=v)
    shutil.rmtree(ant, ignore_errors=True)


def medir(i):
    m, d = meta(i), os.path.join(DATOS, i)
    args = [os.path.join(motor(m), 'analizar.py') if es_disco(m) else os.path.join(AQUI, 'ejecutar_peso.py'), os.path.join(d, m['video']), d, '--altura', str(m['altura'])]
    if m.get('fps_real'): args += ['--fps-real', str(m['fps_real'])]
    if m.get('centro'): args += ['--centro', str(m['centro'])]
    if m.get('marca'): args += ['--marca', str(m['marca'])]
    for k, v in (m.get('eventos_manual') or {}).items():
        args += [f'--{k}', str(v)]
    if m.get('peso_manual'):
        guardar_json(os.path.join(d, 'peso_manual.json'), m['peso_manual'])
        args += ['--disco-manual' if es_disco(m) else '--balon-manual', os.path.join(d, 'peso_manual.json')]
    if es_disco(m):
        if m.get('apoyo_salida'): args += ['--apoyo-salida', m['apoyo_salida']]
        if m.get('lado'): args.append('--' + m['lado'])
    else:
        cal = calibracion(i)
        if cal: args += ['--calibracion', cal]
    ejecutar(i, args)
    if es_disco(m):                         # el motor de disco lo deja todo en medidas.json
        ev = leer_json(os.path.join(d, 'medidas.json'))['eventos']
        guardar_json(os.path.join(d, 'eventos.json'), dict(ev, manual=bool(m.get('eventos_manual'))))


def puntos_vistos(d):
    """Puntos del cuerpo que la skill da por buenos en cada fotograma (los tapados o dudosos quedan vacíos)."""
    with open(os.path.join(d, 'kp.csv'), encoding='utf8') as f:
        return {int(x['frame']): {k[:-2] for k, v in x.items() if k.endswith('_x') and v} for x in csv.DictReader(f)}


def anotar(i, inf):
    """Guarda el informe y dibuja las fichas con sus textos."""
    d = os.path.join(DATOS, i)
    spec, m = leer_json(os.path.join(d, 'spec_base.json')), meta(i)
    vistos = None if es_disco(m) else puntos_vistos(d)
    for k, (it, f) in enumerate(zip(spec['imagenes'], inf['fichas'])):
        it.update({c: f[c] for c in ('estado', 'haces', 'mejorar', 'bien', 'corto')})
        if not es_disco(m):                 # en disco se dejan las marcas que pone la skill
            it['marcas'] = [x for x in entrenador.marcas(k) if set(x.get('puntos') or [x['en']]) <= vistos[it['frame']]]
    guardar_json(os.path.join(d, 'spec.json'), spec)
    sal = os.path.join(d, 'anotadas')
    shutil.rmtree(sal, ignore_errors=True)
    ejecutar(i, [os.path.join(motor(m), 'anotar.py'), os.path.join(d, 'spec.json'), sal])
    guardar_json(os.path.join(d, 'informe.json'), inf)


def informe_automatico(i):
    d = os.path.join(DATOS, i)
    meta(i, paso='Escribiendo el informe', progreso=.97)
    if es_disco(meta(i)):
        return anotar(i, entrenador_disco.informe(leer_json(os.path.join(d, 'medidas.json')), leer_json(os.path.join(d, 'tipo.json'))))
    anotar(i, entrenador.informe(leer_json(os.path.join(d, 'medidas.json')), leer_json(os.path.join(d, 'eventos.json')),
                                 meta(i)['altura']))


def con_claude(i):
    d, m = os.path.join(DATOS, i), meta(i)
    if not es_disco(m) and m.get('motor') != version_motor():
        analizar(i)
        informe_automatico(i)
        m = meta(i)
    ev, disco, evs = leer_json(os.path.join(d, 'eventos.json')), es_disco(m), eventos_de(m)
    if not m.get('eventos_manual'):         # si ya los corrigió el usuario, se respetan
        meta(i, paso='Claude revisa los apoyos', progreso=.15)
        r = revision_claude.revisar_eventos(d, ev, disco)
        nuevos = {k: r[k] for k in evs if r[k] != ev.get(k) and r[k] > 0}
        val = {**ev, **nuevos}
        ap = r.get('apoyo_salida') if disco and not m.get('apoyo_salida') else None
        if ap:
            meta(i, apoyo_salida=ap)
        if (nuevos or ap) and (val['loff'] or 0) < val['lon'] and (val.get('ron') or 0) < val['lon'] < val['suelta'] and (val.get('roff') or 0) < (val.get('ron') or 1):
            meta(i, eventos_manual={k: val[k] for k in evs if val.get(k)}, paso='Recalculando', progreso=.4)
            try:
                analizar(i)
            except ErrorAnalisis:
                meta(i, eventos_manual=None)
                analizar(i)
            informe_automatico(i)
            ev = leer_json(os.path.join(d, 'eventos.json'))
    meta(i, paso='Claude escribe el informe', progreso=.55)
    med = leer_json(os.path.join(d, 'medidas.json'))
    inf = revision_claude.redactar(d, med, ev, leer_json(os.path.join(d, 'spec_base.json'))['imagenes'], m['altura'],
                                   leer_json(os.path.join(d, 'tipo.json')), disco)
    for e in inf['errores']:
        e['nivel'] = 'principal'
    inf.update(autor='claude', dudas=entrenador_disco.dudas(med) if disco else entrenador.dudas(med, ev))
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
                if meta(i).get('pedir_claude'):     # lo pidió al adjuntar el vídeo
                    tiene = True                    # si Claude falla, se queda el informe automático
                    try:
                        if not revision_claude.conectado():
                            raise revision_claude.ErrorClaude('No se ha podido revisar con Claude porque falta iniciar sesión. '
                                                              'El informe es el automático.')
                        con_claude(i)
                    finally:                        # si se cierra la app a medias, sigue pedido y se retoma al abrirla
                        meta(i, pedir_claude=None)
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
@app.before_request
def proteger():
    # solo nombres locales: evita que una web cualquiera use la app a través del navegador
    if request.host not in (f'127.0.0.1:{PUERTO}', f'localhost:{PUERTO}'):
        abort(403)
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
    res = []
    for i in sorted(os.listdir(DATOS), reverse=True):
        m = leer_json(os.path.join(DATOS, i, 'meta.json'))
        if not m:
            continue
        med = leer_json(os.path.join(DATOS, i, 'medidas.json')) or {}
        s, f, inf = med.get('salida', {}), med.get('fases', {}), leer_json(os.path.join(DATOS, i, 'informe.json')) or {}
        ev = leer_json(os.path.join(DATOS, i, 'eventos.json'), {})
        base = dict(modalidad=m.get('modalidad', 'peso'), mejor=bool(m.get('mejor')), id=i, nombre=m['nombre'], fecha=m['fecha'], dia=dia_de(m), estado=m['estado'],
                    marca=m.get('marca'), nulo=m.get('nulo'), foco=(inf.get('errores') or [{}])[0].get('titulo'))
        if es_disco(m):
            if med:                         # a medias de un recálculo puede faltar
                base.update(entrenador_disco.resumen(med), tipo=(leer_json(os.path.join(DATOS, i, 'tipo.json')) or {}).get('tipo'))
            res.append(base)
            continue
        fiable, t = bool(s) and entrenador.salida_fiable(med, ev), f.get('t_Ron_Lon')
        ev['manual'] = ev.get('manual') or bool(m.get('eventos_manual'))
        res.append(dict(base, **parametros(med, ev, entrenador.tiempo_fiable(t, ev)), lateral=bool(med) and entrenador.lateral(ev),
                        t=t if entrenador.tiempo_fiable(t, ev) else None, v=s.get('v') if fiable else None, angulo=s.get('angulo') if fiable else None,
                        caida=entrenador.caida(med)['marca_estimada'] if fiable else None))
    return jsonify(res)


@app.post('/api/lanzamientos')
def nuevo():
    v = request.files.get('video')
    ext = os.path.splitext(v.filename or '')[1].lower() if v else ''
    if ext not in VIDEO:
        return jsonify(error='Elige un vídeo (mp4, mov, avi, mkv, webm o 3gp).'), 400
    altura = numero(request.form.get('altura'), 1.2, 2.3, 'Estatura') or 1.8
    fps = numero(request.form.get('fps_real'), 10, 1000, 'Imágenes por segundo')
    marca = numero(request.form.get('marca'), 1, 90, 'Marca')
    modalidad, lado = opcion(request.form.get('modalidad'), MODALIDADES, 'Modalidad') or 'peso', opcion(request.form.get('lado'), LADOS, 'Lanzador')
    dia, nulo = leer_dia(request.form.get('dia')), leer_nulo(request.form.get('nulo'))
    i = time.strftime('%Y%m%d-%H%M%S-') + secrets.token_hex(2)
    d = os.path.join(DATOS, i)
    os.makedirs(d)
    v.save(os.path.join(d, 'video' + ext))
    h = huella(os.path.join(d, 'video' + ext))
    for j in os.listdir(DATOS):             # el mismo archivo con otro nombre (WhatsApp lo hace al reenviar)
        o = leer_json(os.path.join(DATOS, j, 'meta.json'))
        if o and j != i and 'huella' not in o and os.path.exists(os.path.join(DATOS, j, o['video'])):
            o = meta(j, huella=huella(os.path.join(DATOS, j, o['video'])))
        if o and j != i and o.get('huella') == h and o.get('modalidad', 'peso') == modalidad:
            shutil.rmtree(d)
            return jsonify(error=f'Este vídeo ya está analizado como «{o["nombre"]}».', repetido=j), 409
    meta(i, modalidad=modalidad, lado=lado, huella=h, dia=dia, nombre=os.path.splitext(v.filename)[0][:80], fecha=time.strftime('%Y-%m-%dT%H:%M'), video='video' + ext,
         altura=altura, fps_real=fps, marca=marca, nulo=nulo, pedir_claude=request.form.get('claude') == '1' or None)
    encolar(i)
    return jsonify(id=i)


def cuerpos(d):
    """Dónde está el atleta en cada fotograma: [centro x, pies, alto] en píxeles, para ampliar las imágenes."""
    r = {}
    with open(os.path.join(d, 'kp.csv'), encoding='utf8') as f:
        for x in csv.DictReader(f):
            ys = [float(v) for k, v in x.items() if k.endswith('_y') and v]
            xs = [float(x[k]) for k in ('lhip_x', 'rhip_x', 'lank_x', 'rank_x') if x[k]]
            if not xs or not ys: continue
            r[int(x['frame'])] = [round((min(xs) + max(xs)) / 2), round(max(ys)), round(max(ys) - min(ys))]
    return r


@app.get('/api/lanzamientos/<i>')
def detalle(i):
    d = carpeta(i)
    m = meta(i)
    r = dict(id=i, meta=dict(m, dia=dia_de(m)))
    inf = leer_json(os.path.join(d, 'informe.json'))
    if inf and r['meta']['estado'] == 'listo':      # mientras recalcula, los archivos están a medio escribir
        med = leer_json(os.path.join(d, 'medidas.json'))
        spec = leer_json(os.path.join(d, 'spec_base.json'))
        an = os.path.join(d, 'anotadas')
        if med.get('caida'):                # solo peso: en disco el aire cuenta demasiado para estimar la caída
            c = med['caida'] = entrenador.caida(med)
            c.update(marca_real=m.get('marca'), diferencia_con_real=round(c['marca_estimada'] - m['marca'], 2) if m.get('marca') and 'marca_estimada' in c else None)
        r.update(cuerpos=cuerpos(d), informe=inf, eventos=leer_json(os.path.join(d, 'eventos.json')),
                 fichas=[dict(titulo=x['titulo'], frame=x['frame']) for x in spec['imagenes']],
                 imagenes=sorted(os.listdir(an)) if os.path.isdir(an) else [],
                 trayectoria=os.path.exists(os.path.join(d, 'trayectoria.jpg')),
                 fotogramas=sorted(int(x[2:-4]) for x in os.listdir(os.path.join(d, 'esqueleto')) if x.startswith('p_')))
        if es_disco(m):
            r.update(medidas=dict({k: med.get(k) for k in ('salida', 'fases', 'apoyo_salida')}, info={k: med.get(k) for k in ('fps_real', 'fps_archivo')}),
                     salida_fiable=entrenador_disco.salida_fiable(med), tabla=entrenador_disco.tabla(med), tipo=entrenador_disco.tipo(leer_json(os.path.join(d, 'tipo.json'))))
        else:
            r.update(medidas={k: med.get(k) for k in ('info', 'escala', 'salida', 'fases', 'caida', 'y_si', 'referencia_altura_salida')},
                     salida_fiable=entrenador.salida_fiable(med, r['eventos']))
    return jsonify(r)


@app.post('/api/lanzamientos/<i>/recalcular')
def recalcular(i):
    d, b = carpeta(i), request.get_json()
    if meta(i)['estado'] in ('analizando', 'en cola'):
        return jsonify(error='Este lanzamiento ya se está analizando.'), 409
    c, antes = {}, meta(i)
    if 'dia' in b: c['dia'] = leer_dia(b['dia'])
    if 'altura' in b: c['altura'] = numero(b['altura'], 1.2, 2.3, 'Estatura') or 1.8
    if 'marca' in b: c['marca'] = numero(b['marca'], 1, 90, 'Marca')
    if 'nulo' in b: c['nulo'] = leer_nulo(b['nulo'])
    if 'lado' in b and es_disco(antes):
        c['lado'] = opcion(b['lado'], LADOS, 'Lanzador')
        if c['lado'] != antes.get('lado'):
            c.update(peso_manual=None, eventos_manual=None)     # en espejo cambian los puntos y los pies
    if 'apoyo_salida' in b and es_disco(antes): c['apoyo_salida'] = opcion(b['apoyo_salida'], APOYOS, 'Pies en la salida')
    if 'eventos' in b:
        e = {k: numero(b['eventos'].get(k), 1, 10**6, k, True) for k in eventos_de(antes)}
        e = {k: v for k, v in e.items() if v}
        if not {'ron', 'lon', 'suelta'} <= set(e) or not e['ron'] < e['lon'] < e['suelta']:
            return jsonify(error='El orden debe ser: apoya el derecho, apoya el izquierdo y salida.'), 400
        if e.get('roff') and not e['roff'] < e.get('loff', e['ron']):
            return jsonify(error='El pie derecho tiene que despegar antes que el izquierdo.'), 400
        c['eventos_manual'] = e
    if 'peso' in b:
        pts = [[int(p[0]), float(p[1]), float(p[2])] for p in b['peso']]
        if pts and len(pts) < 4:
            return jsonify(error='Hay que marcarlo en al menos 4 fotogramas.'), 400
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
            c.update(nuevo_, eventos_manual=None, peso_manual=None, inicio=None)
            for x in os.listdir(d):
                if x not in ('meta.json', v['video']):
                    q = os.path.join(d, x)
                    shutil.rmtree(q, ignore_errors=True) if os.path.isdir(q) else os.remove(q)
    meta(i, **c)
    if antes['estado'] == 'listo' and set(c) <= {'dia', 'marca', 'nulo', 'altura', 'fps_real', 'lado'} and all(
            antes.get(k) == c[k] for k in c if k not in ('dia', 'marca', 'nulo')):
        return jsonify(ok=True)             # el día, la marca y el nulo no cambian las medidas: se conserva el informe
    encolar(i)
    return jsonify(ok=True)


@app.post('/api/lanzamientos/<i>/mejor')
def elegir_mejor(i):
    """Elige a mano el lanzamiento que representa al día (o vuelve a la elección automática)."""
    carpeta(i)
    si, dia, mod = bool(request.get_json().get('mejor')), dia_de(meta(i)), es_disco(meta(i))
    for j in os.listdir(DATOS):
        o = leer_json(os.path.join(DATOS, j, 'meta.json'))
        if o and dia_de(o) == dia and es_disco(o) == mod and (o.get('mejor') or j == i):
            meta(j, mejor=si and j == i)
    return jsonify(ok=True)


# ---------- comparar dos lanzamientos
def listo(i):
    d, m = carpeta(i), meta(i)
    if m['estado'] != 'listo' or not os.path.exists(os.path.join(d, 'kp.csv')):
        abort(make_response(jsonify(error='Este lanzamiento todavía no está analizado.'), 409))
    return d, m


@app.get('/api/lanzamientos/<i>/comparar')
def datos_comparar(i):
    d, m = listo(i)
    ev, med = leer_json(os.path.join(d, 'eventos.json')), leer_json(os.path.join(d, 'medidas.json'))
    fps = med['fps_real'] if es_disco(m) else med['info']['fps_real']
    F = sorted(int(x[2:-4]) for x in os.listdir(os.path.join(d, 'esqueleto')) if x.startswith('p_'))
    auto = comparador.inicio(d, es_disco(m), ev, fps)
    ini = m['inicio'] if m.get('inicio') and F[0] <= m['inicio'] < ev['suelta'] else None
    return jsonify(id=i, nombre=m['nombre'], dia=dia_de(m), modalidad=m.get('modalidad', 'peso'), version=m.get('version', 0), fps=fps, fotogramas=F, inicio=ini or auto,
                   inicio_manual=bool(ini), eventos={k: ev.get(k) for k in ('loff', 'ron', 'lon', 'suelta')}, dudoso=bool(ev.get('dudoso')),
                   sentido=ev.get('sentido', 0) if es_disco(m) else -1 if str(med.get('sentido', '')).startswith('derecha') else 1)


@app.post('/api/lanzamientos/<i>/inicio')
def fijar_inicio(i):
    d, m = listo(i)
    f = numero(request.get_json().get('inicio'), 1, 10**6, 'Inicio', True)
    if f and f >= leer_json(os.path.join(d, 'eventos.json'))['suelta']:
        return jsonify(error='El inicio tiene que ser anterior a la salida.'), 400
    meta(i, inicio=f)
    return jsonify(ok=True)


@app.get('/recorte/<i>/<tipo>/<int:n>.jpg')
def recorte(i, tipo, n):
    d, m = carpeta(i), meta(i)
    if tipo not in ('p', 'f') or not os.path.exists(os.path.join(d, 'esqueleto', f'{tipo}_{n:04d}.jpg')):
        abort(404)
    r = make_response(comparador.recorte(d, tipo, n, es_disco(m) and bool(leer_json(os.path.join(d, 'eventos.json'), {}).get('zurdo'))))
    r.headers.update({'Content-Type': 'image/jpeg', 'Cache-Control': 'private, max-age=86400'})
    return r


@app.get('/api/claude')
def estado_claude():
    """Para avisar de que falta la sesión antes de copiar los vídeos."""
    return jsonify(conectado=revision_claude.conectado(), instalado=bool(revision_claude.programa()))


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
    os.startfile(carpeta(i))
    return jsonify(ok=True)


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
