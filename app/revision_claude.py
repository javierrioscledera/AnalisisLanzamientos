# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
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

_E, _F = ESQ_EVENTOS['properties'], ESQ_INFORME['properties']
ESQ_EVENTOS_DISCO = _obj(roff={'type': 'integer'}, **_E, apoyo_salida={'type': 'string', 'enum': ['dos', 'uno', 'ninguno']})
ESQ_INFORME_DISCO = json.loads(json.dumps(ESQ_INFORME))
ESQ_INFORME_DISCO['properties']['errores']['items']['properties']['ficha']['maximum'] = 8
ESQ_INFORME_DISCO['properties']['fichas'].update(minItems=9, maxItems=9)
ESQ_EVENTOS_JABALINA = _obj(limp={'type': 'integer'}, **_E)
SEGURO = {'type': 'boolean'}
for _x in (ESQ_EVENTOS, ESQ_EVENTOS_DISCO, ESQ_EVENTOS_JABALINA):
    _x['properties'] = dict(_x['properties'], seguro=SEGURO)
    _x['required'] = list(_x['properties'])
ESQ_BUSCAR = _obj(hay_lanzamiento=SEGURO, especialidad={'type': 'string', 'enum': ['peso', 'disco', 'jabalina', 'otra']}, salida={'type': 'integer'}, seguro=SEGURO, comentario=TXT)
SE_VE = ('En "seguro", pon true solo si en las imágenes se ve un lanzamiento completo y los apoyos que devuelves se distinguen; '
         'pon false si lo analizado no es el lanzamiento o no puedes comprobarlo.')


def esquema_informe(n):
    """El del informe, para un número cualquiera de fichas."""
    e = json.loads(json.dumps(ESQ_INFORME))
    e['properties']['errores']['items']['properties']['ficha']['maximum'] = n - 1
    e['properties']['fichas'].update(minItems=n, maxItems=n)
    return e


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


def buscar(carpeta, hoja, numeros, modalidad=None):
    """Claude busca el lanzamiento en la hoja con fotogramas de todo el vídeo."""
    que = f'un lanzamiento de {modalidad}' if modalidad else 'un lanzamiento de peso, de disco o de jabalina'
    return _preguntar(carpeta, f'''Lee {hoja}: son fotogramas repartidos por un vídeo en el que debería haber {que}.
El número en amarillo de cada imagen es su fotograma. Fotogramas: {numeros[0]} a {numeros[-1]}.

- hay_lanzamiento: si se ve a alguien lanzar de verdad (no un balanceo, un giro de calentamiento ni la espera).
- especialidad: qué lanza. Peso: bola pegada al cuello. Disco: brazo largo y giro. Jabalina: carrera o cruces con la jabalina atrás.
- salida: fotograma aproximado en que lo suelta; puedes dar uno intermedio entre dos imágenes. Si hay varios, el más completo. 0 si no hay.
- seguro: true solo si se ve claro.''', ESQ_BUSCAR)


def _eventos_jabalina(carpeta, ev):
    return _preguntar(carpeta, f'''Lanzamiento de jabalina {"de un zurdo, con las imágenes en espejo" if ev.get("zurdo") else "de un diestro"}, en vista lateral.
"Derecho" es siempre el lado del brazo que lanza (amarillo); el izquierdo va en azul.
Lee hoja_eventos.jpg. Cada fila es un evento, con imágenes antes y después; el número de cada imagen es su fotograma
y el elegido automáticamente está destacado. Valores automáticos, con su confianza: {json.dumps(ev)}

Comprueba cada uno:
- limp: primer fotograma del último apoyo izquierdo antes del cruce.
- loff: último fotograma de ese apoyo izquierdo.
- ron: primer fotograma con el último apoyo derecho.
- lon: primer fotograma con el pie izquierdo del bloqueo en el suelo.
- suelta: la jabalina acaba de dejar la mano.
Si es un lanzamiento parado, devuelve 0 en limp, loff y ron. Si necesitas ver otro fotograma, lee esqueleto/p_NNNN.jpg (4 cifras).
Cambia un valor solo si la imagen lo muestra claro; si no, devuelve el automático. En "comentario", di en una frase qué has cambiado y por qué.
{SE_VE}''', ESQ_EVENTOS_JABALINA)


