"""Revisión con Claude usando Claude Code instalado en este PC (gasta de tu suscripción, sin clave de API).

Claude solo puede leer las imágenes de la carpeta del lanzamiento: ni ejecuta órdenes ni escribe archivos.
"""
import json, os, shutil, subprocess

AQUI = os.path.dirname(os.path.abspath(__file__))
SIN_VENTANA = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
TXT = {'type': 'string'}


def _obj(**p):
    return {'type': 'object', 'properties': p, 'required': list(p), 'additionalProperties': False}


ESQ_EVENTOS = _obj(loff={'type': 'integer'}, ron={'type': 'integer'}, lon={'type': 'integer'},
                   suelta={'type': 'integer'}, comentario=TXT)
ESQ_INFORME = _obj(
    resumen=TXT,
    errores={'type': 'array', 'maxItems': 3, 'items': _obj(
        titulo=TXT, ficha={'type': 'integer', 'minimum': 0, 'maximum': 7}, que_pasa=TXT, importa=TXT, causa=TXT,
        correccion=TXT, ejercicios={'type': 'array', 'items': TXT, 'minItems': 2, 'maxItems': 3})},
    bien={'type': 'array', 'items': TXT, 'maxItems': 3},
    fichas={'type': 'array', 'minItems': 8, 'maxItems': 8, 'items': _obj(
        estado={'type': 'string', 'enum': ['mejorar', 'bien', 'neutro']}, haces=TXT, mejorar=TXT, bien=TXT, corto=TXT)})


class ErrorClaude(Exception):
    pass


def programa():
    return shutil.which('claude')


def conectado():
    """True si Claude Code está instalado y con la sesión iniciada."""
    if not programa():
        return False
    try:
        r = subprocess.run([programa(), 'auth', 'status'], capture_output=True, text=True, encoding='utf8',
                           timeout=30, creationflags=SIN_VENTANA, stdin=subprocess.DEVNULL)
        return bool(json.loads(r.stdout).get('loggedIn'))
    except Exception:
        return False


def _preguntar(carpeta, texto, esquema):
    cmd = [programa(), '-p', '--output-format', 'json', '--json-schema', json.dumps(esquema),
           '--restricted', '--tools', 'Read', '--allowedTools', 'Read', '--strict-mcp-config',
           '--no-session-persistence']
    try:
        r = subprocess.run(cmd, input=texto, cwd=carpeta, capture_output=True, text=True, encoding='utf8',
                           timeout=600, creationflags=SIN_VENTANA)
    except subprocess.TimeoutExpired:
        raise ErrorClaude('Claude ha tardado demasiado en responder. Prueba otra vez.')
    try:
        d = json.loads(r.stdout)
    except ValueError:
        raise ErrorClaude('Claude no ha respondido: ' + (r.stderr or r.stdout)[-300:])
    if d.get('is_error') or not d.get('structured_output'):
        raise ErrorClaude('Claude no ha podido completar la revisión: ' + str(d.get('result', ''))[:300])
    return d['structured_output']


def revisar_eventos(carpeta, ev):
    return _preguntar(carpeta, f'''Lanzamiento de peso rotatorio de un diestro, en vista lateral.
Lee hoja_eventos.jpg. Cada fila es un evento, con 2 imágenes antes y 2 después; el número de cada imagen es su fotograma
y el elegido automáticamente está en amarillo. Valores automáticos: {json.dumps(ev)}

Comprueba cada uno:
- loff: último fotograma con el pie izquierdo en el suelo atrás (puede pivotar sobre la punta).
- ron: primer fotograma con el pie derecho apoyado en el centro.
- lon: primer fotograma con el pie izquierdo apoyado en el contenedor.
- suelta: el peso acaba de dejar los dedos.
Si necesitas ver otro fotograma, lee esqueleto/p_NNNN.jpg (4 cifras). Cambia un valor solo si la imagen lo muestra claro;
si no, devuelve el automático. En "comentario", di en una frase qué has cambiado y por qué.''', ESQ_EVENTOS)


def redactar(carpeta, medidas, ev, fichas, altura):
    modelo = open(os.path.join(AQUI, 'motor', 'modelo_ideal.md'), encoding='utf8').read()
    m = {k: medidas[k] for k in ('escala', 'salida', 'fases', 'caida', 'y_si')}
    lista = '\n'.join(f'{i}: {f["titulo"]} → esqueleto/p_{f["frame"]:04d}.jpg' for i, f in enumerate(fichas))
    return _preguntar(carpeta, f'''Eres entrenador de lanzamiento de peso. Analiza este lanzamiento rotatorio de un diestro
de {altura} m, en vista lateral, y escribe el informe en español, hablándole de tú, con frases cortas y claras.

Lee hoja_eventos.jpg y las imágenes de las fichas que necesites (amarillo = lado derecho, azul = izquierdo):
{lista}

Medidas: {json.dumps(m, ensure_ascii=False)}
Eventos (fotogramas): {json.dumps(ev)}

Orden de importancia: 1) R-on → L-on y entrada al centro; 2) levantarse antes de L-on (subida de cadera > 0,03 m);
3) bloqueo izquierdo; 4) posición de fuerza; 5) recorrido de la mano; 6) salida; 7) fases previas.
- errores: los 2–3 principales, de más a menos importante, con la ficha (0–7) donde mejor se ve, una sola corrección para
  pensar al lanzar y 2–3 ejercicios de la tabla del modelo.
- bien: una o dos cosas reales. No inventes errores ni aciertos.
- fichas: las 8, en orden. haces/mejorar/bien: 1–2 frases cada uno ("" si no aplica). corto: máximo 6 palabras.
- El giro del pie derecho y la separación cadera-hombro se ven mal en lateral: si los mencionas, di que son estimaciones.
- Si una medida no cuadra con la imagen, fíate de la imagen y dilo.

MODELO DE REFERENCIA
{modelo}''', ESQ_INFORME)
