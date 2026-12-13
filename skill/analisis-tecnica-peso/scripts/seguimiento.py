# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seguimiento del lanzador cuando hay más gente en la imagen y localización del lanzamiento.

- todas(r): todas las personas detectadas en un resultado de YOLO (caja, puntos, confianzas).
- pistas(frames, dets): une las detecciones en pistas por continuidad (IoU / distancia).
- elegir_lanzador(pistas): la pista con más "actividad de pose" (movimiento de las articulaciones
  respecto a la propia cadera, normalizado por la altura de la caja). No depende de que la cámara
  se mueva siguiendo al atleta, ni de quién sale más grande (alguien en primer plano).
- salida_aprox(pista, fps): fotograma de la salida = mano por encima de la cabeza, codo estirado y
  mano rápida, justo después de mucha actividad (el giro).
- mejor_coincidencia(dets, caja_prev): la detección que continúa al atleta (no la más grande).
"""
import numpy as np

def todas(r):
    if r.keypoints is None or len(r.boxes) == 0: return []
    B = r.boxes.xyxy.cpu().numpy(); K = r.keypoints.xy.cpu().numpy(); C = r.keypoints.conf.cpu().numpy()
    return [(B[i], K[i], C[i]) for i in range(len(B))]

def iou(a, b):
    x0, y0 = max(a[0], b[0]), max(a[1], b[1]); x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x1-x0)*max(0, y1-y0)
    ua = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - inter
    return inter/ua if ua > 0 else 0.0

def solape(a, b):
    """Fracción de la caja a tapada por la caja b."""
    x0, y0 = max(a[0], b[0]), max(a[1], b[1]); x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x1-x0)*max(0, y1-y0); return inter/max(1e-6, (a[2]-a[0])*(a[3]-a[1]))

def _coste(a, b):
    ha = a[3]-a[1]; ca = np.array([(a[0]+a[2])/2, (a[1]+a[3])/2]); cb = np.array([(b[0]+b[2])/2, (b[1]+b[3])/2])
    d = np.linalg.norm(ca-cb)/max(ha, 1); s = abs(np.log(max(b[3]-b[1], 1)/max(ha, 1)))
    return d + 0.7*s - iou(a, b)

def mejor_coincidencia(dets, prev, max_coste=0.9):
    if not dets: return None
    if prev is None: return max(dets, key=lambda d: (d[0][2]-d[0][0])*(d[0][3]-d[0][1]))
    c = [(_coste(prev, d[0]), d) for d in dets]; c.sort(key=lambda x: x[0])
    return c[0][1] if c[0][0] < max_coste else None

def pistas(frames, dets, max_hueco=6):
    """dets[i] = lista de detecciones del fotograma frames[i]. Devuelve lista de pistas {frame: det}."""
    vivas, todas_p = [], []
    for f, ds in zip(frames, dets):
        usadas = set()
        pares = []
        for pi, p in enumerate(vivas):
            lf = max(p);
            for di, d in enumerate(ds): pares.append((_coste(p[lf][0], d[0]), pi, di))
        pares.sort()
        asign = {}
        for c, pi, di in pares:
            if c > 1.2 or pi in asign or di in usadas: continue
            asign[pi] = di; usadas.add(di)
        for pi, di in asign.items(): vivas[pi][f] = ds[di]
        for di, d in enumerate(ds):
            if di not in usadas: p = {f: d}; vivas.append(p); todas_p.append(p)
        idx = {id(p) for p in vivas}
        vivas = [p for p in vivas if f - max(p) <= max_hueco]
    for p in vivas:
        if all(p is not q for q in todas_p): todas_p.append(p)
    return todas_p

def _rel(k):
    """Puntos respecto a la mitad de las caderas, normalizados por el tamaño del cuerpo."""
    hip = (k[11] + k[12])/2; sh = (k[5] + k[6])/2
    t = np.linalg.norm(sh - hip) + 1e-6
    return (k[5:17] - hip)/t

def actividad(p, fps):
    fr = sorted(p); a = np.zeros(len(fr))
    for i in range(1, len(fr)):
        k0, k1 = p[fr[i-1]][1], p[fr[i]][1]
        dt = (fr[i]-fr[i-1])/fps
        a[i] = np.nanmean(np.linalg.norm(_rel(k1) - _rel(k0), axis=1))/dt
    return np.array(fr), a

def elegir_lanzador(ps, fps, ventana_s=1.5):
    mejor, mejor_p = -1, None
    for p in ps:
        if len(p) < 5: continue
        fr, a = actividad(p, fps)
        w = max(1, int(ventana_s*fps/np.median(np.diff(fr)))) if len(fr) > 1 else 1
        s = np.convolve(a, np.ones(w), 'valid').max() if len(a) >= w else a.sum()
        if s > mejor: mejor, mejor_p = s, p
    return mejor_p

def _ang(a, b, c):
    v1, v2 = a-b, c-b
    return np.degrees(np.arccos(np.clip(v1@v2/(np.linalg.norm(v1)*np.linalg.norm(v2)+1e-9), -1, 1)))

def salida_aprox(p, fps):
    """Mano derecha por encima de la cabeza con el codo estirado, justo tras el giro."""
    fr, a = actividad(p, fps)
    if len(fr) < 5: return None
    paso = max(1, int(np.median(np.diff(fr))))
    w = max(1, int(1.2*fps/paso))
    prev = np.array([a[max(0, i-w):i+1].sum() for i in range(len(a))])
    sc = np.zeros(len(fr))
    for i, f in enumerate(fr):
        _, k, c = p[f]
        if min(c[10], c[8], c[6]) < .3: continue
        cabeza = np.nanmin([k[0,1] if c[0] > .3 else np.nan, k[5,1], k[6,1]])
        t = np.linalg.norm((k[5]+k[6])/2 - (k[11]+k[12])/2) + 1e-6
        arriba = np.clip((cabeza - k[10,1])/(0.25*t) + 0.5, 0, 1.5)       # muñeca sobre la cabeza
        codo = np.clip((_ang(k[6], k[8], k[10]) - 110)/50, 0, 1)            # brazo estirado
        sc[i] = arriba*codo
    puntos = sc*prev
    if puntos.max() <= 0: return None
    i = int(np.argmax(puntos))
    # el primer fotograma de ese "pico" (la salida es al principio de la extensión)
    while i > 0 and puntos[i-1] > 0.6*puntos[i]: i -= 1
    return int(fr[i])

def tramo_lanzamiento(p, fps, dur=1.0):
    """Segundo con más actividad de pose: el giro y la salida están dentro (comprobado en 5 vídeos)."""
    F, a = actividad(p, fps); a = np.nan_to_num(a)
    if len(F) < 3: return None
    paso = max(1, int(np.median(np.diff(F)))); w = max(1, int(round(dur*fps/paso)))
    if len(a) <= w: return int(F[0]), int(F[-1])
    s = np.convolve(a, np.ones(w), 'valid'); i = int(np.argmax(s))
    return int(F[i]), int(F[i+w-1])