def revisar_eventos(carpeta, ev, modalidad='peso'):
    disco = modalidad == 'disco'
    if modalidad == 'jabalina':
        return _eventos_jabalina(carpeta, ev)
    if disco:
        return _preguntar(carpeta, f'''Lanzamiento de disco con giro, {"de un zurdo, con las imágenes en espejo" if ev.get("zurdo") else "de un diestro"}.
"Derecho" es siempre el lado del brazo que lanza (amarillo); el izquierdo va en azul.
Lee hoja_eventos.jpg. Cada fila es un evento, con 2 imágenes antes y 2 después; el número de cada imagen es su fotograma
y el elegido automáticamente está en amarillo. Valores automáticos, con su confianza: {json.dumps(ev)}

Comprueba cada uno:
- roff: último fotograma con el pie derecho en el suelo, al empezar el giro.
- loff: último fotograma con el pie izquierdo en el suelo atrás (puede pivotar sobre la punta).
- ron: primer fotograma con el pie derecho apoyado en el centro.
- lon: primer fotograma con el pie izquierdo apoyado delante.
- suelta: el disco acaba de dejar la mano.
- apoyo_salida: cuántos pies tocan el suelo en el instante de la salida (dos, uno o ninguno). No cuenta el cambio de pies posterior.
Si necesitas ver otro fotograma, lee esqueleto/p_NNNN.jpg (4 cifras). Cambia un valor solo si la imagen lo muestra claro;
si no, devuelve el automático. En "comentario", di en una frase qué has cambiado y por qué.
{SE_VE}''', ESQ_EVENTOS_DISCO)
    return _preguntar(carpeta, f'''Lanzamiento de peso rotatorio de un diestro, en vista lateral.
Lee hoja_eventos.jpg. Cada fila es un evento, con 2 imágenes antes y 2 después; el número de cada imagen es su fotograma
y el elegido automáticamente está en amarillo. Valores automáticos: {json.dumps(ev)}

Comprueba cada uno:
- loff: último fotograma con el pie izquierdo en el suelo atrás (puede pivotar sobre la punta).
- ron: primer fotograma con el pie derecho apoyado en el centro.
- lon: primer fotograma con el pie izquierdo apoyado en el contenedor.
- suelta: el peso acaba de dejar los dedos.
Si necesitas ver otro fotograma, lee esqueleto/p_NNNN.jpg (4 cifras). Cambia un valor solo si la imagen lo muestra claro;
si no, devuelve el automático. En "comentario", di en una frase qué has cambiado y por qué.
{"No es un giro completo: devuelve 0 en los apoyos que no existan." if ev.get("tipo") in ("medio", "parado") else ""}
{SE_VE}''', ESQ_EVENTOS)


def _extra(comp, mejoras):
    return f'''Comparativa de la skill (revisar = mirar ahí; limite = dentro del error de medida, no es un fallo; estilo = no se corrige; dudoso = falta confirmar un apoyo):
{json.dumps(comp, ensure_ascii=False)}
Metros que ganaría con cada ajuste (no se suman): {json.dumps(mejoras, ensure_ascii=False)}
'''


