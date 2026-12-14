#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tipo de lanzador de jabalina a partir de medidas.json. Uso suelto: python tipo.py medidas.json [--alineacion lineal|envolvente|por_encima]

Brazo:       ángulo del codo en el bloqueo (Morriss et al.: 118–149° entre los finalistas de 1994; unos aceleran con el hombro y otros con el codo).
Ritmo:       duración del último apoyo derecho (Campos et al.: dos modelos en 1999, por debajo y por encima de 0,20 s).
Alineación:  lineal, envolvente o por encima (Dunkel 2019). De lado no se ve: la pone quien mira el vídeo.
Trayectoria: ángulo de salida (tensa, media o alta).
Los límites de brazo y trayectoria son operativos de esta skill: los estudios no publican puntos de corte.
"""
import argparse, json

NOMBRES = {('codo', 'corto'): 'Látigo rápido', ('codo', 'largo'): 'Látigo de apoyo largo',
           ('hombro', 'corto'): 'Palanca rápida', ('hombro', 'largo'): 'Palanca de apoyo largo'}

def clasificar(M, alineacion=None):
    ev, p, s, fps, notas = M['eventos'], M['posiciones'], M['salida'], M['fps_real'], []
    cod = lambda k: (p.get(k) or {}).get('codo_der')
    lon, ron, sal = cod('lon'), cod('ron'), cod('suelta'); brazo, cb = 'indeterminado', 'nula'
    if lon is not None:
        brazo = 'codo' if lon <= 125 else 'hombro' if lon >= 140 else 'mixto'
        cb = 'baja' if min(abs(lon - 125), abs(lon - 140)) < 6 or 'lon' in ev['dudosos'] else 'media'
        if ron is not None and sal is not None and ron < 135 and sal - lon < 15:
            brazo, cb = 'encogido', 'media'
            notas.append('El codo va doblado ya en los cruces y no se estira al lanzar: no es un látigo, es un fallo frecuente en formación.')
    t = M['fases']['entrega_s']; ritmo, cr = 'indeterminado', 'nula'
    if M['modo'] == 'parado': notas.append('Lanzamiento parado: no hay ritmo de cruces que valorar.')
    elif t is None or {'ron', 'lon'} & set(ev['dudosos']): notas.append('Ritmo sin valorar: corrige el apoyo derecho y el bloqueo con --ron y --lon.')
    else:
        ritmo = 'corto' if t < .18 else 'largo' if t > .20 else 'intermedio'
        cr = 'media' if fps >= 50 and (.18 - t >= 1/fps or t - .20 >= 1/fps) else 'baja'
        if M['modo'] == 'pasos': cr = 'baja'; notas.append('Con pocos pasos el apoyo derecho se alarga: el ritmo solo es comparable con carrera completa.')
    tray, ct = 'indeterminada', 'nula'
    if s and M['toma']['lateral'] and not s['avisos']:
        g = s['angulo']; tray = 'tensa' if g < 32 else 'alta' if g > 37 else 'media'
        ct = 'baja' if min(abs(g - 32), abs(g - 37)) < 2 or s['puntos'] < 5 else 'media'
    else: notas.append('Trayectoria sin valorar: hace falta toma lateral y la jabalina visible al salir.')
    if not alineacion: notas.append('Alineación: decídela mirando la imagen (mejor con un vídeo desde atrás) y repite con --alineacion.')
    r = (M.get('base') or {}).get('impulso_entre_base')
    base = None if r is None else 'impulso largo y base corta' if r > 1.4 else 'base larga' if r < .95 else 'equilibrada'
    if brazo == 'encogido': nombre = 'En formación: brazo encogido'
    else:
        corto = {'codo': 'Látigo', 'hombro': 'Palanca', 'mixto': 'Mixto'}.get(brazo, 'Sin definir')
        nombre = NOMBRES.get((brazo, ritmo)) or corto + ('' if ritmo == 'indeterminado' else f' de ritmo {ritmo}')
        if alineacion: nombre += {'lineal': ', lineal', 'envolvente': ', envolvente', 'por_encima': ', por encima'}[alineacion]
    return dict(tipo=nombre, brazo=dict(valor=brazo, confianza=cb, codo_en_bloqueo=lon), ritmo=dict(valor=ritmo, confianza=cr, entrega_s=t),
                alineacion=dict(valor=alineacion or 'indeterminada', confianza='manual' if alineacion else 'nula'),
                trayectoria=dict(valor=tray, confianza=ct, angulo=s and s['angulo']), zancadas=dict(valor=base, cociente=r), notas=notas)

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('medidas'); ap.add_argument('--alineacion', choices=['lineal', 'envolvente', 'por_encima']); a = ap.parse_args()
    print(json.dumps(clasificar(json.load(open(a.medidas, encoding='utf8')), a.alineacion), ensure_ascii=False, indent=1))
