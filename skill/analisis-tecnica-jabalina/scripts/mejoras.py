#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Metros que se podrían ganar con cada ajuste. Uso suelto: python mejoras.py CARPETA

No calcula dónde cae la jabalina: parte de la marca real (o, si falta, de la velocidad de salida) y aplica a cada ajuste un porcentaje.
De dónde sale cada porcentaje:
  rodilla:                pendiente en las finales del Mundial de 2017 (0,13–0,14 % por grado) y en 113 lanzamientos del Europeo sub-20 de 2009 (0,25 %).
  base y ataque:          pendiente en esas mismas finales (13 hombres y 12 mujeres).
  ángulo y velocidad:     física del alcance; al subir el ángulo se pierden 0,12 m/s por grado (pendiente de esas mismas finales).
  codo y jabalina:        pendiente en los 113 lanzamientos del sub-20 (codo 0,24 % por grado; jabalina al bloquear, 0,6 %); se usa entre la mitad y el total,
                          porque la técnica va unida a otras cosas.
  línea:                  metros sin usar hasta la línea, dejando 1,8 m para frenar.
Son relaciones entre lanzadores, no una promesa: por eso se da un intervalo. Los ajustes NO se suman, porque unos dependen de otros.
"""
import json, os, sys
import numpy as np
from referencias import base_minima
G = 9.81

def alcance(v, g, h):
    t = np.radians(g); return v*np.cos(t)/G*(v*np.sin(t) + np.sqrt((v*np.sin(t))**2 + 2*G*h))

def calcular(M, T, linea=None):
    H, p, b, s = M['sexo'] == 'H', M['posiciones'], M['base'], M['salida']; dud = set(M['eventos']['dudosos']) if M['eventos']['dudoso'] else set()
    fiable = bool(s and M['toma']['lateral'] and not s['avisos']); g = lambda k, c: (p.get(k) or {}).get(c); h = s['altura'] if fiable else 1.08*M['altura']; ang = s['angulo'] if fiable else 35.
    D = M['marca_real'] or (round(float(alcance(s['v'], ang, h)), 1) if fiable else None); origen = 'marca real' if M['marca_real'] else 'velocidad de salida (aproximada)' if D else None
    L = []; n = lambda x, d=0: f'{x:.{d}f}'.replace('.', ',')
    def mete(ajuste, ahora, objetivo, lo, hi, base, confianza):
        if hi < 1: return                                # menos de un 1 %: no merece la pena
        L.append(dict(ajuste=ajuste, ahora=ahora, objetivo=objetivo, porcentaje=[round(lo, 1), round(hi, 1)], metros=None if D is None else [round(D*lo/100, 1), round(D*hi/100, 1)], base=base, confianza=confianza))
    k = g('suelta', 'rodilla_izq')
    if k is not None and k < 160:
        o = min(165, k + 25); mete('Bloquear con la pierna izquierda más firme al soltar', n(k) + '°', n(o) + '°', .10*(o - k), .25*(o - k), 'finales de 2017 (r = 0,56 y 0,64) y Europeo sub-20 (r = 0,45 en 113 lanzamientos)', 'media')
    x = b.get('base_rel')
    if M['modo'] == 'carrera' and x is not None and x < base_minima(M) and not {'ron', 'lon'} & dud:
        m = min(base_minima(M) + .08 - x, .15)*M['altura']; mete('Alargar la base entre el último derecho y el bloqueo', n(b['base_m'], 2) + ' m', n(b['base_m'] + m, 2) + ' m', (6 if H else 0)*m, (13 if H else 10)*m, 'final masculina de 2017 (r = 0,69)' if H else 'final femenina de 2017, donde la relación fue débil (r = 0,27)', 'media' if H else 'baja')
    c = g('lon', 'codo_der')
    if c is not None and c < 135 and T['brazo']['valor'] != 'codo' and 'lon' not in dud:
        o = min(140, c + 20); mete('Llegar al bloqueo con el brazo más largo', n(c) + '°', n(o) + '°', .12*(o - c), .24*(o - c), 'Europeo sub-20 (r = 0,40 en 113 lanzamientos)', 'media' if H else 'baja')
    j = g('lon', 'jabalina')
    if j is not None and j > 46 and 'lon' not in dud: o = max(39, j - 10); mete('Llegar al bloqueo con la jabalina menos empinada', n(j) + '°', n(o) + '°', .3*(j - o), .6*(j - o), 'Europeo sub-20 (r = −0,45 con la velocidad de salida)', 'media' if H else 'baja')
    if fiable or D:
        v = s['v'] if fiable else next((v for v in np.arange(8, 34, .1) if alcance(v, ang, h) >= D), None)
        if v: mete('Cada 1 m/s más de velocidad de salida', n(v, 1) + ' m/s' + ('' if fiable else ' (deducida de la marca)'), n(v + 1, 1) + ' m/s', 2.6 if not H else 5.9, 100*(alcance(v + 1, ang, h)/alcance(v, ang, h) - 1), 'de la pendiente de las finales de 2017 a la física del alcance', 'alta')
    if fiable:
        q = np.arange(ang - 6, ang + 6.1, .5); q = q[(q >= 28) & (q <= 38)]
        if len(q):
            r = [alcance(s['v'] - .12*(a_ - ang), a_, h) for a_ in q]; a_ = float(q[int(np.argmax(r))]); gan = 100*(max(r)/alcance(s['v'], ang, h) - 1)
            if abs(a_ - ang) >= 3: mete('Salir con más ángulo' if a_ > ang else 'Salir con menos ángulo', n(ang) + '°', n(a_) + '°', .5*gan, gan, 'física del alcance, descontando la velocidad que se pierde al subir el ángulo', 'media')
        at = s.get('ataque')
        if at is not None and at > 8: mete('Alinear la punta con la trayectoria (menos ángulo de ataque)', n(at) + '°', '5°', (0 if H else .17)*(at - 5), (.32 if H else .47)*(at - 5), 'final femenina de 2017 (r = −0,55); en la masculina no hubo relación', 'baja' if H else 'media')
    L.sort(key=lambda r: -sum(r['porcentaje']))
    if linea is not None and linea > 2.1:                # son metros seguros: no dependen de mejorar nada
        m = linea - 1.8; r = dict(ajuste='Bloquear más cerca de la línea', ahora=n(linea, 1) + ' m', objetivo='1,8 m', porcentaje=None, metros=[round(m - .3, 1), round(m, 1)], base='distancia sin usar, dejando 1,8 m para frenar', confianza='alta'); L.insert(0, r)
    return dict(partiendo_de_m=D, origen=origen, ajustes=L, aviso='No sumes los ajustes: se solapan. Son estimaciones a partir de lanzadores de élite y juniors internacionales' + ('; sin marca real solo hay porcentajes.' if D is None else '.'))

def imprimir(R):
    if R['partiendo_de_m']: print(f"Metros que ganarías (partiendo de {R['partiendo_de_m']} m, {R['origen']}):")
    for r in R['ajustes']:
        m, q = r['metros'], r['porcentaje']; print(f"  {'+%.1f a +%.1f m' % tuple(m) if m else '+%.1f a +%.1f %%' % tuple(q):18} {r['ajuste']}: {r['ahora']} -> {r['objetivo']}  [confianza {r['confianza']}; {r['base']}]")
    print(' ', R['aviso'])

if __name__ == '__main__':
    q = lambda x: json.load(open(os.path.join(sys.argv[1], x), encoding='utf8')); imprimir(q('mejoras.json') if os.path.exists(os.path.join(sys.argv[1], 'mejoras.json')) else calcular(q('medidas.json'), q('tipo.json')))
