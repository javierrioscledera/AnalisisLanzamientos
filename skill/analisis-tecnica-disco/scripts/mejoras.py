#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Metros que se podrían ganar con cada ajuste (idea de la skill de jabalina). Uso suelto: python mejoras.py CARPETA

Parte de la marca real (o, sin ella, del alcance sin aire) y aplica la física del alcance: velocidad (lo que más se
relaciona con la distancia en disco, r = 0,95), ángulo hasta el óptimo (sin aire, descontando ~0,06 m/s por grado) y altura.
El aire cambia la marca varios metros: los metros son orientativos. Los ajustes NO se suman.
"""
import json, os, sys
import numpy as np
G = 9.81

def alcance(v, g, h):
    t = np.radians(g); return v*np.cos(t)/G*(v*np.sin(t) + np.sqrt((v*np.sin(t))**2 + 2*G*h))

def calcular(M, comparativa=None):
    s, ev = M.get('salida') or {}, M['eventos']
    if not s or not ev.get('lateral') or s.get('avisos') or s.get('valida') is False:
        return dict(partiendo_de_m=None, ajustes=[], aviso='Sin salida fiable (toma no lateral o disco sin ver): no se pueden calcular metros.')
    v, a, h = s['v'], s['angulo'], s['altura']; R0 = alcance(v, a, h)
    D = M.get('marca_real') or (s.get('calibrada') or {}).get('marca') or R0; f = D/R0
    n = lambda x, d=0: f'{x:.{d}f}'.replace('.', ','); L = []
    def mete(aj, ahora, obj, m, base, conf, lo=.7):
        if m >= .2: L.append(dict(ajuste=aj, ahora=ahora, objetivo=obj, metros=[round(lo*m, 1), round(m, 1)], base=base, confianza=conf))
    mete('Salir 1 m/s más rápido', n(v, 1) + ' m/s', n(v + 1, 1) + ' m/s', f*(alcance(v + 1, a, h) - R0),
         'física del alcance (sin aire). Es lo que dan transición rápida, bloqueo firme y órbita alto-bajo-alto', 'alta', lo=1)
    q = np.arange(28, 44.1, .5); r = [alcance(v - .06*(x - a), x, h) for x in q]; o = float(q[int(np.argmax(r))])
    if abs(o - a) >= 3: mete('Salir más alto' if o > a else 'Salir más plano', n(a, 1) + '°', n(o) + '°', f*(max(r) - R0), 'física sin aire; con viento de cara el óptimo baja', 'baja')
    L.sort(key=lambda x: -x['metros'][1])
    return dict(partiendo_de_m=round(D, 1), origen='marca real' if M.get('marca_real') else 'alcance sin aire', ajustes=L,
                tecnica_sin_metros=[x['medida'] for x in (comparativa or {}).get('medidas', []) if x['estado'] in ('revisar', 'limite')],
                aviso='No sumes los ajustes. El aire cambia la marca varios metros: son orientativos.')

def imprimir(R):
    if R['partiendo_de_m']: print(f"Metros que ganarías (partiendo de {R['partiendo_de_m']} m, {R['origen']}):")
    for r in R['ajustes']: print(f"  +{r['metros'][0]} a +{r['metros'][1]} m  {r['ajuste']}: {r['ahora']} → {r['objetivo']}  [confianza {r['confianza']}]")
    print(' ', R['aviso'])

if __name__ == '__main__':
    q = lambda x: json.load(open(os.path.join(sys.argv[1], x), encoding='utf8')) if os.path.exists(os.path.join(sys.argv[1], x)) else None
    imprimir(calcular(q('medidas.json'), q('comparativa.json')))
