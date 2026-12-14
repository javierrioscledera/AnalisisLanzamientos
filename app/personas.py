# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Quién lanza: perfiles de personas y reconocimiento de cada una en los vídeos nuevos. Todo se calcula y se guarda en este PC.

  python personas.py CARPETA      # crea CARPETA/firma.json con el aspecto general del lanzador en ese vídeo

No usa la cara ni guarda datos biométricos de ella (las tomas son lejanas): compara la ropa, la silueta y las proporciones del cuerpo con los vídeos que el
usuario ya ha dicho de quién son. Por eso acierta más cuantos más días y ropas distintas ha visto, y si no está claro pregunta.
"""
import csv, glob, json, os, sys
import numpy as np

VERSION = 1
MINIMO = 3                      # vídeos confirmados de una persona antes de reconocerla sola
PESOS = dict(red=1., color=.8, cuerpo=.35)


def firmar(d):
    import cv2
    from ultralytics import YOLO
    with open(os.path.join(d, 'kp.csv'), encoding='utf8') as f:
        L = list(csv.DictReader(f))
    with open(os.path.join(d, 'eventos.json'), encoding='utf8') as f:
        ev = json.load(f)
    xy = lambda x, n: np.array([float(x.get(n + '_x') or 'nan'), float(x.get(n + '_y') or 'nan')])
    hay = {int(os.path.basename(p)[2:-4]) for p in glob.glob(os.path.join(d, 'esqueleto', 'f_*.jpg'))}
    L = [x for x in L if int(float(x['frame'])) in hay]
    antes = [x for x in L if int(float(x['frame'])) <= ev['suelta']] or L
    if len(antes) < 4:
        return None
    med = lambda a, b: np.linalg.norm(xy(x, a) - xy(x, b))
    lon = {k: [] for k in ('tronco', 'muslo', 'pierna', 'brazo', 'ante', 'hombros', 'cadera')}
    for x in L:
        lon['tronco'].append(np.linalg.norm((xy(x, 'lsh') + xy(x, 'rsh') - xy(x, 'lhip') - xy(x, 'rhip')) / 2))
        for k, a, b in (('muslo', 'hip', 'kn'), ('pierna', 'kn', 'ank'), ('brazo', 'sh', 'el'), ('ante', 'el', 'wr')):
            lon[k].append(np.nanmax([med('l' + a, 'l' + b), med('r' + a, 'r' + b), 0]))
        lon['hombros'].append(med('lsh', 'rsh'))
        lon['cadera'].append(med('lhip', 'rhip'))
    q = {k: float(np.nanpercentile(v, 85)) for k, v in lon.items()}
    total = q['tronco'] + q['muslo'] + q['pierna']
    cuerpo = [round(q[k] / total, 4) for k in lon]
    eleg = [antes[i] for i in np.unique(np.linspace(0, len(antes) - 1, 14).astype(int))]
    recortes, colores = [], []
    espejo = bool(ev.get('zurdo')) and 'limp' not in ev      # en disco las imágenes limpias se guardan sin girar; en jabalina, ya en espejo
    for x in eleg:
        im = cv2.imdecode(np.fromfile(os.path.join(d, 'esqueleto', f'f_{int(float(x["frame"])):04d}.jpg'), np.uint8), cv2.IMREAD_COLOR)
        if espejo:
            im = cv2.flip(im, 1)
        P = np.array([xy(x, n) for n in ('lsh', 'rsh', 'lel', 'rel', 'lhip', 'rhip', 'lkn', 'rkn', 'lank', 'rank')])
        if not np.isfinite(P).any():
            continue
        a, b = np.nanmin(P, 0), np.nanmax(P, 0)
        m = .22 * (b[1] - a[1])
        x0, y0, x1, y1 = [int(v) for v in (max(0, a[0] - m), max(0, a[1] - m), min(im.shape[1], b[0] + m), min(im.shape[0], b[1] + m / 2))]
        if x1 - x0 < 12 or y1 - y0 < 24:
            continue
        recortes.append(cv2.resize(im[y0:y1, x0:x1], (192, 320)))
        hsv, c = cv2.cvtColor(im, cv2.COLOR_BGR2HSV), []
        for zona in (('lsh', 'rsh', 'rhip', 'lhip'), ('lhip', 'lkn'), ('rhip', 'rkn'), ('lkn', 'lank'), ('rkn', 'rank')):
            Z = np.array([xy(x, n) for n in zona])
            mk = np.zeros(im.shape[:2], np.uint8)
            if np.isfinite(Z).all():
                if len(Z) == 4:
                    cv2.fillConvexPoly(mk, cv2.convexHull(Z.astype(np.int32)), 255)
                else:
                    cv2.line(mk, *[tuple(int(v) for v in p) for p in Z], 255, max(2, int(.16 * q['tronco'])))
            h = cv2.calcHist([hsv], [0, 1, 2], mk, [8, 3, 4], [0, 180, 0, 256, 0, 256]).ravel()
            c.append(h / h.sum() if h.sum() else np.full(96, np.nan))
        colores.append([c[0], np.nanmean(c[1:3], 0), np.nanmean(c[3:], 0)])
    if not recortes:
        return None
    red = YOLO(os.path.join(os.path.expanduser('~'), '.cache', 'peso_modelos', 'yolo26m.pt'))
    e = np.stack([v.cpu().numpy().ravel() for v in red.embed(recortes, imgsz=320, verbose=False)])
    e = (e / np.linalg.norm(e, axis=1, keepdims=True)).mean(0)
    col = np.sqrt(np.nan_to_num(np.nanmean(np.array(colores), 0))).ravel()
    return dict(v=VERSION, red=[round(float(v), 5) for v in e / np.linalg.norm(e)], color=[round(float(v), 4) for v in col / (np.linalg.norm(col) + 1e-9)], cuerpo=cuerpo)


def distancia(a, b):
    c = lambda k: 1 - float(np.dot(a[k], b[k]))
    x = np.linalg.norm(np.subtract(a['cuerpo'], b['cuerpo'])) / .06
    return PESOS['red'] * c('red') / .12 + PESOS['color'] * c('color') / .35 + PESOS['cuerpo'] * min(x, 3)


def _notas(f, vistos):
    """Cuánto se parece a cada persona: media de las distancias a sus dos vídeos más parecidos."""
    r = {}
    for p in {p for p, _ in vistos}:
        ds = sorted(distancia(f, g) for q, g in vistos if q == p)
        r[p] = float(np.mean(ds[:2]))
    return r


def limite(vistos):
    """Hasta qué distancia se considera que es la misma persona. Sale de lo que se parecen entre sí los vídeos ya confirmados."""
    mias, otras = [], []
    for i, (p, f) in enumerate(vistos):
        for q, d in _notas(f, vistos[:i] + vistos[i + 1:]).items():
            (mias if q == p else otras).append(d)
    if len(mias) < MINIMO:
        return None
    lim = float(np.percentile(mias, 80)) * 1.1
    if otras:                   # nunca tan lejos como los que se sabe que son otra persona
        lim = min(lim, float(np.percentile(otras, 5)) * .95)
    return lim


def reconocer(f, vistos):
    """vistos: [(persona, firma)] confirmados. Devuelve (persona, seguro, notas). seguro: se puede asignar sin preguntar."""
    vistos = [x for x in vistos if x[1] and x[1].get('v') == VERSION]
    if not f or f.get('v') != VERSION or not vistos:
        return None, False, {}
    r = _notas(f, vistos)
    orden = sorted(r, key=r.get)
    p, lim = orden[0], limite(vistos)
    solo = sum(q == p for q, _ in vistos) >= MINIMO
    claro = len(orden) == 1 or r[orden[1]] > 1.25 * r[p]
    return p, bool(solo and claro and lim is not None and r[p] <= lim), {k: round(v, 3) for k, v in r.items()}


def acierto(vistos):
    """Prueba justa: cada vídeo confirmado se reconoce usando solo los demás. Devuelve (asignados solos, de ellos bien, total)."""
    solos = bien = 0
    for i, (p, f) in enumerate(vistos):
        q, seguro, _ = reconocer(f, vistos[:i] + vistos[i + 1:])
        solos += seguro
        bien += seguro and q == p
    return solos, bien, len(vistos)


if __name__ == '__main__':
    d = sys.argv[1]
    with open(os.path.join(d, 'firma.json'), 'w', encoding='utf8') as h:
        json.dump(firmar(d), h)