def _redactar_jabalina(carpeta, medidas, ev, fichas, altura, tipo, comp, mejoras):
    skill = os.path.join(AQUI, '..', 'skill', 'analisis-tecnica-jabalina')
    leer = lambda *p: open(os.path.join(skill, *p), encoding='utf8').read()
    partes = [x for x in leer('SKILL.md').split('\n## ')[1:] if x.startswith(('4.', '5.', '6.', '8.', 'Límites'))]
    modelo = '\n\n'.join(['## ' + x for x in partes] + [leer('references', x) for x in ('modelo_ideal.md', 'tipos_lanzador.md')])
    m = {k: medidas.get(k) for k in ('sexo', 'nivel', 'nivel_motivo', 'modo', 'jabalina_g', 'toma', 'fases', 'base', 'posiciones', 'cadena', 'marca_real')}
    s = medidas.get('salida')
    m['salida'] = {k: v for k, v in s.items() if k != 'trayectoria'} if s else None
    lista = '\n'.join(f'{i}: {f["titulo"]} → esqueleto/p_{f["frame"]:04d}.jpg' for i, f in enumerate(fichas))
    return _preguntar(carpeta, f'''Eres entrenador de lanzamiento de jabalina. Analiza este lanzamiento de {"un zurdo (imágenes en espejo)" if ev.get("zurdo") else "un diestro"}
de {altura} m y escribe el informe en español, hablándole de tú, con frases cortas y claras.

Lee hoja_eventos.jpg, hoja_jabalina.jpg y las imágenes de las fichas que necesites (amarillo = lado del brazo que lanza, azul = el otro):
{lista}

Medidas: {json.dumps(m, ensure_ascii=False)}
Eventos (fotogramas): {json.dumps(ev, ensure_ascii=False)}
Tipo de lanzador: {json.dumps(tipo, ensure_ascii=False)}
{_extra(comp, mejoras)}
Sigue la guía y las referencias de más abajo: criterios, orden de importancia y límites. No ejecutes comandos.
- No corrijas como error lo que es propio de su tipo. No des una distancia estimada.
- errores: los 2–3 principales, de más a menos importante, con la ficha (0–{len(fichas) - 1}) donde mejor se ve, una sola corrección para
  pensar al lanzar y 2–3 ejercicios de la tabla del modelo.
- bien: una o dos cosas reales. No inventes errores ni aciertos.
- fichas: las {len(fichas)}, en orden. haces/mejorar/bien: 1–2 frases cada uno ("" si no aplica). corto: máximo 6 palabras.
- Si toma.lateral es falso o la salida tiene avisos, no des velocidad ni ángulos de la jabalina.
- Si una medida no cuadra con la imagen, fíate de la imagen y dilo.

GUÍA Y REFERENCIAS
{modelo}''', esquema_informe(len(fichas)))


def _redactar_disco(carpeta, medidas, ev, fichas, altura, tipo, comp, mejoras):
    skill = os.path.join(AQUI, '..', 'skill', 'analisis-tecnica-disco')
    leer = lambda *p: open(os.path.join(skill, *p), encoding='utf8').read()
    guia = leer('SKILL.md')                 # de la skill se pasan el tipo, el diagnóstico, el informe y los límites; los comandos ya los ejecuta la app
    partes = [x for x in guia.split('\n## ')[1:] if x.startswith(('3.', '4.', '6.', 'Límites'))]
    modelo = '\n\n'.join(['## ' + x for x in partes] + [leer('references', x) for x in ('modelo_ideal.md', 'tipos_lanzador.md', 'fotogramas_clave.md')])
    m = {k: medidas[k] for k in ('fases', 'apoyo_salida', 'posiciones', 'recorrido')}
    s = medidas.get('salida')
    m['salida'] = {k: v for k, v in s.items() if k != 'trayectoria'} if s else None
    lista = '\n'.join(f'{i}: {f["titulo"]} → esqueleto/p_{f["frame"]:04d}.jpg' for i, f in enumerate(fichas))
    return _preguntar(carpeta, f'''Eres entrenador de lanzamiento de disco. Analiza este lanzamiento de {"un zurdo (imágenes en espejo)" if ev.get("zurdo") else "un diestro"}
de {altura} m y escribe el informe en español, hablándole de tú, con frases cortas y claras.

Lee hoja_eventos.jpg y las imágenes de las fichas que necesites (amarillo = lado del brazo que lanza, azul = el otro):
{lista}

Medidas: {json.dumps(m, ensure_ascii=False)}
Eventos (fotogramas): {json.dumps(ev, ensure_ascii=False)}
Tipo de lanzador: {json.dumps(tipo, ensure_ascii=False)}
{_extra(comp, mejoras)}
Sigue la guía y las referencias de más abajo: criterios, orden de importancia y límites. No ejecutes comandos.
- No corrijas como error lo que es propio de su tipo de lanzador. En el resumen, di su tipo y si es provisional.
- errores: los 2–3 principales, de más a menos importante, con la ficha (0–8) donde mejor se ve, una sola corrección para
  pensar al lanzar y 2–3 ejercicios de la tabla del modelo.
- bien: una o dos cosas reales. No inventes errores ni aciertos.
- fichas: las 9, en orden. haces/mejorar/bien: 1–2 frases cada uno ("" si no aplica). corto: máximo 6 palabras.
- Si "lateral" es falso, no des velocidad, ángulo ni distancia. La separación hombro-cadera y el giro del pie son estimaciones: dilo.
- Si una medida no cuadra con la imagen, fíate de la imagen y dilo.

GUÍA Y REFERENCIAS
{modelo}''', ESQ_INFORME_DISCO)


