#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compara un análisis de disco con sus referencias, adaptadas al nivel y al tipo de lanzador (idea de la skill de jabalina).
Uso suelto: python referencias.py CARPETA

Estado: bien · revisar (claramente fuera) · limite (fuera, pero dentro del error de medida) · estilo (propio de su tipo:
no se corrige) · dudoso (depende de un apoyo sin confirmar). Cifras: references/modelo_ideal.md. Umbrales por nivel: operativos.
"""
import json, os, sys

CORTES = {'H': (35, 50, 60), 'M': (30, 45, 55)}     # marca (m) con el disco de su categoría absoluta (2 kg / 1 kg)
NIVELES = ('iniciacion', 'desarrollo', 'nacional', 'elite')

def nivel(sexo, marca, dado=None):
    if dado: return dado, 'indicado'
    if marca is None or sexo not in CORTES: return 'desarrollo', 'supuesto: falta la marca; indícalo con --nivel'
    return NIVELES[sum(marca >= x for x in CORTES[sexo])], 'por la marca'

def evaluar(M, T, sexo='H', nivel_dado=None):
    f, p, r, s, ev = M['fases'], M['posiciones'], M.get('recorrido') or {}, M.get('salida') or {}, M['eventos']
    niv, como = nivel(sexo, M.get('marca_real'), nivel_dado); i = NIVELES.index(niv); fps = M['fps_real']; tm = 1/fps + .005
    dud = set(ev.get('dudosos') or []) if ev.get('dudoso') else set(); L = []
    ritmo = (T.get('ritmo') or {}).get('valor'); final = (T.get('final') or {}).get('valor')
    g = lambda k, c: (p.get(k) or {}).get(c); n = lambda x, d: f'{x + 0:.{d}f}'.replace('.', ',')
    def mete(nombre, v, u, d, ref, lo, hi, margen, nota, depende=(), estilo=False):
        if v is None or v != v: return
        fuera = max(lo - v if lo is not None else -1, v - hi if hi is not None else -1)
        e = 'bien' if fuera <= 0 else 'dudoso' if set(depende) & dud else 'estilo' if estilo else 'limite' if fuera <= margen else 'revisar'
        L.append(dict(medida=nombre, valor=n(v, d) + u, referencia=ref, estado=e, nota=nota))
    mete('Transición (R-on → L-on)', f.get('transicion_s'), ' s', 2, '0,19 ± 0,02 s élite; 0,20 ± 0,02 nacional', None, (.32, .28, .25, .23)[i], tm,
         'La izquierda tiene que llegar rápido al frente; si tarda, el giro se para.', ('ron', 'lon'), estilo=ritmo == 'fuerza' and f.get('transicion_s', 1) <= .28)
    mete('Vuelo (L-off → R-on)', f.get('vuelo_s'), ' s', 2, '0,08 ± 0,02 s', None, .12, tm, 'Un vuelo largo suele venir de saltar hacia arriba.', ('loff', 'ron'))
    mete('Final (L-on → salida)', f.get('final_s'), ' s', 2, '0,20 s élite; 0,24 ± 0,03 nacional', None, (.34, .30, .28, .25)[i], tm,
         'Aquí se gana la mayor parte de la velocidad.', ('lon',), estilo=ritmo == 'fuerza')
    mete('Subida de cadera antes de L-on', r.get('subida_cadera_antes_de_Lon_rel'), ' de la estatura', 2, 'casi nada', None, .03, .02, 'Levantarse antes de L-on gasta la derecha en vacío.', ('lon',))
    mete('Rodilla izquierda: mínimo en el final', r.get('rodilla_izq_min_final'), '°', 0, 'que no ceda: ≥ 150°', 145 if i < 2 else 150, None, 7,
         'La izquierda bloquea también en quien luego salta.', ('lon',))
    mete('Disco en el punto alto de la transición', r.get('disco_max_transicion_rel'), ' de la estatura', 2, '~0,80 de la estatura', .70, None, .06, 'Órbita alto-bajo-alto: arriba en la transición.', ('ron', 'lon'))
    mete('Disco en el punto bajo del final', r.get('disco_min_final_rel'), ' de la estatura', 2, '~0,42 absolutos; 0,48 júnior', None, .55, .06, 'Si no baja, la órbita es plana y el recorrido, corto.', ('lon',))
    mete('Tronco en la salida (− = atrás)', g('suelta', 'tronco_incl'), '°', 0, 'hacia atrás, ~−23° en nacionales', None, -5, 6, 'Tronco que cae delante o a la izquierda baja la salida.')
    if s and ev.get('lateral') and not s.get('avisos') and s.get('valida', True):
        mete('Ángulo de salida', s['angulo'], '°', 1, '32–37° élite; 38,5 ± 3,4° nacionales', 30, 42, 2.5, 'Con viento de cara, algo más bajo.')
        mete('Altura de salida', s['altura_rel'], ' de la estatura', 2, 'cerca de los hombros (≈0,80–1,05)', .75, None, .06, 'Baja: tronco caído a la izquierda o brazo caído.')
    if final == 'con salto' and M.get('apoyo_salida', {}).get('apoyo') == 'ninguno':
        L.append(dict(medida='Final', valor='sin apoyo al soltar', referencia='con salto es estilo; el cambio de pies, después de soltar', estado='estilo',
                      nota='No lo corrijas: comprueba solo que la izquierda bloqueó antes de despegar.'))
    return dict(nivel=niv, nivel_origen=como, medidas=L)

if __name__ == '__main__':
    q = lambda x: json.load(open(os.path.join(sys.argv[1], x), encoding='utf8'))
    R = evaluar(q('medidas.json'), q('tipo.json')); print('Nivel:', R['nivel'])
    for r in R['medidas']: print(f"{r['estado']:8} {r['medida']}: {r['valor']}  (ref. {r['referencia']})")
