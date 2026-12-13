# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Encuentra el disco en vuelo por movimiento cuando YOLO no lo ve (disco pequeño, borroso o con poca luz).

1. En cada fotograma, ya sin movimiento de cámara, busca manchas pequeñas que se mueven fuera del atleta.
2. Entre todas, elige las que siguen una parábola con la gravedad y que sale de la mano en la salida.
"""
import cv2, numpy as np
G = 9.81


def candidatos(imgs, T, ref, cajas, sc):
    """imgs: {fotograma: imagen}. Devuelve [(fotograma, X, Y)] en coordenadas del fotograma ref."""
    fs, res = sorted(imgs), []
    for n, f in enumerate(fs):
        im = cv2.GaussianBlur(imgs[f], (3, 3), 0).astype(np.int16)
        H, W = im.shape[:2]; difs = []
        for m in (n - 2, n + 2):                    # compara con antes y después: solo queda lo que está ahí ahora
            if not 0 <= m < len(fs): continue
            M = T[f] @ np.linalg.inv(T[fs[m]])
            o = cv2.warpAffine(cv2.GaussianBlur(imgs[fs[m]], (3, 3), 0), M[:2], (W, H), borderMode=cv2.BORDER_REPLICATE)
            difs.append(np.abs(im - o.astype(np.int16)).max(2))
        d = cv2.blur(np.min(difs, 0).astype(np.float32), (3, 3)); b = 6
        d[:b] = d[-b:] = 0; d[:, :b] = d[:, -b:] = 0
        if f in cajas:
            x0, y0, x1, y1 = (int(v) for v in cajas[f]); d[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = 0
        k, _, st, ce = cv2.connectedComponentsWithStats((d > max(9, np.percentile(d, 97))).astype(np.uint8))
        amax = (1.2*sc)*(0.3*sc)
        ok = [j for j in range(1, k) if 8 <= st[j, 4] <= amax and max(st[j, 2], st[j, 3]) < 1.3*sc]
        ok.sort(key=lambda j: -st[j, 4])
        for j in ok[:40]:
            v = T[ref] @ np.linalg.inv(T[f]) @ np.array([ce[j][0], ce[j][1], 1.0]); res.append((f, v[0], v[1]))
    return res


def vuelo_yolo(cand, munecas, rel, sc, fps, sentido=0.):
    """Une las detecciones de YOLO que siguen una parábola con g real saliendo de la mano.

    Con la cámara en vertical el disco sale del encuadre en 3-5 fotogramas a 30 fps: bastan 3 si son de confianza.
    cand: [(fotograma, X, Y, confianza)]. munecas: {fotograma: (x, y)}. Devuelve [(fotograma, X, Y)] o None.
    """
    if len(cand) < 3 or not munecas: return None
    c = np.array(cand, float); t = (c[:, 0] - rel)/fps; X, Y = c[:, 1]/sc, -c[:, 2]/sc; mejor = None
    tm = np.array([(f - rel)/fps for f in munecas]); M = np.array([(x/sc, -y/sc) for x, y in munecas.values()])
    for a in range(len(c)):
        for b in range(len(c)):
            dt = t[b] - t[a]
            if not 1.5/fps <= dt <= .6: continue
            vx = (X[b] - X[a])/dt; vy = (Y[b] - Y[a] + .5*G*(t[b]**2 - t[a]**2))/dt
            if not 10 < np.hypot(vx, vy) < 30 or vy < 1 or (sentido and (vx*sentido < 7)): continue
            x0 = X[a] - vx*t[a]; y0 = Y[a] - vy*t[a] + .5*G*t[a]**2
            if np.nanmin(np.hypot(x0 + vx*tm - M[:, 0], y0 + vy*tm - .5*G*tm**2 - M[:, 1])) > .6: continue
            e = np.hypot(X - x0 - vx*t, Y - y0 - vy*t + .5*G*t**2); sel = []
            for f in np.unique(c[:, 0]):
                i = min(np.where(c[:, 0] == f)[0], key=lambda q: e[q])
                if e[i] < .15: sel.append(i)
            if len(sel) < 3: continue
            p = c[sel, 3].sum() - e[sel].mean()/.15
            if np.mean(c[sel, 3]) >= .25 and (mejor is None or p > mejor[0]): mejor = (p, sel)
    return None if mejor is None else [(int(c[i, 0]), c[i, 1], c[i, 2]) for i in mejor[1]]


def parabola(cand, mano, rel, sc, fps, sentido=0.):
    """Mejor parábola que pasa cerca de la mano en la salida. Devuelve [(fotograma, X, Y)] o None."""
    if len(cand) < 5: return None
    c = np.array(cand, float); t = (c[:, 0] - rel)/fps; X = (c[:, 1] - mano[0])/sc; Y = (mano[1] - c[:, 2])/sc
    fr = c[:, 0].astype(int); sen = t > 0; mejor = None
    idx = np.where(sen)[0]
    for k in (0.7, 0.85, 1.0, 1.2):                  # la escala cambia algo si la toma no es del todo lateral
        g = G*k
        for a in idx:
            b = idx[(fr[idx] - fr[a] >= max(2, fps/15))]
            if not len(b): continue
            dt = t[b] - t[a]
            vx = (X[b] - X[a])/dt; vy0 = (Y[b] - Y[a] + .5*g*(t[b]**2 - t[a]**2))/dt
            x0 = X[a] - vx*t[a]; y0 = Y[a] - vy0*t[a] + .5*g*t[a]**2
            v = np.hypot(vx, vy0)
            bien = (v > 10) & (v < 30) & (np.abs(vx) > 7) & (vy0 > 1) & (np.hypot(x0, y0) < .8)
            if sentido: bien &= vx*sentido > 7
            for p, q, r, s in zip(x0[bien], vx[bien], y0[bien], vy0[bien]):
                e = np.hypot(X - p - q*t, Y - r - s*t + .5*g*t**2); e[~sen] = 9
                din = e < .15
                if din.sum() < 4: continue
                nf = len(set(fr[din])); pt = nf - 3*float(e[din].mean())/.15
                if mejor is None or pt > mejor[0]: mejor = (pt, nf, e)
    if mejor is None: return None
    _, nf, e = mejor; sel = []
    for f in sorted(set(fr[e < .15])):
        i = min(np.where(fr == f)[0], key=lambda j: e[j]); sel.append(i)
    lapso = (fr[sel[-1]] - fr[sel[0]])/fps
    disp = len({f for f in fr if fr[sel[0]] <= f <= fr[sel[-1]]})
    if nf < 5 or lapso < .12 or nf < .6*disp: return None
    return [(int(c[i, 0]), c[i, 1], c[i, 2]) for i in sel]
