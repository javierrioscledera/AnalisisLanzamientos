# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Izquierda/derecha y apoyos, resueltos mirando todo el lanzamiento a la vez y no fotograma a fotograma."""
import numpy as np

EVS = ('limp', 'loff', 'ron', 'lon')
# duración normal y margen (s). El margen es amplio a propósito: solo desempata cuando la imagen no decide.
PREVIO = {('limp', 'loff'): (.17, .06), ('loff', 'ron'): (.18, .08), ('ron', 'lon'): (.21, .07), ('lon', 'suelta'): (.135, .04)}
LIMITE = {('limp', 'loff'): (.05, .45), ('loff', 'ron'): (-.05, .45), ('ron', 'lon'): (.05, .60), ('lon', 'suelta'): (.04, .45)}

# ---------- izquierda / derecha
GRUPOS = ([(11,12),(13,14),(15,16),(17,18),(19,20)], [(5,6),(7,8),(9,10)])

def lados(K, coste=.015):
    """K (T, 21, 3). Elige en cada fotograma si se intercambian los lados para que todo el recorrido sea lo más continuo posible.

    Se compara con la posición prevista por la velocidad, así que dos piernas que se cruzan (aquí, en cada cruce) no se confunden.
    `coste` es lo que cuesta contradecir al modelo de pose: evita que un error se arrastre hasta el final.
    """
    K = K.copy(); T = len(K); n = 0
    alto = np.median(np.ptp(K[:, 5:17, 1], axis=1)) + 1e-6
    for pares in GRUPOS:
        L, R = [p[0] for p in pares], [p[1] for p in pares]
        V = np.stack([K[:, L + R], K[:, R + L]], 1)                              # (T, sin cambiar/cambiado, puntos, xyc)
        X, C = V[..., :2]/alto, np.clip(V[..., 2], .05, 1)
        def dist(t, s, prev, cp):
            return float((np.minimum(np.linalg.norm(X[t, s] - prev, axis=1), .3)*np.sqrt(C[t, s]*cp)).sum())
        D = np.full((2, 2), np.inf); atras = np.zeros((T, 2, 2), int)            # D[estado anterior, estado actual]
        for a in (0, 1):
            for b in (0, 1): D[a, b] = coste*(a + b) + dist(1, b, X[0, a], C[0, a])
        for t in range(2, T):
            N = np.full((2, 2), np.inf)
            for b in (0, 1):
                for c in (0, 1):
                    v = [D[a, b] + dist(t, c, X[t-1, b] + .6*(X[t-1, b] - X[t-2, a]), C[t-1, b]) for a in (0, 1)]
                    atras[t, b, c] = int(np.argmin(v)); N[b, c] = min(v) + coste*c
            D = N
        b, c = np.unravel_index(int(np.argmin(D)), (2, 2)); s = np.zeros(T, int); s[-1], s[-2] = c, b
        for t in range(T - 1, 1, -1): s[t-2] = atras[t, s[t-1], s[t]]
        for t in np.where(s)[0]: K[t, L + R] = K[t, R + L]
        n += int(s.sum())
    return K, n

# ---------- apoyos
def prob_apoyo(alt, vel, conf):
    """Probabilidad de que el pie esté en el suelo, con la altura (m), la velocidad de la punta (m/s) y la confianza de la pose."""
    z = np.clip((.085 - alt)/.022, -2.5, 2.5) + np.clip((2.3 - vel)/.45, -2.5, 2.5); p = 1/(1 + np.exp(-z)); k = np.clip(conf, .1, 1)
    return np.clip(.5 + (np.nan_to_num(p, nan=.5) - .5)*k, .04, .96)

