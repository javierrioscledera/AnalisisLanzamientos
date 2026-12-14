#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Metros que se podrían ganar con cada ajuste (idea tomada de la skill de jabalina). Uso suelto: python3 mejoras.py CARPETA

En peso la caída es física pura (sin aire que cuente): se parte de la marca real (o, si falta, de la estimada) y se calcula
cuánto cambia el alcance al cambiar velocidad, ángulo o altura de salida, manteniendo lo demás.
  velocidad:  cada +0,5 m/s, la equivalencia física. Es lo que aportan casi todos los arreglos técnicos (ritmo, bloqueo, empuje).
  ángulo:     hasta el óptimo propio, descontando que al subir el ángulo se pierde velocidad (~0,03 m/s por grado; Linthorne 2001).
  altura:     hasta lo esperable para la estatura y la envergadura (+0,1 m ≈ +0,1 m de marca).
Los errores técnicos (ritmo, bloqueo...) no tienen una relación publicada con los metros: se traducen a velocidad y se dice.
Los ajustes NO se suman.
"""
import json, os, sys
import numpy as np
G = 9.81

def alcance(v, g, h):
    t = np.radians(g); return v*np.cos(t)/G*(v*np.sin(t) + np.sqrt((v*np.sin(t))**2 + 2*G*h))

def calcular(M, comparativa=None):
    s, c = M.get('salida') or {}, M.get('caida') or {}
    if not s.get('v') or s.get('no_fiable') or c.get('valida') is False:
        return dict(partiendo_de_m=None, ajustes=[], aviso='Sin salida fiable (toma no lateral o peso sin ver): no se pueden calcular metros.')
    v, a, h = s['v'], s['angulo'], s['altura']; R0 = alcance(v, a, h)
    D = c.get('marca_real') or (c.get('calibrada') or {}).get('marca') or c.get('marca_estimada'); f = D/R0   # se escala a la marca real
    origen = 'marca real' if c.get('marca_real') else 'estimación (sin marca real)'
    n = lambda x, d=0: f'{x:.{d}f}'.replace('.', ','); L = []
    def mete(ajuste, ahora, objetivo, m, base, confianza, lo=.7):
        if m < .05: return
        L.append(dict(ajuste=ajuste, ahora=ahora, objetivo=objetivo, metros=[round(lo*m, 2), round(m, 2)], base=base, confianza=confianza))
    mete('Salir 0,5 m/s más rápido', n(v, 1) + ' m/s', n(v + .5, 1) + ' m/s', f*(alcance(v + .5, a, h) - R0),
         'física del alcance. Es lo que dan, sumados, un apoyo R-on → L-on más corto, un bloqueo firme y un empuje que empieza en la cadera', 'alta', lo=1)
    q = np.arange(25, 45.1, .5); r = [alcance(v - .03*(x - a), x, h) for x in q]; o = float(q[int(np.argmax(r))])
    if abs(o - a) >= 2: mete(('Salir más alto' if o > a else 'Salir más plano'), n(a, 1) + '°', n(o) + '° (óptimo propio)', f*(max(r) - R0),
                             'física del alcance, descontando la velocidad que se pierde al subir el ángulo (Linthorne 2001)', 'media')
    ref = M.get('referencia_altura_salida')
    if ref and h < ref[0]: mete('Soltar más alto (tronco arriba, izquierda estirada, brazo hasta el final)', n(h, 2) + ' m', n(ref[0], 2) + ' m',
                                f*(alcance(v, a, ref[0]) - R0), 'física del alcance', 'media')
    malos = [x['medida'] for x in (comparativa or {}).get('medidas', []) if x['estado'] in ('revisar', 'limite')]
    L.sort(key=lambda x: -x['metros'][1])
    return dict(partiendo_de_m=round(D, 2), origen=origen, ajustes=L, tecnica_sin_metros=malos,
                aviso='No sumes los ajustes. Los fallos técnicos de la lista no tienen metros propios: su efecto es la velocidad de salida.')

def imprimir(R):
    if R['partiendo_de_m']: print(f"Metros que ganarías (partiendo de {n_(R['partiendo_de_m'])} m, {R['origen']}):")
    for r in R['ajustes']: print(f"  +{n_(r['metros'][0])}{'' if r['metros'][0] == r['metros'][1] else ' a +' + n_(r['metros'][1])} m  {r['ajuste']}: {r['ahora']} → {r['objetivo']}  [confianza {r['confianza']}]")
    print(' ', R['aviso'])

def n_(x): return f'{x:.2f}'.replace('.', ',')

if __name__ == '__main__':
    d = sys.argv[1]; q = lambda x: json.load(open(os.path.join(d, x), encoding='utf8')) if os.path.exists(os.path.join(d, x)) else None
    imprimir(calcular(q('medidas.json'), q('comparativa.json')))
