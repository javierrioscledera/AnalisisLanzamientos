# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Encuentra la jabalina (punta y cola) en la mano y en vuelo, por movimiento: ningún modelo de detección general conoce este objeto.

El fondo se resta con la cámara ya compensada y comparando con fotogramas separados ~0,14 s: más cerca, la jabalina se solapa consigo
misma, porque vuela a lo largo de su propio eje, y desaparecería de la diferencia.
Ángulos: + = punta hacia arriba en el sentido del lanzamiento.
"""
import cv2, numpy as np
G = 9.81
LARGO = {800: 2.65, 700: 2.40, 600: 2.25, 500: 2.05, 400: 1.83}      # longitud total, centro del margen permitido (m); --largo-jabalina la cambia
CG = .38                                                              # del total, de la punta al centro de gravedad (800, 700 y 600 g: 0,37–0,38; 500 y 400: 0,40–0,42)

class Mapas:
    """Mapa de líneas finas en movimiento de cada fotograma. Trabaja como mucho a 220 px/m para no gastar memoria con vídeo 4K.

    cuerpo: {fotograma: [(p, q, ancho en m, es del brazo que lanza), ...]}. Piernas, tronco y brazos también son líneas que se mueven: se tapan."""
    def __init__(s, imgs, T, sc, fps, cuerpo=None):              # imgs: pares (fotograma, imagen), de uno en uno
        s.cuerpo = cuerpo or {}
        s.z = min(1., 200/sc); s.sc = sc*s.z; Z = np.diag([s.z, s.z, 1.]); Zi = np.linalg.inv(Z); s.fps = fps; s.m = {}
        s.im = {f: cv2.GaussianBlur(cv2.resize(i, None, fx=s.z, fy=s.z, interpolation=cv2.INTER_AREA) if s.z < 1 else i, (3, 3), 0) for f, i in imgs}; s.fs = sorted(s.im)
        s.T = {f: Z @ T[f] @ Zi for f in s.fs}
    def __getitem__(s, f):
        if f in s.m: return None if s.m[f] is None else s.m[f].astype(np.float32)/255     # en 8 bits: con vídeo grande no cabría en memoria
        im = s.im[f].astype(np.int16); H, W = im.shape[:2]; D = []
        for lado in (-1, 1):
            o = [g for g in s.fs if .10 <= lado*(g - f)/s.fps <= .24]
            if not o: continue
            g = min(o, key=lambda g: abs(abs(g - f)/s.fps - .14)); M = s.T[f] @ np.linalg.inv(s.T[g])
            D.append(np.abs(im - cv2.warpAffine(s.im[g], M[:2], (W, H), borderMode=cv2.BORDER_REPLICATE).astype(np.int16)).max(2))
        if not D: s.m[f] = None; return None
        d = np.min(D, 0).astype(np.uint8); w = max(5, int(.07*s.sc) | 1)
        d = cv2.morphologyEx(d, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (w, w))).astype(np.float32)
        s.m[f] = np.round(np.clip(d/max(10., 1.2*float(np.percentile(d, 98))), 0, 1)*255).astype(np.uint8); return s[f]

    def lineas(s, f, sent):
        """Promedio a lo largo de cada dirección posible: el ruido se anula y queda lo que es recto durante ~0,4 m."""
        m = np.where(s.tapa(f, True) > 0, 0, s[f]).astype(np.float32); n = max(9, int(.4*s.sc) | 1); r = np.zeros_like(m)
        for a in np.arange(-35, 79, 5):
            k = np.zeros((n, n), np.uint8); c, u = n//2, np.radians(a); d = np.array([np.cos(u)*sent, -np.sin(u)])*c
            cv2.line(k, (int(round(c - d[0])), int(round(c - d[1]))), (int(round(c + d[0])), int(round(c + d[1]))), 1); r = np.maximum(r, cv2.filter2D(m, -1, k.astype(np.float32)/k.sum()))
        return r

    def tapa(s, f, con_brazo):
        """Máscara (1 = cuerpo). En la mano, el brazo que lanza no se tapa: la jabalina va pegada a él."""
        H, W = s.im[f].shape[:2]; m = np.zeros((H, W), np.uint8)
        if not s.cuerpo: return m
        for p, q, w, brazo in s.cuerpo[min(s.cuerpo, key=lambda g: abs(g - f))]:
            if np.isfinite([*p, *q]).all() and (con_brazo or not brazo): cv2.line(m, tuple(int(v*s.z) for v in p), tuple(int(v*s.z) for v in q), 1, max(2, round(w*s.sc)))
        return m

def muestra(m, P):
    """Valor del mapa en los puntos P (..., 2); fuera de la imagen, NaN."""
    x, y = P[..., 0], P[..., 1]; xi, yi = np.round(x).astype(int), np.round(y).astype(int); ok = (xi >= 0) & (yi >= 0) & (xi < m.shape[1]) & (yi < m.shape[0])
    v = np.full(x.shape, np.nan, np.float32); v[ok] = m[yi[ok], xi[ok]]; return v

def en_mano(mp, mano, L, sent):
    """Ángulo de la jabalina sujeta. mano: {fotograma: (x, y)} en píxeles del vídeo. Devuelve {fotograma: (ángulo, confianza)}."""
    fs = [f for f in sorted(mano) if f in mp.im and mp[f] is not None]
    if len(fs) < 3: return {}
    th = np.radians(np.arange(-35, 81)); u = np.stack([sent*np.cos(th), -np.sin(th)], 1); n = np.stack([-u[:, 1], u[:, 0]], 1)
    s1 = np.linspace(.22, .9*CG*L, 24)*mp.sc; s2 = -np.linspace(.22, .9*(1 - CG)*L, 36)*mp.sc; off = np.arange(-.12*mp.sc, .12*mp.sc + 1, 1.)
    E = []
    for f in fs:
        c = np.array(mano[f])*mp.z; r = []; m = mp[f].copy(); m[mp.tapa(f, False) > 0] = np.nan        # lo tapado no cuenta ni a favor ni en contra
        for s in (s1, s2):
            P = c + u[:, None, None]*s[None, None, :, None] + n[:, None, None]*off[None, :, None, None]; v = muestra(m, P)
            with np.errstate(all='ignore'): r.append(np.where(np.isfinite(v).mean(2) > .5, np.nan_to_num(v).sum(2)/np.maximum(np.isfinite(v).sum(2), 1), 0))
        E.append((.35*r[0] + .65*r[1]).max(1))                                 # la cara tapa a menudo la parte de la punta: pesa menos
    E = np.array(E); K = len(th); D = E[0].copy(); B = []; g = np.arange(K)
    for k in range(1, len(fs)):
        paso = max(2., 400*(fs[k] - fs[k-1])/mp.fps); Q = D[:, None] - .25*((g[:, None] - g[None])/paso)**2
        B.append(Q.argmax(0)); D = Q.max(0) + E[k]
    j = int(D.argmax()); J = [j]
    for b in B[::-1]: j = int(b[j]); J.append(j)
    J = J[::-1]; sal = {}
    for f, e, j in zip(fs, E, J):
        otros = np.r_[e[:max(0, j - 8)], e[j + 9:]]; sal[f] = (float(np.degrees(th[j])), round(float(np.clip((e[j] - otros.max())/.18 + .3, 0, 1)*min(1, e[j]/.25)), 2))
    return sal

def extender(m, p, q, sc):
    """Alarga el segmento p-q por los dos lados mientras siga habiendo línea (con huecos cortos) y devuelve los extremos."""
    u = (q - p)/np.linalg.norm(q - p); n = np.array([-u[1], u[0]]); L = np.linalg.norm(q - p); s = np.arange(-1.6*sc, L + 1.6*sc)
    P = p + s[:, None]*u; v = np.nanmax(np.stack([np.nan_to_num(muestra(m, P + o*n)) for o in (-1.5, 0, 1.5)]), 0)
    ok = np.convolve(v, np.ones(5)/5, 'same') > .5; c = int(np.argmin(np.abs(s - L/2))); hueco = max(3, int(.30*sc)); r = []
    for d in (-1, 1):
        k = ult = c
        while 0 <= k < len(s) and abs(k - ult) <= hueco:
            if ok[k]: ult = k
            k += d
        r.append(ult)
    return P[r[0]], P[r[1]], float(ok[r[0]:r[1] + 1].mean()) if r[1] > r[0] else 0.

def afinar(r, p, q):
    """Recorta los extremos con el mapa sin promediar: el promedio por direcciones alarga la línea por las dos puntas."""
    d = np.linalg.norm(q - p); u = (q - p)/d; n = np.array([-u[1], u[0]]); s = np.arange(0, d + 1); P = p + s[:, None]*u
    v = np.nanmax(np.stack([np.nan_to_num(muestra(r, P + o*n)) for o in (-2, -1, 0, 1, 2)]), 0); k = len(v)//4; v = np.convolve(v, np.ones(5)/5, 'same')
    ok = np.where(v > .5*np.median(v[k:-k]))[0]; return (P[ok[0]], P[ok[-1]]) if len(ok) > 5 else (p, q)

def segmentos(mp, f, L, sent):
    """Candidatos a jabalina en un fotograma: [(punta, cola, nitidez 0–1)] en píxeles del vídeo."""
    if mp[f] is None: return []
    crudo = np.where(mp.tapa(f, True) > 0, 0, mp[f]); m = mp.lineas(f, sent); Lp = L*mp.sc; b = (m > .5).astype(np.uint8)*255; H, W = m.shape
    h = cv2.HoughLinesP(b, 1, np.pi/360, max(12, int(.22*Lp)), minLineLength=.33*Lp, maxLineGap=.12*Lp); res = []
    for x0, y0, x1, y1 in ([] if h is None else np.asarray(h).reshape(-1, 4)[:250]):
        p, q = np.array([x0, y0], float), np.array([x1, y1], float)
        if (q[0] - p[0])*sent < 0: p, q = q, p                                 # p cola, q punta
        a = np.degrees(np.arctan2(p[1] - q[1], (q[0] - p[0])*sent))
        if not -35 <= a <= 78: continue
        p, q, ll = extender(m, p, q, mp.sc); l = np.linalg.norm(q - p)/Lp
        if not .62 <= l <= 1.45 or ll < .5: continue
        u = (q - p)/np.linalg.norm(q - p); n = np.array([-u[1], u[0]])*max(4., .06*mp.sc); s = p + np.linspace(0, 1, 120)[:, None]*(q - p)
        ll -= float(np.mean([np.nan_to_num(muestra(m, s + k*n)) > .5 for k in (-1, 1)]))                        # una línea fina no tiene compañía a los lados
        if ll < .35: continue
        if min(p[0], q[0]) < 3 or max(p[0], q[0]) > W - 4 or min(p[1], q[1]) < 3 or max(p[1], q[1]) > H - 4: continue    # cortada por el borde
        if any(np.linalg.norm(q/mp.z - r[0]) + np.linalg.norm(p/mp.z - r[1]) < .12*Lp/mp.z for r in res): continue
        p, q = afinar(crudo, p, q); res.append((q/mp.z, p/mp.z, ll))
    return res

def vuelo(mp, frames, T, ref, mano, rel, sc, fps, L, sent, tol=.2):
    """Cadena de jabalinas que sale de la mano con g real y gira despacio. Devuelve [(f, punta, cola)] en coordenadas de ref, o None."""
    a = lambda p, f: (T[ref] @ np.linalg.inv(T[f]) @ np.array([p[0], p[1], 1.]))[:2]; C = []
    for f in frames:
        for q, p, ll in segmentos(mp, f, L, sent): q, p = a(q, f), a(p, f); C.append((f, *q, *p, ll))
    if len(C) < 3: return None
    C = np.array(C); t = (C[:, 0] - rel)/fps; cg = C[:, 1:3] + CG*(C[:, 3:5] - C[:, 1:3]); X, Y = sent*cg[:, 0]/sc, -cg[:, 1]/sc
    an = np.degrees(np.arctan2(C[:, 4] - C[:, 2], sent*(C[:, 1] - C[:, 3]))); lar = np.hypot(C[:, 1] - C[:, 3], C[:, 2] - C[:, 4])/sc; mejor = None
    tm = np.array([(f - rel)/fps for f in mano]); M = np.array([(sent*x/sc, -y/sc) for x, y in mano.values()])
    for i in range(len(C)):
        for j in range(len(C)):
            d = t[j] - t[i]
            if not 1.5/fps <= d <= .35 or abs(an[i] - an[j]) > 12 or abs(lar[i]/lar[j] - 1) > .25: continue
            vx = (X[j] - X[i])/d; vy = (Y[j] - Y[i] + G/2*(t[j]**2 - t[i]**2))/d; v = np.hypot(vx, vy); x0 = X[i] - vx*t[i]; y0 = Y[i] - vy*t[i] + G/2*t[i]**2
            if not 8 < v < 36 or vx < 5 or abs(np.degrees(np.arctan2(vy, vx)) - an[i]) > 32: continue
            if np.nanmin(np.hypot(x0 + vx*tm - M[:, 0], y0 + vy*tm - G/2*tm**2 - M[:, 1])) > .6: continue
            e = np.hypot(X - x0 - vx*t, Y - y0 - vy*t + G/2*t**2) + .02*np.maximum(np.abs(an - an[i]) - 6, 0); sel = []
            for f in np.unique(C[:, 0]):
                k = min(np.where(C[:, 0] == f)[0], key=lambda k: e[k])
                if e[k] < tol: sel.append(k)
            if len(sel) < 3: continue
            p = (C[sel, 5]*(1 - .5*e[sel]/tol)).sum()
            if mejor is None or p > mejor[0]: mejor = (p, sel)
    if mejor is None: return None
    s = np.array(mejor[1]); s = s[np.abs(lar[s]/np.median(lar[s]) - 1) < .12]
    return None if len(s) < 3 else [(int(C[k, 0]), C[k, 1:3].tolist(), C[k, 3:5].tolist()) for k in s]