def redactar(carpeta, medidas, ev, fichas, altura, tipo, modalidad, comp=None, mejoras=None):
    if modalidad != 'peso':
        return (_redactar_disco if modalidad == 'disco' else _redactar_jabalina)(carpeta, medidas, ev, fichas, altura, tipo, comp, mejoras)
    skill = os.path.join(AQUI, '..', 'skill', 'analisis-tecnica-peso')
    leer = lambda *p: open(os.path.join(skill, *p), encoding='utf8').read()
    partes = [x for x in leer('SKILL.md').split('\n## ')[1:] if x.startswith(('3.', '5.', 'Límites'))]
    modelo = '\n\n'.join(['## ' + x for x in partes] + [leer('references', x) for x in ('modelo_ideal.md', 'tipos_lanzador.md')])
    m = {k: medidas.get(k) for k in ('escala', 'salida', 'fases', 'caida', 'y_si', 'referencia_altura_salida', 'perfil')}
    lista = '\n'.join(f'{i}: {f["titulo"]} → esqueleto/p_{f["frame"]:04d}.jpg' for i, f in enumerate(fichas))
    return _preguntar(carpeta, f'''Eres entrenador de lanzamiento de peso. Analiza este lanzamiento {'de medio giro' if ev.get('tipo') == 'medio' else 'de parado' if ev.get('tipo') == 'parado' else 'rotatorio'} de un diestro
de {altura} m, en vista lateral, y escribe el informe en español, hablándole de tú, con frases cortas y claras.

Lee hoja_eventos.jpg y las imágenes de las fichas que necesites (amarillo = lado derecho, azul = izquierdo):
{lista}

Medidas: {json.dumps(m, ensure_ascii=False)}
Eventos (fotogramas): {json.dumps(ev)}
Tipo de lanzador: {json.dumps(tipo, ensure_ascii=False)}
{_extra(comp, mejoras)}
Sigue la guía y las referencias de más abajo: criterios, orden de importancia y límites. No ejecutes comandos.
- Si caida.valida es falso, no des velocidad, ángulo ni distancia. Si hay caida.calibrada, esa es la marca estimada principal.
- errores: los 2–3 principales, de más a menos importante, con la ficha (0–{len(fichas) - 1}) donde mejor se ve, una sola corrección para
  pensar al lanzar y 2–3 ejercicios de la tabla del modelo.
- bien: una o dos cosas reales. No inventes errores ni aciertos.
- fichas: las {len(fichas)}, en orden. haces/mejorar/bien: 1–2 frases cada uno ("" si no aplica). corto: máximo 6 palabras.
- El giro del pie derecho y la separación cadera-hombro se ven mal en lateral: si los mencionas, di que son estimaciones.
- Si una medida no cuadra con la imagen, fíate de la imagen y dilo.

GUÍA Y REFERENCIAS
{modelo}''', esquema_informe(len(fichas)))
