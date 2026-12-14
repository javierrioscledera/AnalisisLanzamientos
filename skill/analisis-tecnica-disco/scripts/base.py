# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Piezas comunes: modelos, lectura del vídeo, pose, lados, cámara y dibujo (heredadas de la skill de peso)."""
import os, sys, time
import cv2, numpy as np, pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
ESPEJO = False        # True con lanzadores zurdos: se analiza el vídeo en espejo, como si fuera diestro
CACHE = os.path.expanduser('~/.cache/peso_modelos')
URL = 'https://github.com/ultralytics/assets/releases/download/v8.4.0/{}'
NAMES = ['nose','leye','reye','lear','rear','lsh','rsh','lel','rel','lwr','rwr',
         'lhip','rhip','lkn','rkn','lank','rank']
BONES = [(5,6),(5,7),(7,9),(6,8),(8,10),(5,11),(6,12),(11,12),(11,13),(13,15),(12,14),(14,16)]
RIGHT = {2,4,6,8,10,12,14,16}
PAIRS_LEG = [(11,12),(13,14),(15,16)]; PAIRS_ARM = [(5,6),(7,8),(9,10)]

def log(*a): print(time.strftime('%H:%M:%S'), *a, flush=True)

def prog(fase, i, n):
    """Avance para la app (variable ANALISIS_PROGRESO); en la terminal no estorba."""
    if os.environ.get('ANALISIS_PROGRESO'): print(f'@@ {fase} {min(1, i/max(1, n)):.3f}', flush=True)

def modelo(n):
    os.makedirs(CACHE, exist_ok=True); p = os.path.join(CACHE, n)
    if not os.path.exists(p) or os.path.getsize(p) < 1_000_000:
        log('Descargando el modelo', n)
        import urllib.request
        urllib.request.urlretrieve(URL.format(n), p + '.parte'); os.replace(p + '.parte', p)
    from ultralytics import YOLO
    return YOLO(p)

from collections import OrderedDict
_MEM = OrderedDict(); _MEM_VID = [None, 0, None]; _MEM_MAX = 2.5e9   # vídeo, bytes, gamma de luz del vídeo
_DEC = {}; _LUT = {}

def luz(f, decidir=False):
    """Poca o mucha luz: gamma + contraste local (CLAHE). Se decide una vez por vídeo (con su primer fotograma
    leído) para que el brillo no cambie de un fotograma a otro, que falsearía lo que se busca por movimiento."""
    if decidir:
        m = float(cv2.cvtColor(f, cv2.COLOR_BGR2HSV)[..., 2].mean())
        _MEM_VID[2] = 0 if 75 <= m <= 185 else round(float(np.clip(np.log(125/255)/np.log(max(m, 1)/255), .35, 2.5)), 2)
        if _MEM_VID[2]: log(f'Luz {"escasa" if m < 75 else "excesiva"} (brillo medio {m:.0f}): se corrige con gamma {_MEM_VID[2]} y contraste local')
    g = _MEM_VID[2]
    if not g: return f
    if g not in _LUT: _LUT[g] = np.array([((i/255.0)**g)*255 for i in range(256)], np.uint8)
    hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV); hsv[..., 2] = cv2.createCLAHE(2.0, (8, 8)).apply(cv2.LUT(hsv[..., 2], _LUT[g]))
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

def leer(video, idxs):
    """Va dando (numero, imagen) de los fotogramas pedidos, en orden. Cada fotograma se decodifica una sola vez por
    análisis (el HEVC del iPhone cuesta ~0,1 s por imagen) y queda en memoria (hasta ~2,5 GB), con la luz corregida."""
    if _MEM_VID[0] != video:
        _MEM.clear(); _MEM_VID[:] = [video, 0, None]
        for c in _DEC.values(): c[0].release()
        _DEC.clear()
    for i in sorted(set(int(j) for j in idxs)):
        if i not in _MEM:
            cap, pos = _DEC.get(video, (None, 0))
            if cap is None or pos > i:
                if cap is not None: cap.release()
                cap, pos = cv2.VideoCapture(video), 0
            if i - pos > 30: cap.set(cv2.CAP_PROP_POS_FRAMES, i); pos = i
            ok = True; fallos = 0
            while pos < i:
                if not cap.grab():
                    fallos += 1
                    if fallos > 300: ok = False; break
                pos += 1
            ok, f = cap.read() if ok else (False, None)
            if not ok: _DEC[video] = (cap, 10**9); break
            _DEC[video] = (cap, i + 1)
            f = luz(f, decidir=_MEM_VID[2] is None); _MEM[i] = f; _MEM_VID[1] += f.nbytes
            while _MEM_VID[1] > _MEM_MAX and len(_MEM) > 1:
                _, v = _MEM.popitem(last=False); _MEM_VID[1] -= v.nbytes
        _MEM.move_to_end(i); f = _MEM[i]
        yield i, (cv2.flip(f, 1) if ESPEJO else f.copy())