def secuencia(f, pL, pR, rel, fps, fijos=None, parado=False):
    """Secuencia más creíble antes de la salida: apoya el izquierdo (limp), despega (loff), apoya el derecho (ron), apoya el izquierdo (lon).

    Cada fotograma vota con su probabilidad de apoyo y las duraciones normales desempatan. `parado`: solo busca el último apoyo izquierdo.
    Devuelve los eventos (fotogramas), la confianza de cada uno (0–1: probabilidad de estar a ±0,04 s) y el encaje medio (0–1).
    """
    f = np.asarray(f); t = f/fps; N = len(f); ir = int(np.argmin(np.abs(f - rel))); dt = float(np.median(np.diff(t))); i = np.arange(N)
    fijos = {k: int(np.argmin(np.abs(f - v))) for k, v in (fijos or {}).items() if v is not None}
    cad = ['lon'] if parado else list(EVS)
    if parado and 'lon' not in fijos and pL[(t > t[ir] - .6) & (t < t[ir])].min() > .5:      # el pie izquierdo ya estaba puesto
        return dict.fromkeys(EVS), dict.fromkeys(EVS, 0.), 1.
    peso = min(1., 30*dt); lo = lambda p: np.log(p/(1 - p))*peso                              # a muchos fps los vecinos repiten información
    cL, cR = np.r_[0, np.cumsum(lo(pL))], np.r_[0, np.cumsum(lo(pR))]
    i0 = int(np.searchsorted(t, t[ir] - (1.0 if parado else 1.7))); n0 = max(1, round(.12/dt)); ant = np.maximum(i - n0, 0)
    fin = np.minimum(ir + 1, i + 1 + np.maximum(1, ((ir - i)*.8).astype(int)))
    # en el suelo suma media razón de probabilidad y en el aire la resta; cada evento aporta su término por separado
    U = dict(limp=-cL[i] + .5*cL[ant] + .5*cR[i], loff=cL[i+1].copy(), ron=-cR[i], lon=-cL[i] + .5*cL[np.maximum(fin, i)] + .5*cR[i])
    if parado: U['lon'] = -cL[i] + .5*cL[ant] + .5*cL[np.maximum(fin, i)]
    for k in cad:
        u = U[k].astype(float); u[:i0] = -np.inf; u[ir:] = -np.inf
        if k in fijos: m = np.full(N, -np.inf); m[fijos[k]] = 0.; u = np.where(np.isfinite(m), np.where(np.isfinite(u), u, 0.), -np.inf)
        U[k] = u
    def enlace(a, b, d):
        m, s = PREVIO[a, b]; x, y = LIMITE[a, b]; z = (d - m)/s
        return np.where((d >= x - dt/2) & (d <= y + dt/2), -2*np.log1p(z*z/3), -1e4)          # fuera de lo posible: solo si lo obligan los fijados
    d = t[None, :] - t[:, None]; A = [enlace(a, b, d) for a, b in zip(cad, cad[1:])]          # d[a, b] = t_b - t_a
    V = [U[k] for k in cad]; V[-1] = V[-1] + enlace('lon', 'suelta', t[ir] - t); V = [np.where(np.isfinite(x), x, -1e9) for x in V]
    def lse(x, ax): m = x.max(ax, keepdims=True); return np.squeeze(m + np.log(np.exp(x - m).sum(ax, keepdims=True)), ax)
    M, B = [V[0]], []
    for k, a in enumerate(A): s = M[-1][:, None] + a; B.append(s.argmax(0)); M.append(s.max(0) + V[k+1])
    if M[-1].max() < -1e7: return dict.fromkeys(EVS), dict.fromkeys(EVS, 0.), 0.
    r = [int(M[-1].argmax())]
    for b in B[::-1]: r.insert(0, int(b[r[0]]))
    a = [V[0]]; b = [np.zeros(N)]                                                             # certeza de cada evento, sumando todas las secuencias
    for k, e in enumerate(A): a.append(lse(a[-1][:, None] + e, 0) + V[k+1])
    for k in range(len(A) - 1, -1, -1): b.insert(0, lse(A[k] + (V[k+1] + b[0])[None, :], 1))
    ev, conf = dict.fromkeys(EVS), dict.fromkeys(EVS, 0.)
    for k, n in enumerate(cad):
        p = a[k] + b[k]; p = np.exp(p - p.max()); p /= p.sum(); ev[n] = int(f[r[k]]); conf[n] = round(float(p[np.abs(t - t[r[k]]) <= .04 + dt/2].sum()), 2)
        if n in fijos: conf[n] = 1.
        elif r[k] <= i0: conf[n] = 0.                                                         # en el borde del tramo: el apoyo real puede ser anterior
    enc = []; tr = [(pL, r[-1], int(fin[r[-1]]), 1)]
    if not parado: li, lf, rn, ln = r; tr += [(pL, li, lf + 1, 1), (pL, lf + 1, ln, 0), (pR, li, rn, 0), (pR, rn, ln, 1)]
    for p, x, y, si in tr: enc += list(p[x:y] if si else 1 - p[x:y])
    return ev, conf, round(float(np.mean(enc)), 2) if enc else 0.
