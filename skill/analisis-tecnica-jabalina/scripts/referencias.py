#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compara medidas.json con los valores de referencia, adaptados a sexo, nivel, modo y tipo de lanzador. Uso suelto: python referencias.py CARPETA

Origen de los rangos: references/modelo_ideal.md. El estado ayuda a decidir dónde mirar, no es un veredicto:
  bien = dentro de lo habitual · revisar = claramente fuera · limite = fuera, pero dentro del margen de medida
  estilo = fuera, pero propio de su tipo · dudoso = depende de un apoyo sin confirmar
"""
import json, os, sys

# marca (m) que separa iniciación / desarrollo / nacional / élite, con la jabalina de categoría absoluta. Operativo de esta skill.
CORTES = {('H', 800): (40, 60, 75), ('M', 600): (28, 42, 55)}
NIVELES = ('iniciacion', 'desarrollo', 'nacional', 'elite')

def nivel(sexo, gramos, marca, dado=None):
    if dado: return dado, 'indicado'
    c = CORTES.get((sexo, gramos))
    if marca is None or c is None: return 'desarrollo', 'supuesto: falta la marca o la jabalina no es la absoluta; indícalo con --nivel'
    return NIVELES[sum(marca >= x for x in c)], 'por la marca'

# Finales del Mundial de 2017 (84 m y 63 m) y Europeo sub-20 de 2009 (113 lanzamientos masculinos, 67 m): la comparación se hace con los más parecidos.
def grupo(M):
    """'junior' compara a hombres por debajo de 75 m con los del Europeo sub-20; 'elite' con las finales mundiales. En mujeres no hay datos intermedios."""
    return 'junior' if M['sexo'] == 'H' and M['nivel'] != 'elite' else 'elite'

def base_minima(M):
    """Base a partir de la que deja de ser corta, en estaturas. La usan la comparativa y los metros, para no contradecirse."""
    return .80 if M['nivel'] in ('nacional', 'elite') and M['modo'] == 'carrera' else .70

def evaluar(M, T):
    JR = grupo(M) == 'junior'; H, ini, modo, fps = M['sexo'] == 'H', M['nivel'] == 'iniciacion', M['modo'], M['fps_real']
    p, f, b, s = M['posiciones'], M['fases'], M['base'], M['salida']; dud = set(M['eventos']['dudosos']) if M['eventos']['dudoso'] else set(); L = []
    g = lambda k, c: (p.get(k) or {}).get(c)
    n = lambda x, d: f'{x:.{d}f}'.replace('.', ',')
    def mete(nombre, v, u, d, ref, lo, hi, margen, nota, ev=(), estilo=False):
        """lo, hi: límites a partir de los que se revisa. margen: error de medida. ev: apoyos de los que depende."""
        if v is None or v != v: return
        fuera = max(lo - v if lo is not None else -1, v - hi if hi is not None else -1)
        e = 'dudoso' if set(ev) & dud else 'bien' if fuera <= 0 else 'estilo' if estilo else 'limite' if fuera <= margen else 'revisar'
        L.append(dict(medida=nombre, valor=n(v, d) + u, referencia=ref, estado=e, nota=nota))
    tm = 1/fps + .005; car = modo == 'carrera'

    # 1. bloqueo
    mete('Rodilla izquierda al bloquear', g('lon', 'rodilla_izq'), '°', 0, '162 ± 9° (Europeo sub-20); 158–178° (final de 1999)' if JR else '158–178° (final de 1999, hombres)', 148 if ini else 155, None, 7,
         'La pierna debe llegar casi estirada y con el pie por delante.', ['lon'])
    mete('Rodilla izquierda: lo que cede', b.get('rodilla_izq_cede'), '°', 0, '9–19° en los que mejor bloqueaban en 1999', None, 25 if ini else 20, 7,
         'Si cede mucho, absorbe la energía en lugar de pasarla al tronco.', ['lon'])
    mete('Rodilla izquierda en la salida', g('suelta', 'rodilla_izq'), '°', 0, ('169 ± 11° (Europeo sub-20)' if JR else '162 ± 22° (final de 2017)' if H else '169 ± 17° (final de 2017)') + '; lo buscado, 160–180°', 145 if ini else 155, None, 7,
         'Debe volver a estirarse al soltar.')
    if modo != 'parado':
        mete('Frenado de la cadera, de R-on a la salida', b.get('frenado_pct'), ' %', 0, '58 ± 4 % en jóvenes de club', 45, None, 6,
             'Mide si el bloqueo detiene el cuerpo y acelera la jabalina: en élite, quien más frena lanza más lejos (r = 0,60).', ['ron'])
    # 2. posición al bloquear
    mete('Tronco al bloquear (− = atrás)', g('lon', 'tronco_incl'), '°', 0, '−18 ± 4° (Europeo sub-20)' if JR else '−7 a −18° (final de 2017)' if H else '−8 a −26° (final de 2017)', None, -5, 5,
         'Llegar inclinado atrás alarga el recorrido; si ya va delante, solo queda el brazo.', ['lon'])
    if modo != 'parado':
        mete('Base (R-on a L-on)', b.get('base_rel'), ' de la estatura', 2, ('1,83 ± 0,20 m (Europeo sub-20)' if JR else '1,48–2,26 m (final de 2017)' if H else '1,31–1,94 m (final de 2017)') + '; 0,75 de la estatura en jóvenes de club', base_minima(M), None, .08,
             'Una base corta deja menos tiempo para acelerar.' + (' En la final masculina de 2017 solo los cuatro primeros pasaron de 2 m.' if H else ''), ['ron', 'lon'])
        mete('Rodilla derecha: lo que se dobla en el último apoyo', b.get('rodilla_der_min'), '°', 0, '113 ± 8° (Europeo sub-20' + (')' if H else ', hombres)'), 95, None, 8,
             'Si se hunde, la cadera se para. En los juniors, doblarla menos se asoció a lanzar más lejos (r = 0,40).', ['ron', 'lon'])
        mete('Apoyo derecho (R-on a L-on)', f['entrega_s'], ' s', 2, '0,21 ± 0,03 s (Europeo sub-20); es estilo' if JR else '0,15–0,28 s; es estilo' if H else '0,14–0,25 s; es estilo', None, .34 if ini or not car else .29, tm,
             'Corto o largo, los dos modelos llegan igual de lejos; solo preocupa si se para.', ['ron', 'lon'])
    mete('Final (L-on a salida)', f['final_s'], ' s', 2, '0,13 ± 0,01 s (Europeo sub-20)' if JR else '0,11–0,15 s' if H else '0,13–0,16 s', None, .20 if ini else .17, tm, 'Largo suele indicar bloqueo blando: en los juniors, cuanto más corto, más lejos (r = −0,49).', ['lon'])
    # 3. brazo
    mete('Codo en el último apoyo derecho', g('ron', 'codo_der'), '°', 0, '140–172° (final de 1999)', 135, None, 8, 'Brazo largo y relajado en los cruces.', ['ron'])
    mete('Codo al bloquear', g('lon', 'codo_der'), '°', 0, ('142 ± 10° (Europeo sub-20); ' if JR else '') + '105–149° en finalistas, según el estilo', 118, None, 8, 'Doblado aquí es estilo si venía largo y se estira al soltar.', ['lon'],
         estilo=T['brazo']['valor'] == 'codo')
    mete('Mano respecto al hombro en R-on', g('ron', 'mano_hombro_m'), ' m', 2, 'unos −0,05 m en élite; −0,10 m en jóvenes', -.22, None, .06,
         'En jóvenes, la mano más alta se relacionó con lanzar más lejos (r = 0,83).', ['ron'])
    mete('Mano por detrás de la cadera al bloquear', b.get('mano_atras_m'), ' m', 2, '0,65–0,91 m (final de 1999, hombres)', .30*M['altura'], None, .08,
         'Es el recorrido que le queda para acelerar: si la mano ya está cerca de la cadera, el brazo ha tirado antes de tiempo.', ['lon'])
    mete('Jabalina al bloquear', g('lon', 'jabalina'), '°', 0, '39 ± 4° (Europeo sub-20)' if H else '39 ± 4° (Europeo sub-20, hombres)', 22, 46, 5,
         'Muy empinada, la fuerza no va a la punta: en los juniors, más inclinada se asoció a menos velocidad (r = −0,45).', ['lon'])
    mete('Codo respecto al hombro en el tirón', b.get('codo_hombro_tiron_m'), ' m', 2, 'por encima del hombro (criterio de entrenador y clínico)', 0., None, .05,
         'Codo bajo carga la cara interna del codo. Se mide 0,04 s antes de soltar; confírmalo en la imagen.', ['suelta'])
    # 4. carrera
    if car:
        mete('Velocidad al empezar el impulso', b.get('v_impulso'), ' m/s', 1, ('6,4–7,6' if H else '4,7–7,2') + ' m/s en la final de 2017', None, None, .5,
             'Dato, no nota: solo sirve la velocidad que se puede bloquear.', ['limp'])
        mete('Velocidad que se pierde en el impulso', b.get('perdida_impulso_pct'), ' %', 0, 'cuanta menos, mejor (criterio de entrenador)', None, 20, 6,
             'El cruce debe empujar adelante, no hacia arriba.', ['limp', 'ron'])
        mete('Vuelo del cruce (L-off a R-on)', f['vuelo_s'], ' s', 2, 'bajo y rasante (criterio de entrenador)', None, .25, tm, 'Un vuelo alto cae sobre el derecho y frena.', ['loff', 'ron'])
    # 5. salida y jabalina
    if s and M['toma']['lateral'] and not s['avisos']:
        mete('Ángulo de salida', s['angulo'], '°', 0, '39 ± 4° (Europeo sub-20); 34 ± 3° (final de 2017)' if JR else '28–38° (34 ± 3)' if H else '31–39° (35 ± 3)', 27, 42 if JR else 40, 2.5, 'En jóvenes, los que salían más alto lanzaban menos: primero velocidad.')
        mete('Ángulo de ataque', s.get('ataque'), '°', 0, ('1 ± 2° (Europeo sub-20); ' if JR else '') + ('5 ± 4°' if H else '6 ± 6°') + ' en 2017; lo buscado, 0–8°', -4, 10, 4, 'Punta muy por encima de la trayectoria: frena y cae antes.')
        mete('Altura de salida', s['altura_rel'], ' de la estatura', 2, '1,13 ± 0,04 en jóvenes', 1.0, None, .08, 'Baja: tronco caído, rodilla doblada o codo bajo.')
    k = M.get('cadena')
    if k: L.append(dict(medida='Orden de la cadena', valor=' → '.join(k['orden']), referencia='cadera, hombro y codo, 0,13, 0,09 y 0,06 s antes de soltar; la mano, al final',
                        estado='bien' if k['correcto'] else 'revisar', nota='Cada segmento debe llegar a su máximo antes que el siguiente.'))
    return L

if __name__ == '__main__':
    q = lambda x: json.load(open(os.path.join(sys.argv[1], x), encoding='utf8'))
    for r in evaluar(q('medidas.json'), q('tipo.json')): print(f"{r['estado']:8} {r['medida']}: {r['valor']}  (ref. {r['referencia']})")