def mayor(r, cerca=None):
    if r.keypoints is None or len(r.boxes) == 0: return None
    b = r.boxes.xyxy.cpu().numpy(); a = (b[:,2]-b[:,0])*(b[:,3]-b[:,1])
    if cerca is not None:         # la persona que mas se solapa con la caja anterior
        iw = np.minimum(b[:,2], cerca[2]) - np.maximum(b[:,0], cerca[0]); ih = np.minimum(b[:,3], cerca[3]) - np.maximum(b[:,1], cerca[1])
        a = np.clip(iw, 0, None)*np.clip(ih, 0, None)/(a + (cerca[2]-cerca[0])*(cerca[3]-cerca[1]))
    k = int(a.argmax())
    return b[k], r.keypoints.xy[k].cpu().numpy(), r.keypoints.conf[k].cpu().numpy()
# ---------- 2. pasada fina (recorte que sigue al atleta)
def pasada_fina(video, a, b, out, rapido, paso=1, caja0=None):
    p = os.path.join(out, 'kp_raw.csv')
    if os.path.exists(p): return pd.read_csv(p)
    m = modelo('yolo26m-pose.pt' if rapido else 'yolo26l-pose.pt')
    os.makedirs(os.path.join(out, 'esqueleto'), exist_ok=True)
    rows, box = [], caja0
    for i, f in leer(video, range(a, b+1, paso)):
        H, W = f.shape[:2]; res = None
        if box is not None:
            x0, y0, x1, y1 = box; w, h = x1-x0, y1-y0
            X0, X1 = int(max(0, x0-.45*w)), int(min(W, x1+.45*w)); Y0, Y1 = int(max(0, y0-.3*h)), int(min(H, y1+.2*h))
            res = mayor(m(f[Y0:Y1, X0:X1], imgsz=416, verbose=False, conf=0.25)[0], np.array(box) - [X0, Y0, X0, Y0])
            if res is not None: res = (res[0] + [X0, Y0, X0, Y0], res[1] + [X0, Y0], res[2])
        if res is None:
            res = mayor(m(f, imgsz=960, verbose=False, conf=0.25)[0], box)
        if res is None: continue
        box, xy, cf = res
        rows.append([i] + [float(v) for j in range(17) for v in (xy[j,0], xy[j,1], cf[j])])
        cv2.imwrite(os.path.join(out, 'esqueleto', f'f_{i:04d}.jpg'), f, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if len(rows) < 10: sys.exit('No se ha podido seguir al lanzador durante el lanzamiento.')
    df = pd.DataFrame(rows, columns=['frame'] + [f'{n}_{c}' for n in NAMES for c in 'xyc'])
    df.to_csv(p, index=False); return df

# ---------- 3. cambios izquierda/derecha
def arreglar_lados(df):
    K = np.stack([df[[f'{n}_x', f'{n}_y']].to_numpy() for n in NAMES], 1)
    C = np.stack([df[f'{n}_c'].to_numpy() for n in NAMES], 1)
    cambios = 0
    for pares in (PAIRS_LEG, PAIRS_ARM):
        for t in range(1, len(K)):
            idx_l = [p[0] for p in pares]; idx_r = [p[1] for p in pares]
            prev = K[t-1]; cur = K[t]
            d_same = np.nansum(np.linalg.norm(cur[idx_l]-prev[idx_l], axis=1) + np.linalg.norm(cur[idx_r]-prev[idx_r], axis=1))
            d_swap = np.nansum(np.linalg.norm(cur[idx_r]-prev[idx_l], axis=1) + np.linalg.norm(cur[idx_l]-prev[idx_r], axis=1))
            if d_swap < 0.6*d_same:
                K[t, idx_l + idx_r] = K[t, idx_r + idx_l]; C[t, idx_l + idx_r] = C[t, idx_r + idx_l]; cambios += 1
    for j, n in enumerate(NAMES):
        df[f'{n}_x'], df[f'{n}_y'], df[f'{n}_c'] = K[:,j,0], K[:,j,1], C[:,j]
    return df, cambios

# ---------- 4. estabilización
def movimiento_camara(video, frames, df, out):
    os.makedirs(out, exist_ok=True); p = os.path.join(out, 'camara.npz')
    if os.path.exists(p):
        d = np.load(p); c = dict(zip(d['f'].tolist(), d['T']))
        if all(f in c for f in frames): return c      # si cambia la salida puede faltar algún fotograma
    prev = None; acum = np.eye(3); T = {}
    kp = df.set_index('frame')
    for n_, (i, img) in enumerate(leer(video, frames)):
        prog('camara', n_, len(frames))
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY); H, W = g.shape
        mask = np.full_like(g, 255)
        e = 0.5 if min(H, W) >= 1000 else 1.0     # flujo óptico a media resolución en vídeos de 1080p o más
        if i in kp.index:   # tapar al atleta
            xs = kp.loc[i, [f'{n}_x' for n in NAMES]].to_numpy(); ys = kp.loc[i, [f'{n}_y' for n in NAMES]].to_numpy()
            x0, x1, y0, y1 = np.nanmin(xs), np.nanmax(xs), np.nanmin(ys), np.nanmax(ys); h = y1 - y0
            mask[int(max(0, y0-.4*h)):int(min(H, y1+.2*h)), int(max(0, x0-.5*h)):int(min(W, x1+.5*h))] = 0
        if e != 1.0: g = cv2.resize(g, None, fx=e, fy=e, interpolation=cv2.INTER_AREA); mask = cv2.resize(mask, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_NEAREST)
        if prev is not None:
            pts = cv2.goodFeaturesToTrack(prev[0], 400, 0.01, max(4, round(8*e)), mask=prev[1])
            M = None
            if pts is not None and len(pts) > 20:
                nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev[0], g, pts, None)
                ok = st.ravel() == 1
                if ok.sum() > 15:
                    M, inl = cv2.estimateAffinePartial2D(pts[ok]/e, nxt[ok]/e, method=cv2.RANSAC, ransacReprojThreshold=2.0)
            if M is not None: acum = np.vstack([M, [0, 0, 1]]) @ acum
        T[i] = acum.copy(); prev = (g, mask)
    np.savez(p, f=np.array(list(T)), T=np.array(list(T.values()))); return T

