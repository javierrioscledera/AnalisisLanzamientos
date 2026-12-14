# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lo que la app aprende de los lanzamientos: ajuste de la distancia, ángulo óptimo propio y fallos en los apoyos.

Usa los mecanismos que ya trae la skill (pares estimada:real y optimo_individual.py); no cambia sus modelos ni sus cálculos.
"""
import statistics as st

import numpy as np


def ajuste(pares):
    """Error de la distancia sin ajustar y ajustada. Cada lanzamiento se comprueba con el ajuste que dan los demás."""
    ks = [p['real'] / p['estimada'] for p in pares]
    for i, p in enumerate(pares):
        otros = ks[:i] + ks[i + 1:]
        p['ajustada'] = round(p['estimada'] * st.median(otros), 2) if len(otros) >= 2 else None
    con = [p for p in pares if p['ajustada']]
    media = lambda k: round(st.mean(abs(p[k] - p['real']) for p in con), 2) if con else None
    return dict(pares=pares, factor=round(st.median(ks), 3) if len(ks) >= 2 else None,
                error_sin=media('estimada'), error_con=media('ajustada'))


def apoyos(casos, nombres):
    """Fallos del detector en los vídeos cuyos apoyos ha comprobado el usuario. casos: (auto, bueno, fps)."""
    r = []
    for k in nombres:
        d = [((b[k] - a[k]), fps) for a, b, fps in casos if a.get(k) and b.get(k) and fps]
        if d:
            r.append(dict(evento=k, n=len(d), bien=sum(abs(x) <= 1 for x, _ in d),
                          desvio_ms=round(1000 * st.median(x / f for x, f in d))))
    return r


def correccion(casos, nombres):
    """Desvío que la app repite en cada apoyo, en segundos. Solo se aplica si, comprobado dejando uno fuera, acierta claramente más.

    casos: (auto, bueno, fps) de los vídeos comprobados por el usuario."""
    r = {}
    for k in nombres:
        d = np.array([(b[k] - a[k]) / f for a, b, f in casos if a.get(k) and b.get(k) and f and not a.get('dudoso')])
        un = st.median(1 / f for *_, f in casos) if casos else 0
        if len(d) < 4 or abs(np.median(d)) < .75 * un:
            continue
        con = [abs(x - np.median(np.delete(d, i))) for i, x in enumerate(d)]
        if np.mean(con) < .7 * np.mean(np.abs(d)):
            r[k] = round(float(np.median(d)), 4)
    return r


def umbrales(casos, nombres):
    """Confianza de cada apoyo por debajo de la cual la app se suele equivocar, aunque la skill no lo marque como dudoso."""
    r = {}
    for k in nombres:
        x = [(a['confianza'][k], abs(b[k] - a[k]) <= max(1, round(f / 30))) for a, b, f in casos
             if a.get(k) and b.get(k) and f and not a.get('dudoso') and (a.get('confianza') or {}).get(k) is not None]
        mal, bien = [c for c, ok in x if not ok], [c for c, ok in x if ok]
        if len(mal) >= 2 and len(bien) >= 3:
            u = max(mal) + .01
            if sum(c < u for c in bien) <= len(bien) / 3:
                r[k] = round(u, 2)
    return r
