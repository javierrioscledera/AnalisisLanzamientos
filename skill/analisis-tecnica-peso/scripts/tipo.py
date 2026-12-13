#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tipo de lanzador de peso a partir de medidas.json y eventos.json (idea tomada de la skill de disco).

Uso suelto: python3 tipo.py DIR   (carpeta de analizar.py)

Ejes:
  Cuerpo:   compacto (< 1,86 m), medio o alto (>= 1,90 m); con el peso, IMC.
  Final:    al soltar, ¿siguen los dos pies en el suelo (pies fijos) o ya ha empezado el cambio de pies (salto)?
  Empuje:   L-on → salida. Élite 0,10–0,12 s (Čoh et al. 2008). <= 0,14 s rápido; >= 0,20 s largo.
  Dirección: ángulo de salida < 34° horizontal, 34–39° equilibrada, > 39° vertical (solo con toma lateral).
Los puntos de corte de empuje y dirección son operativos de esta skill, no de un estudio.
"""
import json, os, sys
import numpy as np, pandas as pd

def clasificar(d):
    M = json.load(open(os.path.join(d, 'medidas.json'))); ev = json.load(open(os.path.join(d, 'eventos.json')))
    S = pd.read_csv(os.path.join(d, 'series.csv')); notas = []
    pf = M.get('perfil') or {}
    H = pf.get('altura'); cuerpo = 'compacto' if H and H < 1.86 else ('alto' if H and H >= 1.90 else 'medio')
    # final
    final, cf = 'indeterminado', 'nula'
    if 'apoyo_der' in S and 'apoyo_izq' in S and ev.get('suelta'):
        i = int(np.argmin(np.abs(S.frame - ev['suelta'])))
        sl = S.iloc[max(0, i-1):i+2]
        dos = bool(sl.apoyo_der.all() and sl.apoyo_izq.all())
        final = 'pies fijos al soltar' if dos else 'cambio de pies al soltar'
        cf = 'baja'      # el apoyo sale del punto más bajo del pie y de su velocidad: confírmalo mirando
        notas.append('Confirma el final mirando los pies en la fila "Salida" de hoja_eventos.jpg.')
    # empuje
    t = (M.get('fases') or {}).get('t_Lon_salida')
    if t is None or ev.get('dudoso'): empuje, ce = 'indeterminado', 'nula'
    else:
        empuje = 'rápido' if t <= .14 else ('largo' if t >= .20 else 'intermedio')
        err = 1.2/M['info']['fps_real']; ce = 'baja' if min(abs(t - .14), abs(t - .20)) < err else 'media'
    # dirección
    s = M.get('salida') or {}
    if s.get('puntos_usados') and not s.get('avisos') and ev.get('avance_izq_m', 0) >= 1.1:
        g = s['angulo']; direccion = 'horizontal' if g < 34 else ('vertical' if g > 39 else 'equilibrada')
        cd = 'media' if min(abs(g - 34), abs(g - 39)) > 1.5 else 'baja'
    else: direccion, cd = 'indeterminada', 'nula'; notas.append('Dirección sin valorar: hace falta toma lateral y el peso visible.')
    return dict(cuerpo=dict(valor=cuerpo, altura=H, imc=pf.get('imc'), envergadura=pf.get('envergadura')),
                final=dict(valor=final, confianza=cf), empuje=dict(valor=empuje, confianza=ce, t_Lon_salida=t),
                direccion=dict(valor=direccion, confianza=cd, angulo=s.get('angulo')), notas=notas)

if __name__ == '__main__':
    r = clasificar(sys.argv[1]); json.dump(r, open(os.path.join(sys.argv[1], 'tipo.json'), 'w'), ensure_ascii=False, indent=1)
    print(json.dumps(r, ensure_ascii=False, indent=1))
