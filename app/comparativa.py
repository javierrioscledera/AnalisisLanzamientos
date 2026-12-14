# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lo que dice la skill de cada medida (comparativa.json y mejoras.json), listo para la pantalla y para el informe automático.

La skill decide qué está bien, qué hay que revisar, qué es estilo y cuántos metros se ganarían. Aquí solo se lee y se pone en frases.
"""

# (comienzo del nombre de la medida, comienzo del título del error del informe al que corresponde)
TITULOS = {
    'peso': {'R-on → L-on': 'El pie izquierdo tarda', 'L-on → salida': 'El empuje final es lento', 'Rodilla derecha en L-on': ('Llegas a la posición', 'Te hundes sobre'),
             'Tronco en L-on': 'El tronco llega adelantado', 'Subida de la cadera': 'Te levantas antes', 'Rodilla izquierda: lo que cede': 'El bloqueo izquierdo cede',
             'Recorrido de la mano': 'Recorrido de empuje corto', 'Ángulo de salida': ('Salida plana', 'Salida demasiado alta')},
    'disco': {'Transición': 'El pie izquierdo tarda', 'Vuelo': 'Vuelo largo', 'Subida de cadera': 'Te levantas antes',
              'Rodilla izquierda: mínimo': 'El bloqueo izquierdo cede', 'Ángulo de salida': ('Salida plana', 'Salida demasiado alta')}}
ESTADOS = {'bien': 'bien', 'revisar': 'a mejorar', 'limite': 'en el límite', 'estilo': 'es su estilo', 'dudoso': 'apoyo sin confirmar'}


def medidas(c):
    """Peso y disco guardan {medidas: [...]}; jabalina, la lista directamente."""
    return (c or {}).get('medidas', []) if isinstance(c, dict) else c or []


def ajustar(inf, c, modalidad):
    """Deja el informe automático de acuerdo con la skill: lo que ella da por bueno, por estilo o por dudoso no es un error."""
    for med in medidas(c):
        t = next((t for k, t in TITULOS[modalidad].items() if med['medida'].startswith(k)), None)
        e = t and next((e for e in inf['errores'] if e['titulo'].startswith(t)), None)
        if not e:
            continue
        if med['estado'] == 'limite':
            e['nivel'] = 'leve'
        elif med['estado'] != 'revisar':
            inf['errores'].remove(e)
            f = inf['fichas'][e['ficha']]
            if not any(x['ficha'] == e['ficha'] for x in inf['errores']):
                f.update(estado='bien' if f['bien'] else 'neutro', mejorar='', corto='')
    pr = [e for e in inf['errores'] if e['nivel'] == 'principal']
    if pr:
        inf['resumen'] = f'Lo primero que hay que trabajar: {pr[0]["titulo"][0].lower() + pr[0]["titulo"][1:]}.'
        if inf['bien']:
            inf['resumen'] += f' A favor: {inf["bien"][0][0].lower() + inf["bien"][0][1:]}'
    elif not inf['resumen'].startswith('Antes de valorar'):
        inf['resumen'] = 'No aparece ningún error claro para tu nivel en las medidas de este lanzamiento.'
    return inf
