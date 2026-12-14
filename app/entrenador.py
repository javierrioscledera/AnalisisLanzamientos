# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Entrenador automático: convierte las medidas en un informe con los criterios de modelo_ideal.md.

No necesita internet. Devuelve el mismo formato que la revisión con Claude (revision_claude.py):
  resumen, errores[{titulo, nivel, ficha, que_pasa, importa, causa, correccion, ejercicios}],
  bien[], fichas[8]{estado, haces, mejorar, bien, corto}, dudas[]
"""

# Orden de las fichas que genera analizar.py en spec_base.json
GIRO, DESPEGUE, RON, TRANSICION, LON, EMPUJE, SALIDA, FINAL = range(8)

EJ = {
    'izquierdo_tarde': ['Sudafricanos buscando el "ta-tá"', 'Medio giro con énfasis en la pierna izquierda',
                        'Giros sin peso sobre una línea'],
    'se_levanta': ['Lanzamientos desde posición de fuerza con pausa abajo', 'Medio giro "bajo"',
                   'Balón medicinal en rotación'],
    'bloqueo': ['Lanzamientos de parado contra un tope en el pie izquierdo', 'Saltos unilaterales',
                'Balón medicinal con bloqueo'],
    'recorrido': ['Lanzamientos de parado lentos con pausa',
                  'Lanzamientos con 6 kg cuidando la línea peso-cuello-codo'],
    'angulo': ['Lanzar por encima de una referencia (cuerda o listón a 3–4 m)',
               'Trabajar el empuje de piernas hacia arriba y adelante'],
    'velocidad': ['Lanzamientos con implementos ligeros (6 kg)', 'Pliometría', 'Levantamientos olímpicos'],
    'posicion': ['Lanzamientos desde posición de fuerza con pausa abajo', 'Medio giro con pausa'],
}


def n(x, d=2):
    """Número con coma decimal."""
    return f'{x:.{d}f}'.replace('.', ',')


def lateral(ev):
    """El pie izquierdo avanza ~1,5 m hasta el contenedor; si en la imagen es mucho menos, la toma va en diagonal."""
    return ev.get('avance_izq_m') is None or ev['avance_izq_m'] >= 1.1


def tiempo_fiable(t, ev):
    """Sin revisar a mano, no se da por bueno un tiempo entre apoyos raro o muy corto si se confundían las piernas."""
    if t is None or not 0 < t <= .5:
        return False
    return bool(ev.get('manual')) or not (ev.get('dudoso') or (ev.get('cambios_lado', 0) >= 8 and t <= .2))


def caida(m):
    """La caída que da por principal la skill: la ajustada con las marcas reales, si la hay."""
    c = dict(m['caida'])
    k = c.get('calibrada')
    if k:
        c.update(marca_estimada=k['marca'], intervalo_90=k['intervalo_90'], marcas_usadas=k['pares'], sin_ajustar=c['marca_estimada'])
    return c


def salida_fiable(m, ev):
    s = m['salida']
    if 'perfil' in m:                       # decide la skill; los avisos se enseñan aparte
        return m['caida'].get('valida', True) and 'solo la mano' not in s['fuente'] and not s.get('aviso_fps')
    return lateral(ev) and 'solo la mano' not in s['fuente'] and not s.get('avisos') and not s.get('aviso_fps')


def dudas(m, ev):
    s, _e, fps = m['salida'], m['escala'], m['info']['fps_real']
    d = []
    if ev.get('dudoso'):
        d.append('No se han distinguido bien los apoyos: los que ves son aproximados. Corrígelos en «Revisar apoyos».')
    elif ev.get('cambios_lado', 0) >= 8 and not ev.get('manual'):
        d.append('En este vídeo cuesta distinguir una pierna de la otra (poca luz o lanzador pequeño). Comprueba los apoyos en «Revisar apoyos».')
    if not lateral(ev):
        d.append('La cámara no está en lateral: el peso se aleja de ella o se acerca. Velocidad, ángulo y caída no se pueden '
                 'medir así, y los ángulos de rodilla y tronco son aproximados. Los tiempos sí valen.')
        s = dict(s, aviso_fps=None, avisos=[])
    if s.get('aviso_fps'):
        d.append(s['aviso_fps'])
    if 'solo la mano' in s['fuente'] and lateral(ev):
        d.append('No se ha visto el peso en vuelo: velocidad, ángulo y caída salen de la mano y son poco fiables. '
                 'Puedes marcarlo a mano, más abajo.')
    elif lateral(ev) and s.get('puntos_usados', 0) < 8:
        d.append(f'Solo hay {s["puntos_usados"]} puntos del peso en vuelo: la velocidad y el ángulo son orientativos.')
    d += s.get('avisos', [])
    c = m.get('caida') or {}
    if c.get('valida') is False and lateral(ev):
        d.append('Distancia no calculada: ' + c['motivo'])
    elif c.get('orientativa'):
        d.append(c['aviso'])
    t = m['fases'].get('t_Ron_Lon')
    if t is not None and not 0 < t <= 0.5:
        d.append(f'El tiempo entre apoyos sale {n(t)} s, que no es normal: corrígelo en «Revisar apoyos».')
    if m['info'].get('camara_px', 0) >= 5:
        d.append(f'La cámara se movió (hasta {m["info"]["camara_px"]:.0f} píxeles). Está corregido, '
                 'pero con trípode las medidas serían mejores.')
    if fps <= 35:
        d.append(f'A {fps:.0f} imágenes por segundo, cada tiempo tiene un margen de ±{n(1 / fps, 3)} s. '
                 'Grabar a 120–240 fps lo mejora mucho.')
    return d


def informe(m, ev, altura):
    f, s = m['fases'], m['salida']
    err, bien = [], []
    fichas = [dict(estado='neutro', haces='', mejorar='', bien='', corto='') for _ in range(8)]

    def falla(peso, ficha, titulo, que, importa, causa, corr, ej, corto):
        err.append(dict(peso=peso, nivel='principal' if peso >= 2 else 'leve', ficha=ficha, titulo=titulo,
                        que_pasa=que, importa=importa, causa=causa, correccion=corr, ejercicios=EJ[ej]))
        x = fichas[ficha]
        x['estado'] = 'mejorar'
        x['mejorar'] = (x['mejorar'] + ' ' + corr).strip()
        x['corto'] = x['corto'] if x['corto'] and x.get('_p', 0) >= peso else corto
        x['_p'] = max(peso, x.get('_p', 0))

    def acierta(ficha, txt, corto):
        bien.append(txt)
        x = fichas[ficha]
        x['bien'] = (x['bien'] + ' ' + txt).strip()
        if x['estado'] != 'mejorar':
            x['estado'] = 'bien'
            x['corto'] = corto

    # 1. R-on -> L-on
    t = f.get('t_Ron_Lon')
    if tiempo_fiable(t, ev):
        if t > 0.28:
            falla(4, TRANSICION, 'El pie izquierdo tarda en llegar',
                  f'Entre el apoyo del derecho en el centro y el del izquierdo en el contenedor pasan {n(t)} s. '
                  'En élite son 0,22–0,24 s; más de 0,28 s es esperar demasiado.',
                  'Mientras esperas al izquierdo el peso pierde velocidad y la cadera se adelanta sin apoyo contra el que empujar.',
                  'Lo habitual es que la pierna izquierda vaya pasiva o abierta en el aire, en vez de recogida junto a la derecha.',
                  'Piensa «ta-tá»: nada más pisar con el derecho, clava el izquierdo.', 'izquierdo_tarde',
                  f'Izquierdo tarde: {n(t)} s')
        elif t <= 0.25:
            acierta(TRANSICION, f'El izquierdo llega rápido: {n(t)} s después del derecho.', f'Izquierdo rápido: {n(t)} s')

    # 1b. L-on -> salida
    te = f.get('t_Lon_salida')
    if te is not None and 0.2 <= te <= .6 and (ev.get('manual') or not ev.get('dudoso')):
        falla(3.5, EMPUJE, 'El empuje final es lento',
              f'Desde que apoya el izquierdo hasta que sale el peso pasan {n(te)} s; en élite son 0,10–0,12 s.',
              'En el último doble apoyo se gana el 86–90 % de la velocidad, y más en un lanzador compacto: si dura 0,20 s o más, se pierde.',
              'Suele venir de entrar al centro con una zancada larga y quedarte «sentado» atrás.',
              'En cuanto notes el izquierdo en el suelo, dispara: piernas y cadera de golpe.', 'velocidad', f'Empuje lento: {n(te)} s')
    elif te is not None and 0 < te <= .14 and (ev.get('manual') or not ev.get('dudoso')):
        acierta(EMPUJE, f'Empuje final rápido: {n(te)} s.', f'Empuje rápido: {n(te)} s')

    # 2. Se levanta antes de L-on
    sub = f.get('subida_cadera_antes_de_Lon_m')
    if sub is not None and sub == sub and sub < 0.4:
        if sub > 0.03:
            falla(3 if sub > 0.06 else 1.5, LON, 'Te levantas antes de apoyar el izquierdo',
                  f'La cadera sube unos {sub * 100:.0f} cm antes de que apoye el pie izquierdo (debería subir menos de 3 cm).',
                  'Gastas la extensión de piernas antes del doble apoyo, que es donde se gana el 86–90 % de la velocidad.',
                  'Extiendes la pierna derecha para esperar al izquierdo.',
                  'Quédate «sentado» sobre la derecha hasta notar el izquierdo en el suelo.', 'se_levanta',
                  f'Cadera +{sub * 100:.0f} cm antes de tiempo')
        else:
            acierta(LON, 'Aguantas bajo hasta que apoya el izquierdo.', 'Llegas bajo')

    # 3. Bloqueo izquierdo
    k0, kmin, k1 = f.get('rodilla_izq_en_Lon'), f.get('rodilla_izq_min_Lon_a_salida'), f.get('rodilla_izq_en_salida')
    if None not in (k0, kmin, k1) and k0 == k0 and kmin == kmin and k1 == k1:
        cede = k0 - kmin
        if cede > 10:
            falla(3 if cede > 20 else 2, EMPUJE, 'El bloqueo izquierdo cede',
                  f'La rodilla izquierda se dobla de {k0:.0f}° a {kmin:.0f}° durante el empuje.',
                  'Si la pierna izquierda cede, el lado izquierdo no frena y esa velocidad no pasa al peso.',
                  'Apoyas con la pierna blanda o con el cuerpo ya encima del pie izquierdo.',
                  'Apoya el izquierdo firme y empuja el suelo hacia abajo: la pierna es un poste.', 'bloqueo',
                  f'Rodilla izq. cede {cede:.0f}°')
        else:
            acierta(EMPUJE, f'El bloqueo izquierdo aguanta ({k0:.0f}° al apoyar, {k1:.0f}° en la salida).', 'Bloqueo firme')

    # 4. Posición de fuerza
    kd, tr = f.get('rodilla_der_en_Lon'), f.get('tronco_incl_en_Lon')
    if kd is not None and kd == kd:
        if kd > 138:
            falla(2, LON, 'Llegas a la posición de fuerza con la derecha estirada',
                  f'La rodilla derecha está a {kd:.0f}° cuando apoya el izquierdo; bien cargada serían unos 110–130°.',
                  'Con la pierna casi recta queda poco recorrido para empujar.',
                  'Aterrizas alto en el centro o te levantas al esperar al izquierdo.',
                  'Cae en el centro con la rodilla doblada y mantenla así.', 'posicion', f'Rodilla der. {kd:.0f}°: alta')
        elif kd < 95:
            falla(1.5, LON, 'Te hundes sobre la pierna derecha',
                  f'La rodilla derecha está a {kd:.0f}° cuando apoya el izquierdo; lo normal son 110–130°.',
                  'Desde tan abajo cuesta extender rápido.', 'Vuelo alto o pierna derecha que no amortigua a tiempo.',
                  'Vuelo más bajo y raso, y pisa activo en el centro.', 'posicion', f'Rodilla der. {kd:.0f}°: hundida')
        else:
            acierta(LON, f'Pierna derecha bien cargada en la posición de fuerza ({kd:.0f}°).', f'Rodilla der. {kd:.0f}°')
    if tr is not None and tr == tr:
        if tr > 8:
            falla(2, LON, 'El tronco llega adelantado',
                  f'Al apoyar el izquierdo el tronco está {tr:.0f}° hacia delante; debería ir vertical o algo atrás.',
                  'Acorta el recorrido del peso y quita trabajo a las piernas.',
                  'Los hombros adelantan a la cadera durante el giro.',
                  'Deja el pecho mirando atrás y que la cadera llegue primero.', 'posicion', f'Tronco {tr:.0f}° adelante')
        elif tr < 0:
            acierta(LON, f'El tronco llega atrás ({abs(tr):.0f}°): buen recorrido por delante.', 'Tronco atrás')

    # 5. Recorrido de la mano
    rec = f.get('recorrido_mano_m')
    if rec is not None and rec == rec:
        if rec < 1.2:
            falla(1.5, EMPUJE, 'Recorrido de empuje corto',
                  f'La mano recorre unos {n(rec)} m desde el apoyo del izquierdo hasta la salida (élite: 1,41–1,69 m; dato aproximado).',
                  'Menos recorrido es menos tiempo acelerando el peso.', 'El codo cae o los hombros se abren pronto.',
                  'Hombros cerrados y peso pegado al cuello hasta que la cadera haya girado.', 'recorrido',
                  f'Recorrido {n(rec)} m')
        elif 1.35 <= rec <= 2.2:
            acierta(EMPUJE, f'Buen recorrido de la mano: unos {n(rec)} m.', f'Recorrido {n(rec)} m')

    # 6. Salida
    if salida_fiable(m, ev):
        a = s['angulo']
        if a < 33:
            falla(2.5 if a < 31 else 1.5, SALIDA, 'Salida plana',
                  f'El peso sale a {a:.0f}°; lo recomendable son 34–39°.',
                  'El peso cae antes de aprovechar la velocidad que llevas.',
                  'El empuje va más hacia delante que hacia arriba, o el tronco se cae al soltar.',
                  'Empuja con las piernas hacia arriba y lanza por encima de un listón imaginario.', 'angulo', f'Salida plana: {a:.0f}°')
        elif a > 41:
            falla(2, SALIDA, 'Salida demasiado alta', f'El peso sale a {a:.0f}°; lo recomendable son 34–39°.',
                  'Al subir tanto el ángulo se pierde velocidad de salida.', 'Tronco muy atrás en el empuje final.',
                  'Lleva el pecho hacia delante a la vez que extiendes.', 'angulo', f'Salida alta: {a:.0f}°')
        elif 34 <= a <= 39:
            acierta(SALIDA, f'Ángulo de salida en el rango bueno ({a:.0f}°).', f'Ángulo {a:.0f}°')

    # Descripción de cada ficha
    v = ev.get('vuelo_s')
    h = lambda k: f.get(k) if f.get(k) is not None and f.get(k) == f.get(k) else None
    fichas[GIRO]['haces'] = 'Giras sobre el pie izquierdo. Comprueba que el barrido de la derecha es amplio y que la cadera no sube.'
    fichas[DESPEGUE]['haces'] = ('Despega el pie izquierdo hacia el centro.' if v is None or v > 0 else
                                 'El izquierdo sigue en el suelo cuando ya apoya el derecho: es una zancada, sin vuelo.')
    if v is not None and 0 < v < 0.6:
        fichas[DESPEGUE]['haces'] += f' El vuelo dura {n(v)} s; cuanto más bajo y corto, mejor.'
    fichas[RON]['haces'] = 'Apoyas el derecho en el centro' + (
        f' con la rodilla a {h("rodilla_der_en_Ron"):.0f}°.' if h('rodilla_der_en_Ron') else '.') + \
        ' El pie debe caer sobre la punta y seguir girando (en lateral hay que valorarlo a ojo).'
    fichas[TRANSICION]['haces'] = 'Estás sobre la derecha esperando al pie izquierdo.'
    fichas[LON]['haces'] = 'Apoya el izquierdo.' + (f' Rodilla derecha a {kd:.0f}°' if h('rodilla_der_en_Lon') else '') + (
        f' y tronco {abs(tr):.0f}° hacia {"delante" if tr > 0 else "atrás"}.' if h('tronco_incl_en_Lon') is not None else '.')
    fichas[EMPUJE]['haces'] = 'Empujas en doble apoyo' + (
        f': {n(f["t_Lon_salida"])} s desde que apoya el izquierdo hasta que sale el peso.' if f.get('t_Lon_salida') else '.')
    fichas[SALIDA]['haces'] = (f'Sueltas el peso a {n(s["v"], 1)} m/s, {s["angulo"]:.0f}° y {n(s["altura"])} m de altura.'
                               if salida_fiable(m, ev) else 'Sueltas el peso. Los datos de salida de este vídeo no son fiables.')
    fichas[FINAL]['haces'] = 'Recuperación. Busca equilibrio, con el pecho siguiendo la dirección del lanzamiento.'
    for x in fichas:
        x.pop('_p', None)

    err.sort(key=lambda e: -e['peso'])
    for i, e in enumerate(err):
        if i >= 3:
            e['nivel'] = 'leve'
        del e['peso']
    if not err:
        res = 'No aparece ningún error claro en las medidas de este lanzamiento.'
    else:
        res = f'Lo primero que hay que trabajar: {err[0]["titulo"][0].lower() + err[0]["titulo"][1:]}.'
        if bien:
            res += f' A favor: {bien[0][0].lower() + bien[0][1:]}'
    return dict(autor='automatico', resumen=res, errores=err, bien=bien, fichas=fichas, dudas=dudas(m, ev))


def sin_giro(inf, tipo):
    """Medio giro y parado tienen otras siete fichas: recoloca los textos y quita lo que solo existe en el giro completo."""
    sitio = {'medio': {0: 0, 1: 1, 2: 2, 3: 2, 4: 3, 5: 4, 6: 5, 7: 6}, 'parado': {0: 0, 1: 0, 2: 1, 3: 1, 4: 2, 5: 3, 6: 5, 7: 6}}[tipo]
    haces = {'medio': ['Partes con el derecho en el centro.', 'Despega el izquierdo y pivotas sobre el derecho.', 'La izquierda viaja hacia el contenedor.'],
             'parado': ['Preparación.', 'Cargas el peso atrás, sobre la derecha.', 'Posición de fuerza: el punto más bajo antes de empujar.']}[tipo]
    nuevas = [dict(estado='neutro', haces=haces[k] if k < 3 else '', mejorar='', bien='', corto='') for k in range(7)]
    if tipo == 'parado':
        nuevas[4]['haces'] = 'Empujas contra la pierna izquierda.'
    for k, f in enumerate(inf['fichas']):
        x = nuevas[sitio[k]]
        if sitio[k] >= 3 and f['haces']:
            x['haces'] = f['haces']
        for c in ('mejorar', 'bien'):
            x[c] = (x[c] + ' ' + f[c]).strip()
        if f['estado'] == 'mejorar' or x['estado'] == 'neutro':
            x.update(estado=f['estado'], corto=f['corto'])
    for e in inf['errores']:
        e['ficha'] = sitio[e['ficha']]
    return dict(inf, fichas=nuevas)


def marcas(i):
    """Qué se dibuja encima de cada fotograma."""
    rd = dict(tipo='angulo', puntos=['rhip', 'rkn', 'rank'], texto='rodilla der.')
    ri = dict(tipo='angulo', puntos=['lhip', 'lkn', 'lank'], texto='rodilla izq.', color=[90, 200, 255])
    pie = lambda p: dict(tipo='circulo', en=p)         # sin texto: se solaparía con el del ángulo
    return {GIRO: [ri], DESPEGUE: [pie('lank')], RON: [rd, pie('rank')],
            TRANSICION: [rd, pie('lank')], LON: [rd, pie('lank')],
            EMPUJE: [rd, ri], SALIDA: [ri, dict(tipo='angulo', puntos=['rsh', 'rel', 'rwr'], texto='codo')],
            FINAL: []}[i]
