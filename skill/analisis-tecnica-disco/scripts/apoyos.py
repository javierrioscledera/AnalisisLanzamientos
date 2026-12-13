# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Izquierda/derecha, sentido de giro y apoyos, resueltos mirando todo el lanzamiento a la vez y no fotograma a fotograma."""
import numpy as np, pandas as pd

EVS = ('roff', 'loff', 'ron', 'lon')
# duración normal de cada fase y margen (s): entrada, vuelo, transición y final (modelo_ideal.md). El margen es amplio a propósito:
# solo desempata cuando la imagen no decide, no empuja a un principiante hacia tiempos de élite.
PREVIO = dict(entrada=(.42, .16), vuelo=(.06, .07), transicion=(.21, .09), final=(.22, .08))
LIMITE = dict(entrada=(.10, 1.1), vuelo=(-.12, .35), transicion=(.03, .60), final=(.04, .60))

# ---------- izquierda / derecha
GRUPOS = ([(11,12),(13,14),(15,16),(17,18),(19,20)], [(5,6),(7,8),(9,10)])

def lados(K, coste=.015):
    """K (T, 21, 3). Elige en cada fotograma si se intercambian los lados para que todo el recorrido sea lo más continuo posible.

    Se compara con la posición prevista por la velocidad, así que dos piernas que se cruzan no se confunden. `coste` es lo que cuesta
    contradecir al modelo de pose en un fotograma: evita que un error se arrastre hasta el final, como pasaba al ir de uno en uno.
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

# ---------- diestro / zurdo
def sentido(F, K, fps, rel, con_pies=True):
    """Sigue hacia dónde mira el cuerpo en los 1,5 s antes de soltar, suponiendo que solo gira en un sentido, y prueba los dos.

    Devuelve (evidencia, grados): evidencia > 0 = antihorario visto desde arriba (diestro); cuanto mayor, más claro. Cerca de 0 no decide.
    """
    w = (F >= rel - 1.5*fps) & (F <= rel + .05*fps); F, K = F[w], K[w]; T = len(K)
    if T < 6: return 0., 0.
    nor = lambda x: np.clip(x/(np.nanpercentile(np.abs(x), 92) + 1e-6), -1, 1)
    q = max(1, T//30)*2 + 1; suave = lambda x: pd.Series(x).rolling(q, center=True, min_periods=1).median().to_numpy()
    cam = suave(nor((K[:,5,0] - K[:,6,0]) + (K[:,11,0] - K[:,12,0])))                  # + = de cara a la cámara
    lado = nor(np.where(K[:,0,2] > .3, K[:,0,0] - (K[:,3,0] + K[:,4,0])/2, 0))         # + = la cara mira a la derecha de la imagen
    if con_pies and K.shape[1] > 20:                                                   # los pies también dicen hacia dónde mira
        pie = nor((K[:,17,0] - K[:,19,0])*(K[:,17,2] > .3) + (K[:,18,0] - K[:,20,0])*(K[:,18,2] > .3)); lado = (lado + pie)/2
    lado = suave(lado); N = 48; th = np.arange(N)*2*np.pi/N
    E = (cam[:, None] - np.cos(th))**2 + (lado[:, None] - np.sin(th))**2
    dt = np.r_[1, np.diff(F)]/fps; res = {}
    for d in (1, -1):
        D, B = E[0].copy(), np.zeros((T, N), int)
        for t in range(1, T):
            kmax = max(1, int(np.ceil(1100*dt[t]/(360/N))))                            # tope de 1100 grados/s
            op = np.stack([np.roll(D, d*k) + (.02*k*k/kmax if k >= 0 else .5) for k in range(-1, kmax + 1)])
            j = op.argmin(0); B[t] = j - 1; D = op[j, np.arange(N)] + E[t]
        s = int(D.argmin()); tot = 0; res[d] = [float(D.min()), 0.]
        for t in range(T - 1, 0, -1): k = B[t, s]; tot += k; s = (s - d*k) % N
        res[d][1] = d*tot*360/N
    ev = (res[-1][0] - res[1][0])/T
    return ev, res[1 if ev >= 0 else -1][1]

def lanzador(ev_giro, grados, v_der, v_izq):
    """Une el giro y el brazo más rápido. Devuelve (zurdo, confianza, explicación)."""
    g = np.clip(ev_giro/.12, -1, 1) if abs(grados) > 120 else 0.; b = np.clip(np.log((v_der + 1e-3)/(v_izq + 1e-3))/.35, -1, 1)
    nota = 1.3*g + b; zurdo = bool(nota < 0)
    conf = 'alta' if g*b > 0 and abs(nota) > .9 else 'baja' if abs(nota) < .35 or (g*b < 0 and abs(g) > .3 and abs(b) > .3) else 'media'
    q = lambda x: 'diestro' if x > .1 else 'zurdo' if x < -.1 else 'no decide'
    return zurdo, conf, f'giro: {q(g)} ({grados:.0f} grados, evidencia {ev_giro:.2f}); brazo: {q(b)}'

# ---------- apoyos
def prob_apoyo(alt, vel, conf):
    """Probabilidad de que el pie esté en el suelo, con la altura (m), la velocidad de la punta (m/s) y la confianza de la pose."""
    # las dos pistas se suman: un pie alto pero quieto (o bajo pero rápido) es una duda, no un pie en el aire
    z = np.clip((.085 - alt)/.022, -2.5, 2.5) + np.clip((2.3 - vel)/.45, -2.5, 2.5); p = 1/(1 + np.exp(-z)); k = np.clip(conf, .1, 1)
    return np.clip(.5 + (np.nan_to_num(p, nan=.5) - .5)*k, .04, .96)

def secuencia(f, pL, pR, rel, fps, fijos=None):
    """Busca la secuencia R-off, L-off, R-on, L-on más creíble antes de la salida. Solo considera órdenes de pasos posibles.

    Cada fotograma vota con su probabilidad de apoyo y las duraciones normales desempatan. Devuelve los eventos (fotogramas),
    la confianza de cada uno (0–1: probabilidad de estar a ±0,04 s) y el encaje medio (0–1) de los pies con la secuencia.
    """
    f = np.asarray(f); t = f/fps; N = len(f); ir = int(np.argmin(np.abs(f - rel))); dt = float(np.median(np.diff(t)))
    fijos = {k: int(np.argmin(np.abs(f - v))) for k, v in (fijos or {}).items() if v is not None}
    peso = min(1., 30*dt)                                          # a muchos fps los fotogramas vecinos repiten información
    lo = lambda p: np.log(p/(1 - p))*peso
    cL, cR = np.r_[0, np.cumsum(lo(pL))], np.r_[0, np.cumsum(lo(pR))]; i = np.arange(N)
    i0 = int(np.searchsorted(t, t[ir] - 1.9))
    # apoyado suma media razón de probabilidad y en el aire la resta; con sumas acumuladas cada evento aporta su término por separado
    U = dict(roff=cR[i+1] - cR[i0], loff=cL[i+1] - cL[i0], ron=-cR[i])
    fin = np.minimum(ir + 1, i + 1 + np.maximum(1, ((ir - i)*.6).astype(int)))        # tras L-on, el izquierdo aguanta al menos parte del final
    U['lon'] = .5*cR[i] - cL[i] + .5*cL[np.maximum(fin, i)]                           # hasta L-on apoya el derecho y el izquierdo va en el aire
    for k, u in U.items():
        u[:i0] = -np.inf; u[ir:] = -np.inf
        if k in fijos: m = np.full(N, -np.inf); m[fijos[k]] = 0.; U[k] = np.where(np.isfinite(m), np.where(np.isfinite(u), u, 0.), -np.inf)
    def enlace(nom, d):
        m, s = PREVIO[nom]; a, b = LIMITE[nom]; z = (d - m)/s; q = -2*np.log1p(z*z/3)
        return np.where((d >= a - dt/2) & (d <= b + dt/2), q, -1e4)                     # fuera de lo posible: solo si lo obligan los eventos fijados a mano
    d = t[None, :] - t[:, None]                                    # d[a, b] = t_b - t_a
    A = [enlace('entrada', d), enlace('vuelo', d), enlace('transicion', d)]
    cad = [U['roff'], U['loff'], U['ron'], U['lon'] + enlace('final', t[ir] - t)]
    def lse(x, ax): m = x.max(ax, keepdims=True); return np.squeeze(m + np.log(np.exp(x - m).sum(ax, keepdims=True)), ax)
    cad = [np.where(np.isfinite(x), x, -1e9) for x in cad]
    M, B = [cad[0]], []                                            # mejor secuencia
    for k in range(3): s = M[-1][:, None] + A[k]; B.append(s.argmax(0)); M.append(s.max(0) + cad[k+1])
    r = [int(M[-1].argmax())]
    for k in (2, 1, 0): r.insert(0, int(B[k][r[0]]))
    if M[-1].max() < -1e7: return dict.fromkeys(EVS), dict.fromkeys(EVS, 0.), 0.
    a = [cad[0]]; b = [np.zeros(N)]                                # certeza de cada evento, sumando todas las secuencias
    for k in range(3): a.append(lse(a[-1][:, None] + A[k], 0) + cad[k+1])
    for k in (2, 1, 0): b.insert(0, lse(A[k] + (cad[k+1] + b[0])[None, :], 1))
    ev, conf = {}, {}
    for k, n in enumerate(EVS):
        p = a[k] + b[k]; p = np.exp(p - p.max()); p /= p.sum(); ev[n] = int(f[r[k]]); conf[n] = round(float(p[np.abs(t - t[r[k]]) <= .04 + dt/2].sum()), 2)
        if n in fijos: conf[n] = 1.
        elif r[k] <= i0: conf[n] = 0.                              # en el borde del tramo: el apoyo real puede ser anterior
    ro, lf, rn, ln = r; enc = []
    for p, tr in ((pR, [(i0, ro + 1, 1), (ro + 1, rn, 0), (rn, ln, 1)]), (pL, [(ro, lf + 1, 1), (lf + 1, ln, 0), (ln, int(fin[ln]), 1)])):
        for x, y, si in tr: enc += list(p[x:y] if si else 1 - p[x:y])
    return ev, conf, round(float(np.mean(enc)), 2)
