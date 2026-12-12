#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Análisis completo de un lanzamiento de peso en lateral, con un solo comando.

Uso:
  python3 analizar.py VIDEO OUT --altura 1.80 [--fps-real 240] [--marca M] [--contenedor D]
                      [--ron F] [--lon F] [--suelta F] [--rapido]

Pasos (cada uno se guarda en OUT y se reutiliza si vuelves a ejecutar con otros eventos):
  1. Pasada rápida (YOLO26s-pose, ~10 imágenes/s de vídeo) para encontrar el lanzamiento.
  2. Pasada fina solo en la ventana del lanzamiento (YOLO26l-pose sobre un recorte del atleta).
  3. Corrección de cambios izquierda/derecha de las piernas y brazos.
  4. Estabilización: si la cámara se mueve, se calcula su movimiento con el fondo y todo se
     pasa a las coordenadas del fotograma de salida.
  5. Detección del peso en vuelo (YOLO26m) solo después de la salida, y trayectoria limpia.
  6. Eventos automáticos: L-off, R-on, L-on, salida (revísalos en hoja_eventos.jpg).
  7. medidas.py: escala con la estatura, salida, caída, datos de fase, trayectoria.jpg.
  8. spec_base.json con los fotogramas de cada fase para anotar.py.

--ron/--lon/--suelta corrigen los eventos automáticos (se recalcula en segundos, sin repetir la pose).
--balon-manual pts.json: el peso marcado a mano ([[frame, x, y], ...] en píxeles de cada imagen;
  usa rejilla.py zoom para leerlos). Se corrige el movimiento de cámara automáticamente.
