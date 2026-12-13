#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tipo de lanzador de disco a partir de medidas.json, en tres ejes. Uso suelto: python tipo.py medidas.json

Final:     apoyos en el instante de salida (Panoutsakopoulos y Kollias 2012: doble apoyo, apoyo simple, sin apoyo).
Ritmo:     (transición + final) / (entrada + vuelo). Final corto respecto a la entrada = velocidad; largo = fuerza.
Dirección: componentes de la velocidad de salida (Maeda 2022: dominante horizontal o vertical).
Los límites numéricos de ritmo y dirección son operativos de esta skill: los estudios no publican puntos de corte.
"""
import json, sys

NOMBRES = {('pies fijos', 'velocidad'): 'Rotador de pies fijos', ('pies fijos', 'fuerza'): 'Palanca (pies fijos y fuerza)',
           ('con salto', 'velocidad'): 'Saltador de velocidad', ('con salto', 'fuerza'): 'Saltador de fuerza'}

def clasificar(M):
    ev, f, s, p = M['eventos'], M['fases'], M['salida'], M['apoyo_salida']; notas = []
    final = dict(dos='pies fijos', uno='apoyo simple', ninguno='con salto')[p['apoyo']]
    cf = 'alta' if p['manual'] else 'baja' if p['dudoso'] else 'media'
    if not p['manual']: notas.append('Confirma el final mirando los pies en la fila "Salida" de hoja_eventos.jpg.')
    ritmo, cr, r = 'indeterminado', 'nula', None
    v = [f[k] for k in ('entrada_s', 'vuelo_s', 'transicion_s', 'final_s')]
    if all(x is not None for x in v) and not ev['dudoso']:
        ini = max(v[0] + v[1], .05); r = (v[2] + v[3])/ini; err = 1.2/M['fps_real']/ini      # ±1 fotograma, aprox.
        ritmo = 'velocidad' if r < .80 else 'fuerza' if r > .95 else 'equilibrado'
        cr = 'baja' if err > .07 or min(abs(r - .80), abs(r - .95)) < err/2 else 'media'
        if v[1] >= .09 and v[2] <= .18: notas.append('Perfil de "lanzamiento dinámico": vuelo algo largo y transición corta.')
    else: notas.append('Ritmo sin valorar: faltan apoyos o son dudosos; corrígelos con --roff/--loff/--ron/--lon.')
    dire, cd = 'indeterminada', 'nula'
    if s and ev['lateral'] and not s['avisos']:
        g = s['angulo']; dire = 'horizontal' if g < 34 else 'vertical' if g > 38 else 'equilibrada'
        cd = 'media' if s['puntos'] >= 5 and min(abs(g - 34), abs(g - 38)) > 1.5 else 'baja'
    else: notas.append('Dirección sin valorar: hace falta toma lateral y el disco visible al salir.')
    nombre = NOMBRES.get((final, ritmo)) or f'Mixto: {final}' + ('' if ritmo == 'indeterminado' else f', ritmo {ritmo}')
    return dict(tipo=nombre, final=dict(valor=final, confianza=cf),
                ritmo=dict(valor=ritmo, confianza=cr, cociente=None if r is None else round(r, 2)),
                direccion=dict(valor=dire, confianza=cd, angulo=s and s['angulo']), notas=notas)

if __name__ == '__main__':
    print(json.dumps(clasificar(json.load(open(sys.argv[1], encoding='utf8'))), ensure_ascii=False, indent=1))
