#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compara un análisis de peso con sus referencias, adaptadas al nivel y al tipo de lanzador (idea tomada de la skill de jabalina).
Uso suelto: python3 referencias.py CARPETA

Estado (ayuda a decidir dónde mirar, no es un veredicto):
  bien = dentro de lo habitual · revisar = claramente fuera · limite = fuera, pero dentro del error de medida
  estilo = fuera, pero propio de su tipo de lanzador (no se corrige) · dudoso = depende de un apoyo sin confirmar
Origen de las cifras: references/modelo_ideal.md y references/tipos_lanzador.md (Čoh et al. 2008, Linthorne 2001, Lenz y Rappl).
Los umbrales por nivel son operativos de esta skill: los estudios solo dan valores de élite.
"""
import json, os, sys

# marca (m) que separa iniciación / desarrollo / nacional / élite con el peso de su categoría absoluta (7,26 kg hombres, 4 kg mujeres)
CORTES = {'H': (10, 14, 18), 'M': (9, 13, 17)}
NIVELES = ('iniciacion', 'desarrollo', 'nacional', 'elite')

def nivel(sexo, marca, dado=None):
    if dado: return dado, 'indicado'
    if marca is None or sexo not in CORTES: return 'desarrollo', 'supuesto: falta la marca; indícalo con --nivel'
    return NIVELES[sum(marca >= x for x in CORTES[sexo])], 'por la marca'

def cargar(d):
    q = lambda x: json.load(open(os.path.join(d, x), encoding='utf8')) if os.path.exists(os.path.join(d, x)) else {}
    return q('medidas.json'), q('eventos.json'), q('tipo.json')

def evaluar(M, E, T, sexo='H', nivel_dado=None):
    f, s, inf = M.get('fases') or {}, M.get('salida') or {}, M.get('info') or {}
    c = M.get('caida') or {}; niv, _ = nivel(sexo, c.get('marca_real'), nivel_dado); i = NIVELES.index(niv)
    fps = inf.get('fps_real') or 30; tm = 1/fps + .005; dud = bool(E.get('dudoso')); L = []
    tipo = E.get('tipo', 'giro'); H = (M.get('perfil') or {}).get('altura') or 1.80
    emp = ((T or {}).get('empuje') or {}).get('valor')
    n = lambda x, d: f'{x:.{d}f}'.replace('.', ',')
    def mete(nombre, v, u, d, ref, lo, hi, margen, nota, depende=True, estilo=False):
        if v is None or v != v: return
        fuera = max(lo - v if lo is not None else -1, v - hi if hi is not None else -1)
        e = 'bien' if fuera <= 0 else 'dudoso' if depende and dud else 'estilo' if estilo else 'limite' if fuera <= margen else 'revisar'
        L.append(dict(medida=nombre, valor=n(v, d) + u, referencia=ref, estado=e, nota=nota))
    # 1. ritmo del final (giro)
    if tipo == 'giro':
        mete('R-on → L-on (segundo apoyo simple)', f.get('t_Ron_Lon'), ' s', 2, '0,22–0,24 s en élite (Čoh 2008)', None, (.36, .32, .28, .26)[i], tm,
             'Es lo que más separa a un lanzador de club de uno de élite: el izquierdo tiene que llegar pronto a la posición de fuerza.')
        v = E.get('vuelo_s')
        if v is not None: mete('Vuelo (L-off → R-on)', v, ' s', 2, 'bajo y corto, 0–0,10 s (criterio de entrenador)', None, .12, tm,
                               'Un vuelo alto cae sobre el derecho y frena el giro. Negativo = el izquierdo sale cuando el derecho ya apoya (zancada).')
    mete('L-on → salida (empuje)', f.get('t_Lon_salida'), ' s', 2, '0,10–0,12 s en élite (Čoh 2008)', None, (.24, .20, .17, .15)[i], tm,
         'Largo suele indicar bloqueo blando o brazo que empuja antes que la cadera.')
    # 2. posición de fuerza y bloqueo
    mete('Rodilla derecha en L-on', f.get('rodilla_der_en_Lon'), '°', 0, '110–130° (pierna cargada)', 100, 140, 8, 'Muy estirada no queda pierna para empujar; muy hundida, cuesta levantarse a tiempo.')
    mete('Tronco en L-on (− = atrás)', f.get('tronco_incl_en_Lon'), '°', 0, 'hacia atrás, por debajo de −5°', None, -5, 5, 'Si el tronco ya va delante al apoyar el izquierdo, el recorrido del peso se acorta.')
    mete('Subida de la cadera antes de L-on', f.get('subida_cadera_antes_de_Lon_m'), ' m', 2, 'nada o casi nada (< 0,03 m)', None, .03, .02, 'Levantarse antes de apoyar el izquierdo gasta la pierna derecha en vacío.')
    k0, kmin = f.get('rodilla_izq_en_Lon'), f.get('rodilla_izq_min_Lon_a_salida')
    mete('Rodilla izquierda en L-on', k0, '°', 0, 'casi estirada, ≥ 140°', 135, None, 7, 'La pierna izquierda es el freno que pasa la velocidad al tronco.')
    if k0 is not None and kmin is not None:
        mete('Rodilla izquierda: lo que cede de L-on a la salida', k0 - kmin, '°', 0, 'nada o muy poco (< 10°)', None, 10, 7, 'Si cede, absorbe la energía en lugar de pasarla al peso.')
    mete('Rodilla izquierda en la salida', f.get('rodilla_izq_en_salida'), '°', 0, 'estirada, 165–180°', 160, None, 7, 'Debe acabar estirada al soltar.', depende=False)
    mete('Recorrido de la mano (L-on → salida)', f.get('recorrido_mano_m'), ' m', 2, f'1,41–1,69 m en élite (≈{n(.76*H, 2)}–{n(.87*H, 2)} m para tu estatura)', .70*H, None, .1,
         'Un recorrido corto deja menos tiempo para acelerar el peso. En 2D es aproximado.')
    # 3. salida (solo con toma lateral fiable)
    if s.get('v') and not s.get('no_fiable') and c.get('valida', True):
        ref = M.get('referencia_altura_salida') or [1.09*H, 1.17*H]
        mete('Ángulo de salida', s.get('angulo'), '°', 1, '34–39° en élite; el óptimo propio suele ser algo menor', 31, 41, 2.5,
             'Muy plano o muy alto pierde metros; con poca velocidad, el óptimo baja.', depende=False)
        mete('Altura de salida', s.get('altura'), ' m', 2, f'{n(ref[0], 2)}–{n(ref[1], 2)} m para tu estatura y envergadura', ref[0], None, .08,
             'Baja: tronco caído, pierna izquierda doblada o brazo que no termina.', depende=False)
    return dict(nivel=niv, tipo_lanzamiento=tipo, medidas=L)

if __name__ == '__main__':
    R = evaluar(*cargar(sys.argv[1]))
    print('Nivel:', R['nivel'])
    for r in R['medidas']: print(f"{r['estado']:8} {r['medida']}: {r['valor']}  (ref. {r['referencia']})")