--rapido: usa YOLO26m en la pasada fina (≈20 % más rápido, algo menos preciso).
"""
import argparse, json, os, subprocess, sys, time
import cv2, numpy as np, pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.expanduser('~/.cache/peso_modelos')
URL = 'https://github.com/ultralytics/assets/releases/download/v8.4.0/{}'
NAMES = ['nose','leye','reye','lear','rear','lsh','rsh','lel','rel','lwr','rwr',
         'lhip','rhip','lkn','rkn','lank','rank']
BONES = [(5,6),(5,7),(7,9),(6,8),(8,10),(5,11),(6,12),(11,12),(11,13),(13,15),(12,14),(14,16)]
RIGHT = {2,4,6,8,10,12,14,16}
PAIRS_LEG = [(11,12),(13,14),(15,16)]; PAIRS_ARM = [(5,6),(7,8),(9,10)]

def log(*a): print(time.strftime('%H:%M:%S'), *a, flush=True)

def prog(fase, i, n): print(f'@@ {fase} {min(1, i/max(1, n)):.3f}', flush=True)

def modelo(n):
    os.makedirs(CACHE, exist_ok=True); p = os.path.join(CACHE, n)
    if not os.path.exists(p) or os.path.getsize(p) < 1_000_000:
        log('Descargando el modelo', n)
        import urllib.request
        urllib.request.urlretrieve(URL.format(n), p + '.parte'); os.replace(p + '.parte', p)
    from ultralytics import YOLO
    return YOLO(p)

def leer(video, idxs):
    """Va dando (numero, imagen) solo de los fotogramas pedidos, sin guardarlos en memoria."""
    cap = cv2.VideoCapture(video); want = set(idxs); i = 0; last = max(idxs)
    while i <= last:
        ok = cap.grab()
        if not ok: break
        if i in want:
            ok, f = cap.retrieve()
            if ok: yield i, f
        i += 1
    cap.release()

def mayor(r):
    if r.keypoints is None or len(r.boxes) == 0: return None
    b = r.boxes.xyxy.cpu().numpy(); k = int(((b[:,2]-b[:,0])*(b[:,3]-b[:,1])).argmax())
    return b[k], r.keypoints.xy[k].cpu().numpy(), r.keypoints.conf[k].cpu().numpy()

# ---------- 1. pasada rápida
def pasada_rapida(video, nfr, fps, out):
    p = os.path.join(out, 'rapida.npz')
    if os.path.exists(p): d = np.load(p); return d['f'], d['k'], d['c']
    m = modelo('yolo26s-pose.pt'); paso = max(1, round(fps/10))
    idx = list(range(0, nfr, paso))
    F, K, C = [], [], []
    for i, img in leer(video, idx):
        prog('rapida', i, nfr)
        r = mayor(m(img, imgsz=480, verbose=False, conf=0.25)[0])
        if r is None: continue
        F.append(i); K.append(r[1]); C.append(r[2])
    if len(F) < 5: sys.exit('No se ve a una persona lanzando en el vídeo (o sale muy pequeña).')
    F, K, C = np.array(F), np.array(K), np.array(C)
    np.savez(p, f=F, k=K, c=C); return F, K, C

def brazo_extendido(sh, w, cad):
    """0–1: cuánto se aleja la muñeca del hombro respecto al tronco (en el giro la mano va en el cuello)."""
    d = np.hypot(*(w - sh).T) / np.nanpercentile(np.hypot(*(cad - sh).T), 80)
    return np.clip((d - .35)/.45, 0, 1)

def ventana(F, K, C, fps, nfr, centro=None):
    """Salida aproximada = mayor velocidad de la muñeca derecha estando por encima del hombro."""
    if centro is not None: return max(0, centro - int(2.3*fps)), min(nfr-1, centro + int(0.6*fps)), centro
    w = K[:,10]; sh = K[:,6]; ok = (C[:,10] > .3)
    v = np.r_[0, np.hypot(*np.diff(w, axis=0).T) / np.maximum(np.diff(F), 1)]
    alto = w[:,1] < sh[:,1] + 0.02*np.ptp(K[:,:,1])
    v[~(ok & alto)] = 0
    # la muñeca también va rápida en el giro: la salida es con el brazo estirado
    ext = brazo_extendido(sh, w, K[:,12])
    v = v*np.maximum(ext, np.r_[ext[1:], 0])
    # ...y con la mano claramente por encima del hombro
    v = v*np.clip((sh[:,1] - w[:,1])/(.35*np.nanpercentile(np.hypot(*(K[:,12] - sh).T), 80)), .15, 1)
    if v.max() == 0: return 0, nfr-1, None
    rel = int(F[int(np.argmax(v))])
    a = max(0, rel - int(2.3*fps)); b = min(nfr-1, rel + int(0.6*fps))
    return a, b, rel

# ---------- 2. pasada fina (recorte que sigue al atleta)
def pasada_fina(video, a, b, out, rapido, paso=1):
    p = os.path.join(out, 'kp_raw.csv')
    if os.path.exists(p): return pd.read_csv(p)
    m = modelo('yolo26m-pose.pt' if rapido else 'yolo26l-pose.pt')
    cap = cv2.VideoCapture(video); cap.set(cv2.CAP_PROP_POS_FRAMES, a)
    os.makedirs(os.path.join(out, 'esqueleto'), exist_ok=True)
    rows, box = [], None
    for i in range(a, b+1):
        if (i - a) % paso:
            if not cap.grab(): break
            continue
        ok, f = cap.read()
        if not ok: break
        prog('fina', i - a, b - a)
        H, W = f.shape[:2]; res = None
        if box is not None:
            x0, y0, x1, y1 = box; w, h = x1-x0, y1-y0
            X0, X1 = int(max(0, x0-.45*w)), int(min(W, x1+.45*w)); Y0, Y1 = int(max(0, y0-.3*h)), int(min(H, y1+.2*h))
            res = mayor(m(f[Y0:Y1, X0:X1], imgsz=416, verbose=False, conf=0.25)[0])
            if res is not None: res = (res[0] + [X0, Y0, X0, Y0], res[1] + [X0, Y0], res[2])
        if res is None:
            res = mayor(m(f, imgsz=640, verbose=False, conf=0.25)[0])
        if res is None: box = None; continue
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
        if i in kp.index:   # tapar al atleta
            xs = kp.loc[i, [f'{n}_x' for n in NAMES]].to_numpy(); ys = kp.loc[i, [f'{n}_y' for n in NAMES]].to_numpy()
            x0, x1, y0, y1 = np.nanmin(xs), np.nanmax(xs), np.nanmin(ys), np.nanmax(ys); h = y1 - y0
            mask[int(max(0, y0-.4*h)):int(min(H, y1+.2*h)), int(max(0, x0-.5*h)):int(min(W, x1+.5*h))] = 0
        if prev is not None:
            pts = cv2.goodFeaturesToTrack(prev[0], 400, 0.01, 8, mask=prev[1])
            M = None
            if pts is not None and len(pts) > 20:
                nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev[0], g, pts, None)
                ok = st.ravel() == 1
                if ok.sum() > 15:
                    M, inl = cv2.estimateAffinePartial2D(pts[ok], nxt[ok], method=cv2.RANSAC, ransacReprojThreshold=2.0)
            if M is not None: acum = np.vstack([M, [0, 0, 1]]) @ acum
        T[i] = acum.copy(); prev = (g, mask)
    np.savez(p, f=np.array(list(T)), T=np.array(list(T.values()))); return T

def a_referencia(x, y, Tf, Tref):
    """Pasa un punto del fotograma f a coordenadas del fotograma de referencia."""
    M = Tref @ np.linalg.inv(Tf); v = M @ np.array([x, y, 1.0]); return v[0], v[1]

# ---------- 5. peso en vuelo
def detectar_peso(video, a, b, out, paso=1):
    p = os.path.join(out, f'balones_{a}_{b}_{paso}.csv')
    if os.path.exists(p): return pd.read_csv(p)
    m = modelo('yolo26m.pt'); rows = []
    for i, img in leer(video, list(range(a, b+1, paso))):
        prog('peso', i - a, b - a)
        d = m(img, imgsz=960, conf=0.05, classes=[32], verbose=False)[0]
        for bb, c in zip(d.boxes.xyxy.cpu().numpy(), d.boxes.conf.cpu().numpy()):
            rows.append([i, (bb[0]+bb[2])/2, (bb[1]+bb[3])/2, ((bb[2]-bb[0])+(bb[3]-bb[1]))/4, float(c)])
    df = pd.DataFrame(rows, columns=['frame', 'x', 'y', 'r', 'conf']); df.to_csv(p, index=False); return df

def trayectoria(balls, T, ref, fps, sc_aprox):
    if balls.empty: return None
    b = balls[balls.conf >= 0.12].copy()
    xy = np.array([a_referencia(r.x, r.y, T[int(r.frame)], T[ref]) for r in b.itertuples()])
    b['X'], b['Y'] = xy[:,0], xy[:,1]
    # quitar lo que no se mueve (conos, pesos en el suelo) en coordenadas estabilizadas
    b['k'] = (b.X//8).astype(int).astype(str) + '_' + (b.Y//8).astype(int).astype(str)
    cnt = b.groupby('k').frame.nunique(); b = b[~b.k.isin(cnt[cnt >= max(3, round(3*fps/30))].index)]
    maxstep = 25*sc_aprox/fps; chains = []
    for f in sorted(b.frame.unique()):
        for r in b[b.frame == f].itertuples():
            best = None
            for ch in chains:
                lf, lx, ly = ch[-1]; df_ = f - lf
                if 0 < df_ <= max(3, int(fps/30)*3):
                    if len(ch) >= 2:
                        pf, px, py = ch[-2]; vx, vy = (lx-px)/(lf-pf), (ly-py)/(lf-pf)
                        e = np.hypot(r.X-(lx+vx*df_), r.Y-(ly+vy*df_))
                    else: e = np.hypot(r.X-lx, r.Y-ly)
                    if e < maxstep*df_ and (best is None or e < best[0]): best = (e, ch)
            if best: best[1].append((f, r.X, r.Y))
            else: chains.append([(f, r.X, r.Y)])
    chains = [c for c in chains if len(c) >= 4 and np.sum(np.hypot(np.diff([p[1] for p in c]), np.diff([p[2] for p in c]))) > 0.5*sc_aprox]
    if not chains: return None
    return max(chains, key=len)

def vuelo_creible(ch, sc, fps):
    """Descarta cadenas de detecciones que no caen como un objeto lanzado."""
    c = np.array(ch, float); t = (c[:,0] - c[0,0])/fps; Y = -c[:,2]/sc; X = c[:,1]/sc
    py, px = np.polyfit(t, Y, 2), np.polyfit(t, X, 1)
    e = np.hypot(np.polyval(py, t) - Y, np.polyval(px, t) - X)
    return 3 < -2*py[0] < 20 and np.sqrt((e**2).mean()) < .12

# ---------- 6. eventos
def eventos(dfe, fps, sc, rel):
    """Apoyos por pie con velocidad del tobillo (coordenadas estabilizadas)."""
    f = dfe.frame.to_numpy()
    st = max(1, int(np.median(np.diff(f)))) if len(f) > 1 else 1       # fotogramas entre filas
    paso = max(1, round(fps/30/st))
    def contacto(n):
        x = pd.Series(dfe[f'{n}_x'].to_numpy()).interpolate(limit_area='inside').rolling(3, center=True, min_periods=1).median().to_numpy()
        y = pd.Series(dfe[f'{n}_y'].to_numpy()).interpolate(limit_area='inside').rolling(3, center=True, min_periods=1).median().to_numpy()
        v = np.hypot(np.gradient(x), np.gradient(y)) * fps / (sc*st)
        # suelo local (0,2 s antes y después): si la cámara no está del todo en lateral, el fondo y el frente del
        # círculo salen a distinta altura en la imagen
        n = max(2, round(0.2*fps/st)) + 1
        bajo = pd.Series(np.fmax(dfe.rank_y, dfe.lank_y).to_numpy()).rolling(3, center=True, min_periods=1).median()
        antes = bajo.rolling(n, min_periods=1).max().to_numpy()
        despues = bajo[::-1].rolling(n, min_periods=1).max().to_numpy()[::-1]
        suelo = np.fmin(antes, despues)
        c = (v < 1.5) & (y > suelo - 0.14*sc)
        # cerrar huecos cortos (pivote sobre la punta) y quitar apoyos de un solo fotograma
        c = pd.Series(c.astype(float)).rolling(2*paso+1, center=True, min_periods=1).max().rolling(2*paso+1, center=True, min_periods=1).min().to_numpy() > 0.5
        return c
    R, L = contacto('rank'), contacto('lank')
    i_rel = int(np.argmin(np.abs(f - rel)))
    # L-on: inicio del último apoyo izquierdo antes de la salida
    j = i_rel
    while j > 0 and not L[j]: j -= 1
    while j > 0 and L[j-1]: j -= 1
    lon = int(f[j])
    # R-on: inicio del apoyo derecho que está activo justo antes de L-on
    k = j - 1
    while k > 0 and not R[k]: k -= 1
    while k > 0 and R[k-1]: k -= 1
    ron = int(f[k])
    # L-off: fin del apoyo izquierdo que hay en R-on o justo antes (si es después de R-on: no hay vuelo)
    m = k
    if L[m]:
        while m < len(L)-1 and L[m+1]: m += 1
    else:
        while m > 0 and not L[m]: m -= 1
    loff = int(f[m]) if L[m] else None
    # afinar con la altura del tobillo respecto a donde se queda apoyado. Umbrales ajustados mirando
    # 5 lanzamientos grabados a 30 fps
    u = max(1, round(fps/30/st))
    def afinar(n, i, alto_m, vmax):
        x, y = (dfe[f'{n}_{c}'].to_numpy() for c in 'xy')
        mx, my = (pd.Series(q).rolling(3, center=True, min_periods=1).median() for q in (x, y))
        v = np.hypot(np.gradient(mx), np.gradient(my))*fps/(sc*st)
        for q in range(max(0, i - 3*u), min(len(y) - 5*u, i + 5*u)):
            quieto = np.nanmedian(y[q + 2*u:q + 5*u + 1])
            if abs(quieto - y[q])/sc <= alto_m and v[q] <= vmax: return q
        return i
    j2, k2 = afinar('lank', j, .03, 1.6), afinar('rank', k, .05, 2.6)
    if k2 < j2 < i_rel: lon, ron = int(f[j2]), int(f[k2])
    if loff is not None:      # el tobillo sube antes de que la punta deje el suelo
        y = dfe.lank_y.to_numpy(); base = np.nanmedian(y[max(0, m - 8*u):max(1, m - 2*u)])
        while m < len(y) - 1 and f[m+1] < lon and (base - y[m+1])/sc <= .10: m += 1
        loff = int(f[m])
    vuelo = None if loff is None else round((ron - loff)/fps, 3)
    return dict(loff=loff, ron=ron, lon=lon, suelta=int(rel), vuelo_s=vuelo)

def hoja_eventos(out, ev, fps, df):
    from PIL import Image, ImageDraw, ImageFont
    fnt = ImageFont.truetype(os.path.join(AQUI, 'fuentes', 'DejaVuSans-Bold.ttf'), 20)
    nombres = [('loff', 'L-off'), ('ron', 'R-on'), ('lon', 'L-on'), ('suelta', 'Salida')]
    tiles = []
    xs = df[[f'{n}_x' for n in NAMES]].to_numpy(); ys = df[[f'{n}_y' for n in NAMES]].to_numpy()
    for k, nom in nombres:
        f0 = ev.get(k)
        if f0 is None: continue
        for d in (-2, -1, 0, 1, 2):
            disp = sorted(df.frame.astype(int)); j0 = int(np.argmin(np.abs(np.array(disp) - f0)))
            jj = j0 + d*max(1, round(fps/30/max(1, (disp[1]-disp[0]) if len(disp) > 1 else 1)))
            if not (0 <= jj < len(disp)): continue
            f = disp[jj]
            p = os.path.join(out, 'esqueleto', f'p_{f:04d}.jpg')
            if not os.path.exists(p): continue
            im = Image.open(p).convert('RGB')
            row = df.index[df.frame == f]
            if len(row):
                i_ = row[0]; x0, x1 = np.nanmin(xs[i_]), np.nanmax(xs[i_]); y0, y1 = np.nanmin(ys[i_]), np.nanmax(ys[i_]); hh = y1 - y0
                cx = (x0 + x1)/2; cy = (y0 + y1)/2
                im = im.crop((int(max(0, cx-.6*hh)), int(max(0, cy-.75*hh)), int(min(im.width, cx+.6*hh)), int(min(im.height, cy+.65*hh))))
            k_ = 300/im.height; im = im.resize((max(1, int(im.width*k_)), 300))
            dr = ImageDraw.Draw(im); col = (255, 255, 0) if d == 0 else (255, 255, 255)
            dr.text((4, 2), f'{nom} {f}' if d == 0 else str(f), font=fnt, fill=col, stroke_width=3, stroke_fill=(0, 0, 0))
            tiles.append(im)
    if not tiles: return
    w = max(t.width for t in tiles); h = 300; S = Image.new('RGB', (5*w, ((len(tiles)+4)//5)*h))
    for i, t in enumerate(tiles): S.paste(t, ((i % 5)*w, (i//5)*h))
    S.save(os.path.join(out, 'hoja_eventos.jpg'), quality=85)

def dibujar_esqueletos(out, df):
    d = os.path.join(out, 'esqueleto')
    for r in df.itertuples(index=False):
        f = int(r.frame); src = os.path.join(d, f'f_{f:04d}.jpg')
        if not os.path.exists(src): continue
        im = cv2.imread(src); H, W = im.shape[:2]; lw = max(2, round(W/320))
        xy = np.array([[getattr(r, f'{n}_x'), getattr(r, f'{n}_y')] for n in NAMES]); cf = np.array([getattr(r, f'{n}_c') for n in NAMES])
        for p, q in BONES:
            if cf[p] > .3 and cf[q] > .3:
                col = (0, 255, 255) if (p in RIGHT and q in RIGHT) else (255, 190, 0)
                cv2.line(im, tuple(map(int, xy[p])), tuple(map(int, xy[q])), col, lw, cv2.LINE_AA)
        for j in range(5, 17):
            if cf[j] > .3: cv2.circle(im, tuple(map(int, xy[j])), lw+1, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.imwrite(os.path.join(d, f'p_{f:04d}.jpg'), im, [cv2.IMWRITE_JPEG_QUALITY, 90])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('video'); ap.add_argument('out'); ap.add_argument('--altura', type=float, required=True)
    ap.add_argument('--fps-real', type=float); ap.add_argument('--marca', type=float); ap.add_argument('--contenedor', type=float)
    ap.add_argument('--ron', type=int); ap.add_argument('--lon', type=int); ap.add_argument('--suelta', type=int); ap.add_argument('--loff', type=int)
    ap.add_argument('--centro', type=int, help='fotograma aproximado de la salida, si no se encuentra solo')
    ap.add_argument('--rapido', action='store_true')
    ap.add_argument('--balon-manual', help='JSON [[frame, x, y], ...] con el peso marcado a mano en píxeles de cada imagen')
    ap.add_argument('--fps-analisis', type=float, default=120, help='como mucho, estas imágenes por segundo real en la pasada fina')
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); t0 = time.time()
    cap = cv2.VideoCapture(a.video); fps_file = cap.get(cv2.CAP_PROP_FPS) or 30.0
    nfr = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); W = int(cap.get(3)); H = int(cap.get(4)); cap.release()
    fps = a.fps_real or fps_file
    log(f'Vídeo: {W}x{H}, {nfr} fotogramas, {fps_file:.1f} fps de archivo, {fps:.1f} fps reales')
    F, K, C = pasada_rapida(a.video, nfr, fps, a.out)
    ini, fin, rel0 = ventana(F, K, C, fps, nfr, a.centro)
    log(f'Pasada rápida: {len(F)} fotogramas. Lanzamiento entre {ini} y {fin} (salida aprox. {rel0})')
    df = pasada_fina(a.video, ini, fin, a.out, a.rapido, max(1, round(fps/a.fps_analisis)))
    df, cambios = arreglar_lados(df.copy())
    log(f'Pasada fina: {len(df)} fotogramas; {cambios} cambios izquierda/derecha corregidos')
    frames = df.frame.astype(int).tolist()
    # escala aproximada para el seguimiento (muslo ~0,245·H)
    th = np.hypot(df.rhip_x-df.rkn_x, df.rhip_y-df.rkn_y); sc0 = float(np.nanpercentile(th, 90)/(0.245*a.altura))
    # salida aproximada en la pasada fina: mayor velocidad de la muñeca con la mano por encima del hombro
    w = df[['rwr_x', 'rwr_y']].to_numpy(); v = np.r_[0, np.hypot(*np.diff(w, axis=0).T)]
    alto = df.rwr_y.to_numpy() < df.rsh_y.to_numpy(); v[~alto] = 0
    ext = brazo_extendido(df[['rsh_x', 'rsh_y']].to_numpy(), w, df[['rhip_x', 'rhip_y']].to_numpy())
    v = v*np.maximum(ext, np.r_[ext[1:], 0])
    v[np.r_[0, np.diff(ext)] < -.15] = 0                  # recogiendo el brazo: ya ha soltado
    if rel0 is not None: v[np.abs(df.frame.to_numpy() - rel0) > max(.12*fps, 2)] = 0
    rel_aprox = a.suelta or int(df.frame.iloc[int(np.argmax(v))])
    b0, b1, bp = max(ini, rel_aprox - int(0.1*fps)), min(fin, rel_aprox + int(0.5*fps)), max(1, round(fps/60))
    balls = detectar_peso(a.video, b0, b1, a.out, bp)
    todos = sorted(set(frames) | set(range(b0, b1+1, bp)))
    T = movimiento_camara(a.video, todos, df, a.out)
    mov = max(np.hypot(*(T[f][:2, 2] - T[todos[0]][:2, 2])) for f in todos)
    log(f'Movimiento de cámara máximo: {mov:.0f} px' + (' (cámara fija)' if mov < 5 else ' (corrigiendo)'))
    ref = rel_aprox if rel_aprox in T else frames[-1]
    # coordenadas estabilizadas (referencia = salida)
    dfe = df.copy()
    for n in NAMES:
        xy = np.array([a_referencia(x, y, T[int(f)], T[ref]) for f, x, y in zip(df.frame, df[f'{n}_x'], df[f'{n}_y'])])
        dfe[f'{n}_x'], dfe[f'{n}_y'] = xy[:, 0], xy[:, 1]
    if a.balon_manual:
        pts = json.load(open(a.balon_manual)); faltan = [int(p[0]) for p in pts if int(p[0]) not in T]
        if faltan:
            T.update({k: v for k, v in movimiento_camara(a.video, sorted(set(T) | set(faltan)), df, a.out + '/_tmp').items()})
        ch = [(float(f), *a_referencia(x, y, T[int(f)], T[ref])) for f, x, y in pts]
    else:
        ch = trayectoria(balls, T, ref, fps, sc0)
        if ch is not None and not vuelo_creible(ch, sc0, fps): ch = None
        # sentido del lanzamiento: hacia donde avanza el pie izquierdo (0 si la toma va en diagonal)
        fr_ = df.frame.to_numpy(); en = lambda f: int(np.argmin(np.abs(fr_ - f)))
        av = (dfe.lank_x.iloc[en(rel_aprox)] - dfe.lank_x.iloc[en(rel_aprox - .9*fps)])/sc0
        sentido = float(np.sign(av)) if abs(av) > 1.1 else 0.
        munecas = {int(f): (x, y) for f, x, y in zip(fr_, dfe.rwr_x, dfe.rwr_y) if abs(f - rel_aprox) <= .15*fps}
        import peso_movimiento as pm
        yc = [(int(r.frame), *a_referencia(r.x, r.y, T[int(r.frame)], T[ref]), float(r.conf)) for r in balls.itertuples()]
        ch_y = pm.vuelo_yolo(yc, munecas, rel_aprox, sc0, fps, sentido)
        if ch_y is not None: ch = ch_y
        elif ch is not None and sentido and np.sign(ch[-1][1] - ch[0][1]) != sentido: ch = None
        if ch is None:
            cajas = {}; kx = df[[f'{n}_x' for n in NAMES]].to_numpy(); ky = df[[f'{n}_y' for n in NAMES]].to_numpy()
            for j, f in enumerate(df.frame.astype(int)):
                m_ = .08*a.altura*sc0
                cajas[f] = (np.nanmin(kx[j]) - m_, np.nanmin(ky[j]) - 2*m_, np.nanmax(kx[j]) + m_, np.nanmax(ky[j]) + 2*m_)
            imgs = dict(leer(a.video, [f for f in range(b0, b1+1, bp) if f >= rel_aprox - 2]))
            i_ = int(np.argmin(np.abs(df.frame.to_numpy() - rel_aprox)))
            mano = a_referencia(df.rwr_x.iloc[i_], df.rwr_y.iloc[i_], T[int(df.frame.iloc[i_])], T[ref])
            ch2 = pm.parabola(pm.candidatos(imgs, T, ref, cajas, sc0), mano, rel_aprox, sc0, fps, sentido)
            if ch2 is not None: ch = ch2; log('Peso encontrado por movimiento')
    log(f'Peso en vuelo: {0 if ch is None else len(ch)} puntos')
    df.insert(1, 't', df.frame/fps); dfe.insert(1, 't', dfe.frame/fps)
    est = os.path.join(a.out, 'estab'); os.makedirs(est, exist_ok=True)
    df.to_csv(os.path.join(a.out, 'kp.csv'), index=False)       # para dibujar (píxeles de cada imagen)
    dfe.to_csv(os.path.join(est, 'kp.csv'), index=False)         # para medir (sin movimiento de cámara)
    json.dump(dict(video=a.video, fps_archivo=fps_file, fps_real=fps, ancho=W, alto=H, fotogramas=nfr,
                   ventana=[ini, fin], referencia=ref, camara_px=float(mov)),
              open(os.path.join(est, 'info.json'), 'w'), indent=1)
    json.dump(dict(fps_archivo=fps_file, fps_real=fps), open(os.path.join(a.out, 'info.json'), 'w'))
    pd.DataFrame(columns=['frame', 'x', 'y', 'r', 'conf']).to_csv(os.path.join(est, 'balones.csv'), index=False)
    dibujar_esqueletos(a.out, df)
    # salida desde la trayectoria (o la aproximada) y eventos
    cmd = [sys.executable, os.path.join(AQUI, 'medidas.py'), est, '--altura', str(a.altura), '--out', a.out, '--solo-json']
    if ch is not None:
        json.dump([list(map(float, p)) for p in ch], open(os.path.join(a.out, 'balon.json'), 'w'))
        cmd += ['--balon-manual', os.path.join(a.out, 'balon.json')]
    if a.suelta or ch is None: cmd += ['--suelta', str(a.suelta or rel_aprox)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    rel = json.load(open(os.path.join(a.out, 'medidas.json')))['salida']['fotograma_salida']
    ev = eventos(dfe, fps, sc0, rel)
    if not (a.ron and a.lon) and not (ev['ron'] < ev['lon'] < rel and ev['lon'] - ev['ron'] < 0.6*fps and rel - ev['lon'] < 0.6*fps):
        # no se han distinguido los apoyos: valores de partida para corregirlos a mano en la app
        lon_ = rel - round(0.2*fps); ron_ = lon_ - round(0.25*fps)
        ev = dict(loff=ron_ - round(0.05*fps), ron=ron_, lon=lon_, suelta=int(rel), dudoso=True)
    if a.ron: ev['ron'] = a.ron
    if a.lon: ev['lon'] = a.lon
    if a.loff: ev['loff'] = a.loff
    ev['vuelo_s'] = None if ev['loff'] is None else round((ev['ron'] - ev['loff'])/fps, 3)
    # avance del pie izquierdo en la imagen: ~1,5 m si la toma es lateral, mucho menos si es en diagonal
    if ev['loff'] is not None:
        j = [int(np.argmin(np.abs(dfe.frame.to_numpy() - ev[k]))) for k in ('loff', 'lon')]
        ev['avance_izq_m'] = round(float(abs(dfe.lank_x.iloc[j[1]] - dfe.lank_x.iloc[j[0]])/sc0), 2)
    ev['cambios_lado'] = cambios
    ev['manual'] = bool(a.ron and a.lon)      # apoyos revisados a mano: se dan por buenos
    json.dump(ev, open(os.path.join(a.out, 'eventos.json'), 'w'))
    cmd = [c for c in cmd if c != '--solo-json']
    cmd += ['--ron', str(ev['ron']), '--lon', str(ev['lon']), '--suelta', str(rel)]
    if a.marca: cmd += ['--marca', str(a.marca)]
    if a.contenedor is not None: cmd += ['--contenedor', str(a.contenedor)]
    r = subprocess.run(cmd, check=True, capture_output=True, text=True)
    hoja_eventos(a.out, ev, fps, df)
    # spec base para anotar.py
    paso = max(1, round(fps/30))
    fases = [('Giro sobre el pie izquierdo', ev['loff'] - 6*paso if ev['loff'] else ev['ron'] - 10*paso),
             ('Salida hacia el centro (despega el izquierdo)', ev['loff'] or ev['ron'] - 3*paso),
             ('Apoyo del pie derecho en el centro', ev['ron']),
             ('Transición: llega el izquierdo', (ev['ron'] + ev['lon'])//2),
             ('Posición de fuerza (apoya el izquierdo)', ev['lon']),
             ('Empuje', (ev['lon'] + rel)//2),
             ('Salida del peso', rel),
             ('Recuperación', min(rel + 5*paso, int(df.frame.max())))]
    disp = set(df.frame.astype(int))
    imgs = []
    for tit, f in fases:
        f = min(disp, key=lambda x: abs(x - f))
        imgs.append(dict(frame=int(f), titulo=tit, estado='neutro', haces='', mejorar='', bien='', corto='',
                         marcas=[{"tipo": "angulo", "puntos": ["rhip", "rkn", "rank"], "texto": "rodilla der."}]))
    spec = dict(dirs=[os.path.abspath(a.out)], fps=fps, imagenes=imgs,
                panel=[imgs[2]['frame'], imgs[3]['frame'], imgs[4]['frame'], imgs[6]['frame']])
    json.dump(spec, open(os.path.join(a.out, 'spec_base.json'), 'w'), indent=1, ensure_ascii=False)
    log(f'Eventos: {ev}  ·  total {time.time()-t0:.0f} s')
    print(r.stdout)

if __name__ == '__main__':
    main()
