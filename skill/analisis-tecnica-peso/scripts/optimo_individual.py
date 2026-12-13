#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ángulo de salida óptimo propio del atleta (método de Linthorne, 2001).

Uso: python3 optimo_individual.py medidas1.json medidas2.json ... [--brazo 0.70]
     o bien  --datos "v:angulo:h,v:angulo:h,..."

Con 3 o más lanzamientos (mejor si los ángulos se separan 4° o más) ajusta:
  velocidad = v0 - k·(ángulo - a0)   (al lanzar más alto se pierde velocidad)
  altura    = h0 + brazo·(sen(ángulo) - sen(a0))   (el brazo sube con el ángulo)
y busca el ángulo que da más distancia. Solo usa lanzamientos laterales con trayectoria fiable.
"""
import argparse, json, numpy as np

G = 9.81
def alcance(v, th, h):
    return v*np.cos(th)/G*(v*np.sin(th) + np.sqrt((v*np.sin(th))**2 + 2*G*h))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('archivos', nargs='*'); ap.add_argument('--datos')
    ap.add_argument('--brazo', type=float, default=0.70, help='hombro → centro del peso con el brazo estirado (m)')
    a = ap.parse_args(); D = []
    for f in a.archivos:
        s = json.load(open(f))['salida']
        if s.get('puntos_usados') and not s.get('avisos'): D.append((s['v'], s['angulo'], s['altura']))
    if a.datos: D += [tuple(map(float, p.split(':'))) for p in a.datos.split(',')]
    D = np.array(D, float)
    if len(D) < 3 or np.ptp(D[:, 1]) < 4:
        print(json.dumps({'error': 'Hacen falta 3 lanzamientos fiables o más, con ángulos que se separen 4° o más.',
                          'lanzamientos': len(D)}, ensure_ascii=False)); return
    k, b = np.polyfit(D[:, 1], D[:, 0], 1)           # v = k·ángulo + b (k < 0 si pierde velocidad)
    a0 = float(np.mean(D[:, 1])); h0 = float(np.mean(D[:, 2]))
    angs = np.arange(20, 50.01, .1); R = []
    for t in angs:
        v = k*t + b; h = h0 + a.brazo*(np.sin(np.radians(t)) - np.sin(np.radians(a0)))
        R.append(alcance(v, np.radians(t), h))
    i = int(np.argmax(R)); actual = float(np.mean([alcance(*r[:1], np.radians(r[1]), r[2]) for r in D]))
    print(json.dumps({'lanzamientos': len(D), 'perdida_velocidad_por_grado': round(float(-k), 3),
                      'angulo_optimo': round(float(angs[i]), 1), 'marca_en_optimo': round(float(R[i]), 2),
                      'angulo_medio_actual': round(a0, 1), 'marca_media_actual': round(actual, 2),
                      'aviso': None if k < 0 else 'La velocidad no baja al subir el ángulo en estos datos: faltan lanzamientos.'},
                     ensure_ascii=False, indent=1))

if __name__ == '__main__':
    main()
