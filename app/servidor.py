# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Servidor local de la app: recibe el vídeo, lanza el análisis y guarda los resultados.

Solo escucha en este PC.
"""
import csv, datetime, glob, hashlib, json, os, queue, re, secrets, shutil, subprocess, sys, threading, time, uuid
from flask import Flask, abort, jsonify, make_response, request, send_from_directory

import aprendizaje, comparador, comparativa, drive, entrenador, entrenador_disco, entrenador_jabalina, especialidad, fallos, personas, revision_claude

AQUI = os.path.dirname(os.path.abspath(__file__))
DATOS = os.environ.get('PESO_DATOS') or os.path.join(os.path.expanduser('~'), 'AnalisisPeso', 'lanzamientos')
PUERTO = int(os.environ.get('PESO_PUERTO', 8765))
SIN_VENTANA = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
VIDEO = {'.mp4', '.mov', '.m4v', '.avi', '.mkv', '.webm', '.3gp'}
EVENTOS = ('loff', 'ron', 'lon', 'suelta')
MODALIDADES = ('peso', 'disco', 'jabalina')
APOYOS, LADOS = ('dos', 'uno', 'ninguno'), ('diestro', 'zurdo')
NULOS = ('sector', 'circulo', 'linea')
SEXOS, NIVELES = ('H', 'M'), ('iniciacion', 'desarrollo', 'nacional', 'elite')
TIPOS, ALINEACIONES = ('giro', 'medio', 'parado'), ('lineal', 'envolvente', 'por_encima')
MARCA_MAX = 110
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


def mod(m):
    # los lanzamientos de antes de añadir el disco no la llevan: son de peso. None: todavía no se sabe
    return m.get('modalidad', 'peso')


def es_disco(m):
    return mod(m) == 'disco'


def es_peso(m):
    return mod(m) == 'peso'


ENTRENADOR = {'peso': entrenador, 'disco': entrenador_disco, 'jabalina': entrenador_jabalina}


def motor(m):
    # se ejecuta directamente la skill, sin copia: así la app y la skill son siempre iguales
    return os.path.join(AQUI, '..', 'skill', f'analisis-tecnica-{mod(m)}', 'scripts')


def version_motor(m={}):
    """Identifica la versión de la skill: lo calculado con otra no se puede aprovechar ni mezclar."""
    h = hashlib.sha256()
    for p in sorted(glob.glob(os.path.join(motor(m), '*.py'))):
        with open(p, 'rb') as f:
            h.update(f.read().replace(b'\r\n', b'\n'))
    return h.hexdigest()[:12]


def eventos_de(m):
    return {'disco': ('roff',), 'jabalina': ('limp',)}.get(mod(m), ()) + EVENTOS


# ---------- personas
PERSONAS = os.path.join(os.path.dirname(os.path.abspath(DATOS)), 'personas.json')
PERFIL_PERSONA = ('altura', 'sexo', 'lado', 'nivel', 'peso', 'envergadura')     # lo que cambia las medidas


def gente():
    return leer_json(PERSONAS, {})


def todos():
    for j in sorted(os.listdir(DATOS)):
        m = leer_json(os.path.join(DATOS, j, 'meta.json'))
        if m:
            yield j, m


def perfil(m):
    """Datos del lanzador: los de su ficha; lo que falte, lo que se puso al subir el vídeo."""
    p = gente().get(m.get('persona') or '', {})
    return dict(altura=p.get('altura') or m.get('altura') or 1.8, sexo=p.get('sexo') or m.get('sexo') or 'H', nivel=m.get('nivel') or p.get('nivel'),
                lado=m.get('lado') or p.get('lado'), peso=p.get('peso'), envergadura=p.get('envergadura'))


def vistos_personas(salvo=None):
    """Firmas de los vídeos que el usuario ha dicho de quién son."""
    g = gente()
    return [(m['persona'], f) for j, m in todos() if j != salvo and m.get('persona') in g and m.get('persona_por') == 'usuario'
            and (f := leer_json(os.path.join(DATOS, j, 'firma.json')))]


def vistos_especialidad(salvo=None):
    """Rasgos de los vídeos cuya especialidad puso o confirmó el usuario."""
    return [(mod(m), m['rasgos']) for j, m in todos() if j != salvo and m.get('rasgos') and mod(m) and m.get('modalidad_por', 'usuario') == 'usuario']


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


def marcas_aprendidas(i=None):
    """Lanzamientos con marca real que enseñan a ajustar la distancia: los que ya trae la skill y los nuevos.

    La distancia medida de un nulo también vale: el peso llegó hasta ahí. `i` es el que se está midiendo, que no cuenta.
    Devuelve (los de la skill, los nuevos, los que no valen y por qué).
    """
    casos = leer_json(os.path.join(motor({}), '..', 'references', 'casos_prueba.json'), {})
    base = [dict(zip(('estimada', 'real'), map(float, p.split(':')))) for p in casos.get('calibracion_actual', {}).get('pares', [])]
    vistos = [(c['video'], c['marca_real']) for c in casos.get('casos', []) if c.get('marca_real')]
    nuevos, fuera, v = [], [], version_motor()
    de = meta(i).get('persona') if i else None      # de cada persona solo se usan sus marcas
    for j in sorted(os.listdir(DATOS)):
        d = os.path.join(DATOS, j)
        m, med = leer_json(os.path.join(d, 'meta.json')), leer_json(os.path.join(d, 'medidas.json'))
        if j == i or not m or not med or not es_peso(m) or not m.get('marca') or (i and m.get('persona') != de):
            continue
        x, c = dict(id=j, nombre=m['nombre'], dia=dia_de(m), real=m['marca']), med['caida']
        e, r = c.get('marca_estimada') or 0, m['marca']
        if m.get('motor') != v:
            x['motivo'] = 'se analizó con una versión anterior de la skill'
        elif not entrenador.salida_fiable(med, leer_json(os.path.join(d, 'eventos.json'), {})):
            x['motivo'] = 'la toma no es lateral o no se ve bien la salida'
        elif c.get('orientativa'):
            x['motivo'] = 'grabado desde demasiado lejos'
        elif not e or not .75 < r / e < 1.25:
            x['motivo'] = f'la marca no cuadra con lo medido ({e:.1f} m): comprueba las dos'.replace('.', ',')
        elif any(abs(r - y['real']) < .01 and abs(e / y['estimada'] - 1) < .05 for y in base) or any(
                re.match(re.escape(m['nombre']) + r'\b', n) and abs(r - y) < .3 for n, y in vistos):
            x['motivo'] = 'la skill ya lo traía: cuenta una sola vez'
        else:
            nuevos.append(dict(x, estimada=e))
            continue
        fuera.append(x)
    return base, nuevos, fuera


def calibracion(i):
    """Pares estimada:real para la skill (None si no hay nuevos: entonces usa los suyos)."""
    base, nuevos, _ = marcas_aprendidas(i)
    return ','.join(f'{p["estimada"]}:{p["real"]}' for p in base + nuevos) if nuevos else None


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
FASES_JABALINA = {'rapida': ('Buscando el lanzamiento', 0, .2), 'fina': ('Midiendo tu postura', .2, .8), 'camara': ('Corrigiendo el movimiento de la cámara', .8, .95)}


def ejecutar(i, args):
    env = dict(os.environ, PYTHONUTF8='1', PYTHONUNBUFFERED='1', ANALISIS_PROGRESO='1')
    exe = os.path.join(os.path.dirname(sys.executable), 'python.exe')
    p = subprocess.Popen([exe if os.path.exists(exe) else sys.executable, *args], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding='utf8', errors='replace', env=env,
                         creationflags=SIN_VENTANA)
    proceso['p'] = p
    ult, lineas, cual, tope = 0, [], mod(meta(i)), 0
    disco = cual == 'disco'
    for l in p.stdout:
        if l.startswith('@@'):
            _, fase, x = l.split()
            if fase == 'peso' and disco:
                fase = 'disco'
            if cual and time.time() - ult > .7 and fase in FASES:
                ult = time.time()
                txt, a, b = dict(peso=FASES_PESO, jabalina=FASES_JABALINA).get(cual, FASES).get(fase, FASES[fase])
                v = round(a + (b - a) * float(x), 3)
                tope = v if cual != 'peso' else max(tope, v)     # en peso la cámara y el peso se miran en varias tandas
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
    d, v = os.path.join(DATOS, i), version_motor(meta(i))
    ant = os.path.join(d, '_anterior')
    if meta(i).get('motor') == v:
        return medir(i)
    apartar(i)
    try:
        m = meta(i)
        if m.get('eventos_manual') and m.get('eventos_por') == 'usuario':       # qué encuentra sola la skill nueva, para seguir aprendiendo de lo que corrigió
            try:
                medir(i, sin_apoyos=True)
                meta(i, eventos_auto=dict(leer_json(os.path.join(d, 'eventos.json')), motor=v))
            except ErrorAnalisis:
                meta(i, eventos_auto=None)
        elif m.get('eventos_por') == 'aprendido':
            meta(i, eventos_manual=None, eventos_por=None)
        medir(i)
    except Exception:
        apartar(i)                              # quita lo que haya quedado a medias y vuelve a lo anterior
        for x in os.listdir(ant):
            shutil.move(os.path.join(ant, x), d)
        os.rmdir(ant)
        raise
    meta(i, motor=v)
    shutil.rmtree(ant, ignore_errors=True)


def medir(i, sin_apoyos=False):
    m, d = meta(i), os.path.join(DATOS, i)
    que, per = mod(m), perfil(m)
    args = [os.path.join(AQUI, 'ejecutar_peso.py') if que == 'peso' else os.path.join(motor(m), 'analizar.py'), os.path.join(d, m['video']), d,
            '--altura', str(per['altura']), '--sexo', per['sexo']]
    if per['nivel']: args += ['--nivel', per['nivel']]
    if m.get('fps_real'): args += ['--fps-real', str(m['fps_real'])]
    if m.get('centro'): args += ['--centro', str(m['centro'])]
    if m.get('marca'): args += ['--marca', str(m['marca'])]
    for k, v in ({} if sin_apoyos else m.get('eventos_manual') or {}).items():
        args += [f'--{k}', str(v)]
    if m.get('peso_manual'):
        guardar_json(os.path.join(d, 'peso_manual.json'), m['peso_manual'])
        args += [{'disco': '--disco-manual', 'jabalina': '--jabalina-manual'}.get(que, '--balon-manual'), os.path.join(d, 'peso_manual.json')]
    if que != 'peso' and per['lado']: args.append('--' + per['lado'])
    if que == 'disco':
        if m.get('apoyo_salida'): args += ['--apoyo-salida', m['apoyo_salida']]
    elif que == 'jabalina':
        if m.get('jabalina_g'): args += ['--jabalina', str(m['jabalina_g'])]
        if m.get('linea'): args += ['--linea', str(m['linea'])]
        if m.get('alineacion'): args += ['--alineacion', m['alineacion']]
    else:
        if m.get('tipo_lanz'): args += ['--tipo', m['tipo_lanz']]
        if per['peso']: args += ['--peso', str(per['peso'])]
        if per['envergadura']: args += ['--envergadura', str(per['envergadura'])]
        cal = calibracion(i)
        if cal: args += ['--calibracion', cal]
    ejecutar(i, args)
    if que != 'peso':                       # disco y jabalina lo dejan todo en medidas.json
        M = leer_json(os.path.join(d, 'medidas.json'))
        ev = dict(M['eventos'], manual=bool(m.get('eventos_manual')) and not sin_apoyos)
        if que == 'jabalina': ev['zurdo'] = M.get('zurdo')
        guardar_json(os.path.join(d, 'eventos.json'), ev)
    meta(i, usado=per)                      # con qué datos del lanzador se ha medido


def puntos_vistos(d):
    """Puntos del cuerpo que la skill da por buenos en cada fotograma (los tapados o dudosos quedan vacíos)."""
    with open(os.path.join(d, 'kp.csv'), encoding='utf8') as f:
        return {int(x['frame']): {k[:-2] for k, v in x.items() if k.endswith('_x') and v} for x in csv.DictReader(f)}


def anotar(i, inf):
    """Guarda el informe y dibuja las fichas con sus textos."""
    d = os.path.join(DATOS, i)
    spec, m = leer_json(os.path.join(d, 'spec_base.json')), meta(i)
    giro = es_peso(m) and (m.get('tipo_lanz') or 'giro') == 'giro'
    vistos = puntos_vistos(d) if giro else None
    for k, (it, f) in enumerate(zip(spec['imagenes'], inf['fichas'])):
        it.update({c: f[c] for c in ('estado', 'haces', 'mejorar', 'bien', 'corto')})
        if giro:                            # en lo demás se dejan las marcas que pone la skill
            it['marcas'] = [x for x in entrenador.marcas(k) if set(x.get('puntos') or [x['en']]) <= vistos[it['frame']]]
    guardar_json(os.path.join(d, 'spec.json'), spec)
    sal = os.path.join(d, 'anotadas')
    shutil.rmtree(sal, ignore_errors=True)
    ejecutar(i, [os.path.join(motor(m), 'anotar.py'), os.path.join(d, 'spec.json'), sal])
    guardar_json(os.path.join(d, 'informe.json'), inf)


def informe_automatico(i):
    d = os.path.join(DATOS, i)
    meta(i, paso='Escribiendo el informe', progreso=.97)
    m, med, comp = meta(i), leer_json(os.path.join(d, 'medidas.json')), leer_json(os.path.join(d, 'comparativa.json'))
    if mod(m) == 'jabalina':
        return anotar(i, entrenador_jabalina.informe(med, comp or [], [x['titulo'] for x in leer_json(os.path.join(d, 'spec_base.json'))['imagenes']]))
    if es_disco(m):
        inf = entrenador_disco.informe(med, leer_json(os.path.join(d, 'tipo.json')))
    else:
        inf = entrenador.informe(med, leer_json(os.path.join(d, 'eventos.json')), perfil(m)['altura'])
        if m.get('tipo_lanz') in ('medio', 'parado'):
            inf = entrenador.sin_giro(inf, m['tipo_lanz'])
    anotar(i, comparativa.ajustar(inf, comp, mod(m)))


def orden_bueno(ev):
    """Los apoyos van en orden (los que no existen en ese tipo de lanzamiento no cuentan)."""
    v = lambda k: ev.get(k) or None
    if not v('lon') or not v('suelta') or not v('lon') < v('suelta'):
        return False
    if any(v(k) and v(k) >= v('lon') for k in ('roff', 'limp', 'loff', 'ron')):
        return False
    return not any(v(a) and v(b) and v(a) >= v(b) for a, b in (('roff', 'ron'), ('roff', 'loff'), ('limp', 'loff'), ('limp', 'ron')))


def con_claude(i):
    """Claude revisa los apoyos y escribe el informe. Devuelve False si dice que lo analizado no es el lanzamiento o que no se ve."""
    d, m = os.path.join(DATOS, i), meta(i)
    if m.get('motor') != version_motor(m):
        analizar(i)
        informe_automatico(i)
        m = meta(i)
    ev, disco, evs, seguro = leer_json(os.path.join(d, 'eventos.json')), es_disco(m), eventos_de(m), True
    if not m.get('eventos_manual') or m.get('eventos_por') != 'usuario':        # si ya los corrigió el usuario, se respetan
        meta(i, paso='Claude revisa los apoyos', progreso=.15)
        r = revision_claude.revisar_eventos(d, ev, mod(m))
        seguro = r.get('seguro', True)
        nuevos = {k: r[k] for k in evs if r[k] != ev.get(k) and r[k] > 0}
        val = {**ev, **nuevos}
        ap = r.get('apoyo_salida') if disco and not m.get('apoyo_salida') and r.get('apoyo_salida') in APOYOS else None
        if ap:
            meta(i, apoyo_salida=ap)
        seguro = seguro and orden_bueno(val)
        if seguro and (nuevos or ap or ev.get('dudoso')):
            meta(i, eventos_manual={k: val[k] for k in evs if val.get(k)}, eventos_por='claude', eventos_auto=m.get('eventos_auto') or dict(ev, motor=version_motor(m)),
                 paso='Recalculando', progreso=.4)
            try:
                analizar(i)
            except ErrorAnalisis:
                meta(i, eventos_manual=None, eventos_por=None)
                analizar(i)
                seguro = False
            informe_automatico(i)
            ev = leer_json(os.path.join(d, 'eventos.json'))
    if not seguro:
        return False
    meta(i, paso='Claude escribe el informe', progreso=.55)
    med = leer_json(os.path.join(d, 'medidas.json'))
    inf = revision_claude.redactar(d, med, ev, leer_json(os.path.join(d, 'spec_base.json'))['imagenes'], perfil(m)['altura'],
                                   leer_json(os.path.join(d, 'tipo.json')), mod(m), leer_json(os.path.join(d, 'comparativa.json')), leer_json(os.path.join(d, 'mejoras.json')))
    for e in inf['errores']:
        e['nivel'] = 'principal'
    inf.update(autor='claude', dudas=entrenador.dudas(med, ev) if es_peso(m) else ENTRENADOR[mod(m)].dudas(med))
    anotar(i, inf)
    return True


# ---------- de qué es y quién lanza
class Pregunta(Exception):
    """Hace falta que el usuario diga de qué especialidad es."""


class NoDetectado(Exception):
    """Ni la skill ni Claude han encontrado bien el lanzamiento: (aviso, motivos)."""


def limpiar(i):
    """Quita todo lo calculado y deja el vídeo: se va a mirar otro momento u otra especialidad."""
    d = os.path.join(DATOS, i)
    for x in os.listdir(d):
        if x not in ('meta.json', 'registro.txt', meta(i)['video']):
            q = os.path.join(d, x)
            shutil.rmtree(q, ignore_errors=True) if os.path.isdir(q) else os.remove(q)


def rasgos_de(i):
    m, d = meta(i), os.path.join(DATOS, i)
    if 'rasgos' in m and (m['rasgos'] is None or m['rasgos'].get('v') == especialidad.VERSION):
        return m['rasgos']
    q = os.path.join(d, '_especialidad')
    try:
        ejecutar(i, [os.path.join(AQUI, 'especialidad.py'), os.path.join(d, m['video']), q])
        r = leer_json(os.path.join(q, 'rasgos.json'))
    except ErrorAnalisis:
        r = None
    shutil.rmtree(q, ignore_errors=True)
    meta(i, rasgos=r)
    return r


def clasificar(i):
    """Pone la especialidad. Si no está clara, prueba con Claude y, si tampoco, pregunta."""
    meta(i, paso='Viendo de qué especialidad es', progreso=.01)
    r = rasgos_de(i)
    p = especialidad.decidir(r, vistos_especialidad(i)) if r else None
    mejor = p and max(p, key=p.get)
    if p and p[mejor] >= especialidad.SEGURO:
        return meta(i, modalidad=mejor, modalidad_por='app', parecido=p)
    if meta(i).get('rescate', True) and revision_claude.conectado():
        meta(i, paso='Claude mira de qué especialidad es', progreso=.04)
        try:
            b = buscar_claude(i)
            if b['seguro'] and b['especialidad'] in MODALIDADES:
                return meta(i, modalidad=b['especialidad'], modalidad_por='claude', parecido=p)
        except revision_claude.ErrorClaude:
            pass
    meta(i, parecido=p)
    raise Pregunta


def cambia_perfil(i):
    m = meta(i)
    per, ant = perfil(m), m.get('usado')
    if not os.path.exists(os.path.join(DATOS, i, 'informe.json')):
        return False
    if not ant:                             # analizado antes de que hubiera personas: solo se sabe la estatura
        return per['altura'] != m['altura']
    return any(per[k] != ant.get(k) for k in PERFIL_PERSONA)


def firmar(i):
    """Guarda el aspecto general del lanzador en este vídeo."""
    d = os.path.join(DATOS, i)
    if (leer_json(os.path.join(d, 'firma.json')) or {}).get('v') != personas.VERSION:
        meta(i, paso='Viendo quién lanza', progreso=.96)
        try:
            ejecutar(i, [os.path.join(AQUI, 'personas.py'), d])
        except ErrorAnalisis:
            pass


def identificar(i):
    """Reconoce a la persona por sus vídeos confirmados; si no está claro, deja la sugerencia y la pantalla pregunta."""
    firmar(i)
    if meta(i).get('persona_por') == 'usuario':
        return
    p, seguro, _ = personas.reconocer(leer_json(os.path.join(DATOS, i, 'firma.json')), vistos_personas(i))
    meta(i, persona=p if seguro else None, persona_por='app' if seguro else None, sugerida=p)
    if cambia_perfil(i):                    # su ficha tiene otra estatura, sexo…: se mide otra vez con sus datos
        analizar(i)
        informe_automatico(i)


# ---------- cuando no se ha detectado bien
def casos_comprobados(modalidad):
    """(lo que encontró la skill, lo que puso el usuario, imágenes por segundo) de los vídeos cuyos apoyos ha comprobado."""
    v, r = version_motor({'modalidad': modalidad}), []
    for j, m in todos():
        if mod(m) == modalidad and m.get('eventos_por') == 'usuario' and m.get('eventos_auto') and m.get('eventos_manual') and m['eventos_auto'].get('motor') == v:
            med = leer_json(os.path.join(DATOS, j, 'medidas.json')) or {}
            r.append((m['eventos_auto'], m['eventos_manual'], med.get('info', med).get('fps_real')))
    return r


def aplicar_aprendido(i):
    """Corrige los apoyos en los que la app falla siempre hacia el mismo lado, según lo que ha corregido el usuario."""
    m, d = meta(i), os.path.join(DATOS, i)
    if m.get('eventos_manual') or m.get('tipo_lanz') in ('medio', 'parado'):
        return
    ev, c = leer_json(os.path.join(d, 'eventos.json')), aprendizaje.correccion(casos_comprobados(mod(m)), eventos_de(m))
    if not c or ev.get('dudoso'):
        return
    med = leer_json(os.path.join(d, 'medidas.json'))
    fps = med.get('info', med).get('fps_real')
    val = {k: ev[k] + round(c.get(k, 0) * fps) for k in eventos_de(m) if ev.get(k)}
    if any(val[k] != ev[k] for k in val) and orden_bueno(val):
        meta(i, eventos_manual=val, eventos_por='aprendido', eventos_auto=dict(ev, motor=m.get('motor')), paso='Aplicando lo aprendido')
        analizar(i)


def motivos_de(i):
    m, d = meta(i), os.path.join(DATOS, i)
    ev, med = leer_json(os.path.join(d, 'eventos.json')), leer_json(os.path.join(d, 'medidas.json'))
    if not ev or not med:
        return ['No se ha podido medir el lanzamiento.']
    return fallos.sospechas(mod(m), ev, med, m.get('eventos_por', 'claude') if m.get('eventos_manual') else None,
                            aprendizaje.umbrales(casos_comprobados(mod(m)), eventos_de(m)))


def buscar_claude(i):
    """Claude busca en todo el vídeo el momento del lanzamiento, primero por encima y luego de cerca."""
    m, d = meta(i), os.path.join(DATOS, i)
    v, p = os.path.join(d, m['video']), os.path.join(d, 'hoja_video.jpg')
    n = fallos.hoja(v, p)
    if len(n) < 4:
        raise revision_claude.ErrorClaude('No se puede leer el vídeo.')
    b = revision_claude.buscar(d, 'hoja_video.jpg', n, mod(m))
    hueco = n[1] - n[0]
    if b['hay_lanzamiento'] and b['salida'] > 0 and hueco > 4:
        n2 = fallos.hoja(v, p, b['salida'] - 3 * hueco, b['salida'] + 3 * hueco, 32)
        c = revision_claude.buscar(d, 'hoja_video.jpg', n2, mod(m)) if len(n2) > 3 else b
        if c['hay_lanzamiento'] and c['salida'] > 0:
            b = c
    return b


def rescatar(i):
    """La app no lo ha detectado bien: Claude busca el lanzamiento, se repite la skill ahí y Claude revisa los apoyos. True si queda bien."""
    m, d = meta(i), os.path.join(DATOS, i)
    ev, med = leer_json(os.path.join(d, 'eventos.json')), leer_json(os.path.join(d, 'medidas.json')) or {}
    if not m.get('centro') or not ev:
        meta(i, paso='No lo he detectado bien: Claude busca el lanzamiento', progreso=.1)
        b = buscar_claude(i)
        if not b['hay_lanzamiento'] or b['salida'] <= 0:
            return False
        fps = med.get('info', med).get('fps_archivo') or 30
        if not ev or abs(b['salida'] - ev['suelta']) > .35 * fps:       # la app miró otro momento
            limpiar(i)
            meta(i, centro=b['salida'], eventos_manual=None, eventos_por=None, eventos_auto=None, peso_manual=None, inicio=None, motor=None)
            analizar(i)
            informe_automatico(i)
    return con_claude(i) and not motivos_de(i)


def terminar(i, tipo):
    """Todo el proceso de un vídeo: especialidad, skill, informe, persona y, si algo no cuadra, Claude."""
    if not mod(meta(i)):
        clasificar(i)
    fallo, d = None, os.path.join(DATOS, i)
    try:
        analizar(i)
        aplicar_aprendido(i)
        informe_automatico(i)
    except ErrorAnalisis as e:
        fallo = str(e)
    if fallo and tipo == 'actualizar':
        raise ErrorAnalisis(fallo)
    if not fallo:
        identificar(i)
    m, motivos = meta(i), [fallo] if fallo else motivos_de(i)
    if tipo == 'actualizar':                # puesta al día de muchos a la vez: no se gasta Claude ni se da por malo lo que ya estaba
        return meta(i, motivos=motivos or None)
    if m.get('aceptado') and not fallo:
        motivos = []
    aviso = ''
    if m.get('pedir_claude') or motivos and m.get('rescate', True) and m.get('eventos_por') != 'usuario':
        try:
            if not revision_claude.conectado():
                raise revision_claude.ErrorClaude('No se ha podido revisar con Claude porque falta iniciar sesión.')
            if rescatar(i) if motivos else con_claude(i):
                motivos = []
                identificar(i)              # puede que antes se mirara otro momento
            else:
                motivos = motivos or motivos_de(i) or ['Claude dice que lo analizado no es el lanzamiento o que no se ve bien.']
                aviso = 'Claude tampoco lo ve claro.'
        except (revision_claude.ErrorClaude, ErrorAnalisis) as e:
            aviso = str(e)
            if motivos and meta(i).get('eventos_por') == 'claude' and os.path.exists(os.path.join(d, 'informe.json')):
                motivos = motivos_de(i)     # ya había corregido los apoyos: solo ha fallado al escribir el informe
        meta(i, pedir_claude=None)
    if motivos:
        raise NoDetectado(aviso, motivos)
    meta(i, motivos=None, aviso=aviso and aviso + ' El informe es el automático.' or None)


def trabajador():
    while True:
        i, tipo = cola.get()
        if not os.path.isdir(os.path.join(DATOS, i)):
            continue
        if tipo == 'firma':                 # aprender el aspecto de una persona no cambia nada del lanzamiento
            firmar(i)
            meta(i, paso='', progreso=1)
            continue
        meta(i, estado='analizando', error=None, progreso=0, paso='Preparando')
        tiene = os.path.exists(os.path.join(DATOS, i, 'informe.json'))
        try:
            if tipo == 'claude':
                malo = [] if os.path.exists(os.path.join(DATOS, i, 'informe.json')) and not motivos_de(i) else ['mal']
                try:
                    bien = rescatar(i) if malo else con_claude(i)
                except revision_claude.ErrorClaude as e:
                    if meta(i).get('motivos'):          # venía de no estar bien: solo deja de estarlo si ya se han corregido los apoyos
                        quedan = motivos_de(i)
                        if quedan:
                            raise NoDetectado(str(e), quedan)
                        meta(i, motivos=None)
                    raise
                if not bien:
                    raise NoDetectado('Claude tampoco lo ve claro.', motivos_de(i) or ['Claude dice que lo analizado no es el lanzamiento o que no se ve bien.'])
                identificar(i)
                meta(i, motivos=None, aviso=None)
            else:
                terminar(i, tipo)
            meta(i, estado='listo', progreso=1, paso='', version=int(time.time()))
        except Pregunta:
            meta(i, estado='pregunta', paso='', version=int(time.time()))
        except NoDetectado as e:
            meta(i, estado='error', error='No estoy seguro de haber detectado bien este lanzamiento. ' + e.args[0], motivos=e.args[1], paso='', version=int(time.time()))
        except (ErrorAnalisis, revision_claude.ErrorClaude) as e:
            meta(i, estado='listo' if tiene else 'error', error=str(e), version=int(time.time()))
        except Exception as e:
            import traceback
            with open(os.path.join(DATOS, i, 'registro.txt'), 'a', encoding='utf8') as f:
                traceback.print_exc(file=f)
            meta(i, estado='listo' if tiene else 'error', error=f'Error inesperado: {e}', version=int(time.time()))


def encolar(i, tipo='analisis'):
    meta(i, estado='en cola', error=None, progreso=0, paso='En cola', tarea=None if tipo == 'analisis' else tipo)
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
    if not re.fullmatch(r'(video\.\w+|trayectoria\.jpg|hoja_eventos\.jpg|hoja_jabalina\.jpg|anotadas/[\w.]+|esqueleto/[fp]_\d+\.jpg)', p):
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
    res, versiones = [], {x: version_motor({'modalidad': x}) for x in MODALIDADES}
    for i in sorted(os.listdir(DATOS), reverse=True):
        m = leer_json(os.path.join(DATOS, i, 'meta.json'))
        if not m:
            continue
        med = {} if m['estado'] == 'error' else leer_json(os.path.join(DATOS, i, 'medidas.json')) or {}       # lo mal detectado no cuenta
        s, f, inf = med.get('salida', {}), med.get('fases', {}), leer_json(os.path.join(DATOS, i, 'informe.json')) or {}
        ev = leer_json(os.path.join(DATOS, i, 'eventos.json'), {})
        base = dict(modalidad=mod(m), persona=m.get('persona'), persona_por=m.get('persona_por'), sugerida=m.get('sugerida'), motivos=m.get('motivos'),
                    antiguo=bool(med) and bool(mod(m)) and m.get('motor') != versiones[mod(m)], mejor=bool(m.get('mejor')), id=i, nombre=m['nombre'], fecha=m['fecha'], dia=dia_de(m), estado=m['estado'],
                    marca=m.get('marca'), nulo=m.get('nulo'), foco=(inf.get('errores') or [{}])[0].get('titulo'))
        if not es_peso(m):
            if med and mod(m):              # a medias de un recálculo puede faltar
                base.update(ENTRENADOR[mod(m)].resumen(med), tipo=(leer_json(os.path.join(DATOS, i, 'tipo.json')) or {}).get('tipo'))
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
    v, origen = request.files.get('video'), request.form.get('drive')
    titulo = os.path.basename(origen) if origen else v.filename or '' if v else ''
    ext = os.path.splitext(titulo)[1].lower()
    if ext not in VIDEO:
        return jsonify(error='Elige un vídeo (mp4, mov, avi, mkv, webm o 3gp).'), 400
    persona = leer_persona(request.form.get('persona'))
    altura = numero(request.form.get('altura'), 1.2, 2.3, 'Estatura') or 1.8
    fps = numero(request.form.get('fps_real'), 10, 1000, 'Imágenes por segundo')
    marca = numero(request.form.get('marca'), 1, MARCA_MAX, 'Marca')
    modalidad, lado = opcion(request.form.get('modalidad'), MODALIDADES, 'Especialidad'), opcion(request.form.get('lado'), LADOS, 'Lanzador')
    sexo, tipo_lanz = opcion(request.form.get('sexo'), SEXOS, 'Sexo'), opcion(request.form.get('tipo_lanz'), TIPOS, 'Tipo de lanzamiento')
    dia, nulo = leer_dia(request.form.get('dia')), leer_nulo(request.form.get('nulo'))
    if origen:
        origen = video_de_drive(origen)
    i = time.strftime('%Y%m%d-%H%M%S-') + secrets.token_hex(2)
    d = os.path.join(DATOS, i)
    os.makedirs(d)
    try:
        if origen: shutil.copyfile(origen, os.path.join(d, 'video' + ext))      # si solo está en la nube, aquí se descarga
        else: v.save(os.path.join(d, 'video' + ext))
    except OSError:
        shutil.rmtree(d, ignore_errors=True)
        if not origen: raise
        return jsonify(error='No se ha podido traer de Google Drive. Comprueba que hay internet y que Drive está abierto.'), 502
    h = huella(os.path.join(d, 'video' + ext))
    for j in os.listdir(DATOS):             # el mismo archivo con otro nombre (WhatsApp lo hace al reenviar)
        o = leer_json(os.path.join(DATOS, j, 'meta.json'))
        if o and j != i and 'huella' not in o and os.path.exists(os.path.join(DATOS, j, o['video'])):
            o = meta(j, huella=huella(os.path.join(DATOS, j, o['video'])))
        if o and j != i and o.get('huella') == h:
            shutil.rmtree(d)
            return jsonify(error=f'Este vídeo ya está analizado como «{o["nombre"]}».', repetido=j), 409
    meta(i, modalidad=modalidad, modalidad_por='usuario' if modalidad else None, persona=persona, persona_por='usuario' if persona else None, sexo=sexo, tipo_lanz=tipo_lanz if modalidad == 'peso' else None,
         rescate=request.form.get('rescate') != '0', lado=lado, huella=h, dia=dia, nombre=os.path.splitext(titulo)[0][:80], fecha=time.strftime('%Y-%m-%dT%H:%M'), video='video' + ext,
         altura=altura, fps_real=fps, marca=marca, nulo=nulo, pedir_claude=request.form.get('claude') == '1' or None)
    encolar(i)
    return jsonify(id=i)


def leer_persona(v):
    if v and v not in gente():
        abort(make_response(jsonify(error='Esa persona ya no está en la app.'), 400))
    return v or None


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
    r = dict(id=i, meta=dict({k: v for k, v in m.items() if k != 'rasgos'}, dia=dia_de(m)), perfil=perfil(m), antiguo=bool(mod(m)) and m.get('motor') != version_motor(m))
    inf = leer_json(os.path.join(d, 'informe.json'))
    if inf and r['meta']['estado'] in ('listo', 'error') and os.path.exists(os.path.join(d, 'medidas.json')) and os.path.exists(os.path.join(d, 'eventos.json')):     # mientras recalcula, los archivos están a medio escribir
        med = leer_json(os.path.join(d, 'medidas.json'))
        spec = leer_json(os.path.join(d, 'spec_base.json'))
        an = os.path.join(d, 'anotadas')
        if med.get('caida'):                # solo peso: en lo demás el aire cuenta demasiado para estimar la caída
            c = med['caida'] = entrenador.caida(med)
            c.update(marca_real=m.get('marca'), diferencia_con_real=round(c['marca_estimada'] - m['marca'], 2) if m.get('marca') and 'marca_estimada' in c else None)
        r.update(cuerpos=cuerpos(d), informe=inf, eventos=leer_json(os.path.join(d, 'eventos.json')),
                 fichas=[dict(titulo=x['titulo'], frame=x['frame']) for x in spec['imagenes']],
                 imagenes=sorted(os.listdir(an)) if os.path.isdir(an) else [],
                 trayectoria=os.path.exists(os.path.join(d, 'trayectoria.jpg')), hoja=os.path.exists(os.path.join(d, 'hoja_jabalina.jpg')),
                 comparativa=comparativa.medidas(leer_json(os.path.join(d, 'comparativa.json'))), mejoras=leer_json(os.path.join(d, 'mejoras.json')),
                 fotogramas=sorted(int(x[2:-4]) for x in os.listdir(os.path.join(d, 'esqueleto')) if x.startswith('p_')))
        if es_disco(m):
            r.update(medidas=dict({k: med.get(k) for k in ('salida', 'fases', 'apoyo_salida')}, info={k: med.get(k) for k in ('fps_real', 'fps_archivo')}),
                     salida_fiable=entrenador_disco.salida_fiable(med), tabla=entrenador_disco.tabla(med), tipo=entrenador_disco.tipo(leer_json(os.path.join(d, 'tipo.json'))))
        elif mod(m) == 'jabalina':
            r.update(medidas=dict({k: med.get(k) for k in ('salida', 'fases', 'base', 'modo', 'nivel', 'sexo', 'jabalina_g')}, info={k: med.get(k) for k in ('fps_real', 'fps_archivo')}),
                     salida_fiable=entrenador_jabalina.salida_fiable(med), tabla=entrenador_jabalina.tabla(med), tipo=entrenador_jabalina.tipo(leer_json(os.path.join(d, 'tipo.json'))))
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
    if 'marca' in b: c['marca'] = numero(b['marca'], 1, MARCA_MAX, 'Marca')
    if 'nivel' in b: c['nivel'] = opcion(b['nivel'], NIVELES, 'Nivel')
    if 'sexo' in b: c['sexo'] = opcion(b['sexo'], SEXOS, 'Sexo')
    if 'jabalina_g' in b: c['jabalina_g'] = opcion(numero(b['jabalina_g'], 400, 800, 'Peso de la jabalina', True), (800, 700, 600, 500, 400), 'Peso de la jabalina')
    if 'linea' in b: c['linea'] = numero(b['linea'], .1, 20, 'Metros a la línea')
    if 'alineacion' in b: c['alineacion'] = opcion(b['alineacion'], ALINEACIONES, 'Alineación')
    if 'tipo_lanz' in b and es_peso(antes):
        c['tipo_lanz'] = opcion(b['tipo_lanz'], TIPOS, 'Tipo de lanzamiento')
        if (c['tipo_lanz'] or 'giro') != (antes.get('tipo_lanz') or 'giro'):
            c.update(eventos_manual=None, eventos_por=None, eventos_auto=None)
    if 'nulo' in b: c['nulo'] = leer_nulo(b['nulo'])
    if 'lado' in b and not es_peso(antes):
        c['lado'] = opcion(b['lado'], LADOS, 'Lanzador')
        if c['lado'] != antes.get('lado'):
            c.update(peso_manual=None, eventos_manual=None, eventos_auto=None)     # en espejo cambian los puntos y los pies
    if 'apoyo_salida' in b and es_disco(antes): c['apoyo_salida'] = opcion(b['apoyo_salida'], APOYOS, 'Pies en la salida')
    if 'eventos' in b:
        e = {k: numero(b['eventos'].get(k), 1, 10**6, k, True) for k in eventos_de(antes)}
        e = {k: v for k, v in e.items() if v}
        giro = es_disco(antes) or es_peso(antes) and (antes.get('tipo_lanz') or 'giro') == 'giro'
        if not {'lon', 'suelta'} | ({'ron'} if giro else set()) <= set(e):
            return jsonify(error='Faltan momentos por marcar: ' + ('apoya el derecho, ' if giro else '') + 'apoya el izquierdo y salida.'), 400
        if not orden_bueno(e):
            return jsonify(error='Los momentos no van en orden: despega, apoya el derecho, apoya el izquierdo y salida.'), 400
        c.update(eventos_manual=e, eventos_por='usuario', aceptado=None)
        F = leer_json(os.path.join(d, 'medidas.json')) and sorted(int(x[2:-4]) for x in os.listdir(os.path.join(d, 'esqueleto')) if x.startswith('p_'))
        if not F or min(e.values()) < F[0] or e['suelta'] > F[-1]:      # se ha marcado otro momento del vídeo: se empieza ahí
            limpiar(i)
            c.update(centro=e['suelta'], peso_manual=None, inicio=None, motor=None)
        if not antes.get('eventos_manual') and F and 'motor' not in c:     # lo que había encontrado la app, para saber en qué falla
            c['eventos_auto'] = dict(leer_json(os.path.join(d, 'eventos.json'), {}), motor=antes.get('motor'))
    if 'peso' in b:
        jab = mod(antes) == 'jabalina'
        pts = [[int(p[0]), *map(float, p[1:5 if jab else 3])] for p in b['peso']]
        if pts and (len(pts) < (3 if jab else 4) or any(len(p) != (5 if jab else 3) for p in pts)):
            return jsonify(error=f'Hay que marcarlo en al menos {3 if jab else 4} fotogramas.'), 400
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
            c.update(nuevo_, eventos_manual=None, eventos_por=None, eventos_auto=None, peso_manual=None, inicio=None, motor=None)
            limpiar(i)
    meta(i, **c)
    libres = {'dia', 'marca', 'nulo'}
    if not es_peso(antes): libres -= {'marca'}      # en disco y jabalina la marca cambia el nivel y los metros que ganaría
    if antes['estado'] == 'listo' and not b.get('repetir') and not c.keys() & {'eventos_manual', 'peso_manual', 'centro'} and all(
            antes.get(k) == c[k] for k in c if k not in libres):
        return jsonify(ok=True)             # el día, la marca y el nulo no cambian las medidas: se conserva el informe
    encolar(i)
    return jsonify(ok=True)


@app.post('/api/lanzamientos/<i>/mejor')
def elegir_mejor(i):
    """Elige a mano el lanzamiento que representa al día (o vuelve a la elección automática)."""
    carpeta(i)
    si, dia, yo = bool(request.get_json().get('mejor')), dia_de(meta(i)), meta(i)
    for j in os.listdir(DATOS):
        o = leer_json(os.path.join(DATOS, j, 'meta.json'))
        if o and dia_de(o) == dia and mod(o) == mod(yo) and o.get('persona') == yo.get('persona') and (o.get('mejor') or j == i):
            meta(j, mejor=si and j == i)
    return jsonify(ok=True)


# ---------- corregir la especialidad o la persona, dar por bueno y marcar a mano
def libre(i):
    d = carpeta(i)
    if meta(i)['estado'] in ('analizando', 'en cola'):
        abort(make_response(jsonify(error='Espera a que termine el análisis.'), 409))
    return d


@app.post('/api/lanzamientos/<i>/especialidad')
def poner_especialidad(i):
    libre(i)
    v, antes = opcion(request.get_json().get('modalidad'), MODALIDADES, 'Especialidad'), meta(i)
    if not v:
        return jsonify(error='Elige la especialidad.'), 400
    igual = mod(antes) == v
    meta(i, modalidad=v, modalidad_por='usuario')
    if not igual:
        limpiar(i)
        meta(i, eventos_manual=None, eventos_por=None, eventos_auto=None, peso_manual=None, inicio=None, centro=None, motor=None, usado=None, aceptado=None, motivos=None,
             tipo_lanz=None, apoyo_salida=None, mejor=None)
    if not igual or antes['estado'] != 'listo':
        encolar(i)
    return jsonify(ok=True)


@app.post('/api/lanzamientos/<i>/aceptar')
def aceptar(i):
    """El usuario ha mirado el análisis y dice que está bien."""
    d = libre(i)
    if not os.path.exists(os.path.join(d, 'informe.json')):
        return jsonify(error='Todavía no hay ningún análisis que dar por bueno.'), 409
    ev, m = leer_json(os.path.join(d, 'eventos.json')), meta(i)
    buenos = {k: ev[k] for k in eventos_de(m) if ev.get(k)}
    meta(i, aceptado=True, estado='listo', error=None, motivos=None, eventos_manual=buenos, eventos_por='usuario', eventos_auto=m.get('eventos_auto') or dict(ev, motor=m.get('motor')))
    return jsonify(ok=True)


@app.get('/api/lanzamientos/<i>/video')
def datos_video(i):
    import cv2
    cap = cv2.VideoCapture(os.path.join(carpeta(i), meta(i)['video']))
    r = dict(fotogramas=int(cap.get(7)), fps=cap.get(5) or 30)
    cap.release()
    return jsonify(r)


@app.get('/fotograma/<i>/<int:n>.jpg')
def fotograma(i, n):
    b = fallos.tramo(os.path.join(carpeta(i), meta(i)['video']), n // 12 * 12)
    if n not in b:
        abort(404)
    r = make_response(b[n])
    r.headers.update({'Content-Type': 'image/jpeg', 'Cache-Control': 'private, max-age=86400'})
    return r


@app.get('/miniatura/<i>.jpg')
def miniatura(i):
    """El lanzador en la salida; si no hay análisis, el centro del vídeo."""
    import cv2
    d, m = carpeta(i), meta(i)
    ev = leer_json(os.path.join(d, 'eventos.json'), {})
    n = ev.get('lon') or ev.get('suelta')
    if n and os.path.exists(os.path.join(d, 'esqueleto', f'f_{n:04d}.jpg')) and os.path.exists(os.path.join(d, 'kp.csv')):
        b = comparador.recorte(d, 'f', n, es_disco(m) and bool(ev.get('zurdo')))
    else:
        im = fallos.fotograma(os.path.join(d, m['video']), n or 0, 480)
        if im is None:
            abort(404)
        b = cv2.imencode('.jpg', im)[1].tobytes()
    r = make_response(b)
    r.headers.update({'Content-Type': 'image/jpeg', 'Cache-Control': 'private, max-age=600'})
    return r


def datos_persona(b):
    n = ' '.join(str(b.get('nombre') or '').split())[:40]
    if not n:
        abort(make_response(jsonify(error='Escribe el nombre.'), 400))
    return dict(nombre=n, altura=numero(b.get('altura'), 1.2, 2.3, 'Estatura') or 1.8, sexo=opcion(b.get('sexo'), SEXOS, 'Sexo') or 'H', lado=opcion(b.get('lado'), LADOS, 'Brazo'),
                nivel=opcion(b.get('nivel'), NIVELES, 'Nivel'), peso=numero(b.get('peso'), 25, 220, 'Peso corporal'), envergadura=numero(b.get('envergadura'), 1.1, 2.6, 'Envergadura'))


@app.get('/api/personas')
def ver_personas():
    g, n, falta = gente(), {}, {}
    for _, m in todos():
        if m.get('persona') in g:
            x = n.setdefault(m['persona'], {})
            x[mod(m) or ''] = x.get(mod(m) or '', 0) + 1
            x['confirmados'] = x.get('confirmados', 0) + (m.get('persona_por') == 'usuario')
        else:
            falta[mod(m) or ''] = falta.get(mod(m) or '', 0) + 1
    return jsonify(personas=sorted((dict(p, id=k, videos=n.get(k, {})) for k, p in g.items()), key=lambda p: p['nombre'].casefold()), sin_persona=falta, minimo=personas.MINIMO)


@app.post('/api/personas')
@app.post('/api/personas/<p>')
def guardar_persona(p=None):
    b = datos_persona(request.get_json())
    with cerrojo:
        g = gente()
        if p and p not in g:
            abort(404)
        if any(k != p and x['nombre'].casefold() == b['nombre'].casefold() for k, x in g.items()):
            return jsonify(error='Ya hay una persona con ese nombre.'), 400
        p = p or uuid.uuid4().hex[:8]
        g[p] = b
        guardar_json(PERSONAS, g)
    n = [j for j, m in todos() if m.get('persona') == p and m['estado'] == 'listo' and cambia_perfil(j)]
    for j in n:                             # han cambiado sus datos: sus vídeos se miden otra vez, sin buscar de nuevo la postura
        encolar(j, 'actualizar')
    return jsonify(id=p, recalculados=len(n))


@app.delete('/api/personas/<p>')
def borrar_persona(p):
    """Quita la ficha y lo que servía para reconocerla. Los vídeos se quedan, sin persona."""
    with cerrojo:
        g = gente()
        g.pop(p, None)
        guardar_json(PERSONAS, g)
    for j, m in todos():
        if m.get('persona') == p or m.get('sugerida') == p:
            meta(j, persona=None, persona_por=None, sugerida=None)
            if m.get('persona') == p and os.path.exists(os.path.join(DATOS, j, 'firma.json')):
                os.remove(os.path.join(DATOS, j, 'firma.json'))
    return jsonify(ok=True)


@app.post('/api/personas/asignar')
def asignar():
    """Dice de quién son uno o varios vídeos. Con eso la app aprende a reconocer a esa persona."""
    b = request.get_json()
    p = leer_persona(b.get('persona'))
    ids = [i for i in b.get('ids', []) if carpeta(i)]
    if any(meta(i)['estado'] in ('analizando', 'en cola') for i in ids):
        return jsonify(error='Alguno de esos vídeos se está analizando: espera a que termine.'), 409
    n = 0
    for i in ids:
        meta(i, persona=p, persona_por='usuario' if p else None, mejor=None)
        if cambia_perfil(i):
            n += 1
            encolar(i, 'actualizar')
        elif p and meta(i)['estado'] == 'listo' and not os.path.exists(os.path.join(DATOS, i, 'firma.json')):
            cola.put((i, 'firma'))          # en segundo plano y sin cambiar el análisis
    return jsonify(ok=True, recalculados=n)


@app.post('/api/actualizar')
def actualizar():
    """Repite con la skill actual lo que se analizó con una versión anterior."""
    que, n = modalidad_pedida(request.get_json().get('modalidad')), 0
    for j, m in todos():
        if mod(m) == que and m['estado'] == 'listo' and m.get('motor') != version_motor(m):
            encolar(j, 'actualizar')
            n += 1
    return jsonify(videos=n)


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
    fps = med['info']['fps_real'] if es_peso(m) else med['fps_real']
    F = sorted(int(x[2:-4]) for x in os.listdir(os.path.join(d, 'esqueleto')) if x.startswith('p_'))
    auto = comparador.inicio(d, es_disco(m), ev, fps)
    ini = m['inicio'] if m.get('inicio') and F[0] <= m['inicio'] < ev['suelta'] else None
    return jsonify(id=i, nombre=m['nombre'], dia=dia_de(m), modalidad=mod(m), version=m.get('version', 0), fps=fps, fotogramas=F, inicio=ini or auto,
                   inicio_manual=bool(ini), eventos={k: ev.get(k) for k in ('loff', 'ron', 'lon', 'suelta')}, dudoso=bool(ev.get('dudoso')),
                   sentido=ev.get('sentido', 0) if not es_peso(m) else -1 if str(med.get('sentido', '')).startswith('derecha') else 1)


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


# ---------- Google Drive
CONFIG_DRIVE = os.path.join(os.path.dirname(os.path.abspath(DATOS)), 'drive.json')


def modalidad_pedida(v):
    return opcion(v, MODALIDADES, 'Modalidad') or 'peso'


def carpeta_drive():
    """La carpeta de los vídeos nuevos: una para todo. Antes había una por especialidad: vale la que hubiera."""
    c = leer_json(CONFIG_DRIVE, {})
    return c.get('carpeta') or next((c[x] for x in MODALIDADES if c.get(x)), None)


def video_de_drive(rel):
    base = carpeta_drive()
    p = os.path.join(base, rel) if base else ''
    if not base or not drive.dentro(p, base) or not os.path.isfile(p):
        abort(make_response(jsonify(error='Ese vídeo ya no está en la carpeta de Google Drive.'), 404))
    return p


@app.get('/api/drive')
def estado_drive():
    """Vídeos de la carpeta elegida que todavía no están en la app."""
    c, base, hay = leer_json(CONFIG_DRIVE, {}), carpeta_drive(), bool(drive.raices())
    if not base or not os.path.isdir(base):
        return jsonify(instalado=hay, carpeta=None, perdida=base, videos=[])
    tam = set()
    for j in os.listdir(DATOS):
        m = leer_json(os.path.join(DATOS, j, 'meta.json'))
        if m:
            try: tam.add(os.path.getsize(os.path.join(DATOS, j, m['video'])))
            except OSError: pass
    vs = drive.videos(base, VIDEO, tam, set(c.get('ocultos', [])))
    for x in vs:
        x['dia'] = min(datetime.date.fromtimestamp(x.pop('t')), datetime.date.today()).isoformat()
    return jsonify(instalado=hay, carpeta=base, videos=vs)


@app.get('/api/drive/carpetas')
def carpetas_drive():
    try:
        return jsonify(drive.carpetas(request.args.get('ruta', '')))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    except OSError:
        return jsonify(error='No se puede abrir esa carpeta. Comprueba que Google Drive está abierto.'), 502


@app.post('/api/drive')
def ajustar_drive():
    """Elige la carpeta u oculta vídeos que no se quieren analizar."""
    b = request.get_json()
    with cerrojo:
        c = leer_json(CONFIG_DRIVE, {})
        if 'carpeta' in b:
            if not os.path.isdir(b['carpeta']) or not any(drive.dentro(b['carpeta'], r) for r in drive.raices()):
                return jsonify(error='Esa carpeta no está en Google Drive.'), 400
            c = dict(carpeta=os.path.normpath(b['carpeta']), ocultos=c.get('ocultos', []))
        if 'ocultar' in b:
            c['ocultos'] = sorted(set(c.get('ocultos', [])) | {f'{x["ruta"]}|{int(x["bytes"])}' for x in b['ocultar']})
        if b.get('mostrar_ocultos'):
            c['ocultos'] = []
        guardar_json(CONFIG_DRIVE, c)
    return jsonify(ok=True)


# ---------- lo que va aprendiendo
def angulo_optimo(persona=None):
    """Ángulo de salida propio, con el script de la skill: necesita 3 lanzamientos fiables con ángulos distintos."""
    pts, v = [], version_motor()
    for j in os.listdir(DATOS):
        d = os.path.join(DATOS, j)
        m, med = leer_json(os.path.join(d, 'meta.json')), leer_json(os.path.join(d, 'medidas.json'))
        if not m or not med or not es_peso(m) or m.get('motor') != v or (persona and m.get('persona') != persona):
            continue
        s = med['salida']
        if entrenador.salida_fiable(med, leer_json(os.path.join(d, 'eventos.json'), {})) and not med['caida'].get('orientativa') and s.get('puntos_usados') and not s.get('avisos'):
            pts.append(f'{s["v"]}:{s["angulo"]}:{s["altura"]}')
    r = dict(lanzamientos=len(pts))
    if len(pts) >= 3:
        p = subprocess.run([sys.executable.replace('pythonw', 'python'), os.path.join(motor({}), 'optimo_individual.py'), '--datos=' + ','.join(pts)],
                           capture_output=True, text=True, encoding='utf8', env=dict(os.environ, PYTHONUTF8='1'), creationflags=SIN_VENTANA)
        try: r.update(json.loads(p.stdout))
        except ValueError: r['error'] = 'No se ha podido calcular.'
    return r


@app.get('/api/aprendizaje')
def lo_aprendido():
    que = modalidad_pedida(request.args.get('modalidad'))
    casos, evs = casos_comprobados(que), eventos_de({'modalidad': que})
    r = dict(apoyos=aprendizaje.apoyos(casos, evs), comprobados=len(casos), correccion={k: round(1000 * v) for k, v in aprendizaje.correccion(casos, evs).items()},
             umbrales=aprendizaje.umbrales(casos, evs))
    esp, g = vistos_especialidad(), gente()
    p = [especialidad.decidir(x, esp[:k] + esp[k + 1:]) for k, (_, x) in enumerate(esp)]      # cada vídeo se prueba con lo aprendido de los demás
    claros = [(max(q, key=q.get) == e) for q, (e, _) in zip(p, esp) if max(q.values()) >= especialidad.SEGURO]
    per = vistos_personas()
    solos, bien, total = personas.acierto(per)
    r.update(especialidad=dict(videos=len(esp), claros=len(claros), bien=sum(claros)),
             personas=dict(videos=total, solos=solos, bien=bien, minimo=personas.MINIMO, cuantos=[dict(nombre=g[k]['nombre'], videos=sum(q == k for q, _ in per)) for k in g]))
    if que == 'peso':
        base, nuevos, fuera = marcas_aprendidas()
        r.update(distancia=dict(aprendizaje.ajuste(base + nuevos), nuevos=len(nuevos), fuera=fuera), angulo=angulo_optimo(leer_persona(request.args.get('persona'))))
    return jsonify(r)


@app.get('/api/claude')
def estado_claude():
    """Para avisar de que falta la sesión antes de copiar los vídeos."""
    return jsonify(conectado=revision_claude.conectado(), instalado=bool(revision_claude.programa()))


@app.post('/api/lanzamientos/<i>/claude')
def claude(i):
    carpeta(i)
    if meta(i)['estado'] not in ('listo', 'error'):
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
            encolar(i, m.get('tarea') or 'analisis')
    threading.Thread(target=trabajador, daemon=True).start()
    serve(app, host='127.0.0.1', port=PUERTO, threads=8, max_request_body_size=4 * 1024**3)


def parar():
    if proceso['p']:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(proceso['p'].pid)], capture_output=True, creationflags=SIN_VENTANA)


if __name__ == '__main__':
    arrancar()