def a_referencia(x, y, Tf, Tref):
    """Pasa un punto del fotograma f a coordenadas del fotograma de referencia."""
    M = Tref @ np.linalg.inv(Tf); v = M @ np.array([x, y, 1.0]); return v[0], v[1]
def dibujar_esqueletos(out, df):
    d = os.path.join(out, 'esqueleto')
    for r in df.itertuples(index=False):
        f = int(r.frame); src = os.path.join(d, f'f_{f:04d}.jpg')
        if not os.path.exists(src): continue
        im = cv2.imread(src); im = cv2.flip(im, 1) if ESPEJO else im; H, W = im.shape[:2]; lw = max(2, round(W/320))
        xy = np.array([[getattr(r, f'{n}_x'), getattr(r, f'{n}_y')] for n in NAMES]); cf = np.array([getattr(r, f'{n}_c') for n in NAMES])
        for p, q in BONES:
            if cf[p] > .3 and cf[q] > .3:
                col = (0, 255, 255) if (p in RIGHT and q in RIGHT) else (255, 190, 0)
                cv2.line(im, tuple(map(int, xy[p])), tuple(map(int, xy[q])), col, lw, cv2.LINE_AA)
        for j in range(5, 17):
            if cf[j] > .3: cv2.circle(im, tuple(map(int, xy[j])), lw+1, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.imwrite(os.path.join(d, f'p_{f:04d}.jpg'), im, [cv2.IMWRITE_JPEG_QUALITY, 90])

