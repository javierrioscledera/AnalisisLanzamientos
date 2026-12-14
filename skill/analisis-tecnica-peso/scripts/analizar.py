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
NAMES = NAMES + ['ltoe', 'rtoe', 'lheel', 'rheel']          # puntos del pie (RTMPose Halpe26); con YOLO, vacíos
NK = len(NAMES)
BONES = [(5,6),(5,7),(7,9),(6,8),(8,10),(5,11),(6,12),(11,12),(11,13),(13,15),(12,14),(14,16),
         (15,19),(19,17),(17,15),(16,20),(20,18),(18,16)]
RIGHT = {2,4,6,8,10,12,14,16,18,20}
PAIRS_LEG = [(11,12),(13,14),(15,16),(17,18),(19,20)]; PAIRS_ARM = [(5,6),(7,8),(9,10)]

def log(*a): print(time.strftime('%H:%M:%S'), *a, flush=True)

def modelo(n):
    os.makedirs(CACHE, exist_ok=True); p = os.path.join(CACHE, n)
    if not os.path.exists(p) or os.path.getsize(p) < 1_000_000:
        log('Descargando el modelo', n)
        import urllib.request
        urllib.request.urlretrieve(URL.format(n), p + '.parte'); os.replace(p + '.parte', p)
    from ultralytics import YOLO
    return YOLO(p)

_LUT = {}
from collections import OrderedDict
_MEM = OrderedDict(); _MEM_VID = [None, 0, None]; _MEM_MAX = 2.5e9   # vídeo, bytes, gamma de luz del vídeo
_DEC = {}

def luz(f, decidir=False):
    """Poca o mucha luz: gamma + contraste local (CLAHE). Se decide una vez por vídeo (con su primer fotograma
    leído) para que el brillo no cambie de un fotograma a otro."""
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
    """Va dando (numero, imagen) de los fotogramas pedidos, en orden. Cada fotograma se decodifica una sola vez
    por análisis (el HEVC del iPhone cuesta ~0,1 s por imagen) y queda en memoria hasta ~2,5 GB."""
    if _MEM_VID[0] != video:
        _MEM.clear(); _MEM_VID[:] = [video, 0, None]
        for c in _DEC.values(): c[0].release()
        _DEC.clear()
    for i in sorted(set(int(j) for j in idxs)):
        if i in _MEM:
            _MEM.move_to_end(i); yield i, _MEM[i].copy(); continue
        cap, pos = _DEC.get(video, (None, 0))
        if cap is None or pos > i:
            if cap is not None: cap.release()
            cap, pos = cv2.VideoCapture(video), 0
        if i - pos > 30: cap.set(cv2.CAP_PROP_POS_FRAMES, i); pos = i    # mismo salto que usaba la pasada fina
        ok = True
        while pos < i and ok: ok = cap.grab(); pos += 1
        ok, f = cap.read() if ok else (False, None)
        if not ok: _DEC[video] = (cap, 10**9); break
        _DEC[video] = (cap, i + 1)
        f = luz(f, decidir=_MEM_VID[2] is None); _MEM[i] = f; _MEM_VID[1] += f.nbytes
        while _MEM_VID[1] > _MEM_MAX and len(_MEM) > 1:
            _, v = _MEM.popitem(last=False); _MEM_VID[1] -= v.nbytes
        yield i, f.copy()

def mayor(r):
    if r.keypoints is None or len(r.boxes) == 0: return None
    b = r.boxes.xyxy.cpu().numpy(); k = int(((b[:,2]-b[:,0])*(b[:,3]-b[:,1])).argmax())
    return b[k], r.keypoints.xy[k].cpu().numpy(), r.keypoints.conf[k].cpu().numpy()

# ---------- 1. pasada rápida
def pasada_rapida(video, nfr, fps, out):
    """Todas las personas a ~10 imágenes/s; se elige al lanzador por su actividad (no por tamaño)."""
    import pickle, seguimiento as sg
    p = os.path.join(out, 'rapida.pkl')
    if os.path.exists(p): fr, dets = pickle.load(open(p, 'rb'))
    else:
        m = modelo('yolo26s-pose.pt'); paso = max(1, round(fps/10))
        fr, dets = [], []
        for i, img in leer(video, list(range(0, nfr, paso))):
            fr.append(i); dets.append(sg.todas(m(img, imgsz=640, verbose=False, conf=0.25)[0]))
        pickle.dump((fr, dets), open(p, 'wb'))
    ps = sg.pistas(fr, dets)
    lan = sg.elegir_lanzador(ps, fps)
    if lan is None or len(lan) < 5: sys.exit('No se ve a una persona lanzando en el vídeo (o sale muy pequeña).')
    return lan, len(ps)

def brazo_extendido(sh, w, cad):
    """0–1: cuánto se aleja la muñeca del hombro respecto al tronco (en el giro la mano va en el cuello)."""
    d = np.hypot(*(w - sh).T) / np.nanpercentile(np.hypot(*(cad - sh).T), 80)
    return np.clip((d - .35)/.45, 0, 1)

def ventana(lan, fps, nfr, centro=None):
    """Devuelve inicio y fin de la pasada fina, salida aproximada y tramo donde buscar la salida."""
    import seguimiento as sg
    if centro is not None:
        return max(0, centro - int(2.3*fps)), min(nfr-1, centro + int(0.8*fps)), centro, (centro - int(.4*fps), centro + int(.4*fps))
    t = sg.tramo_lanzamiento(lan, fps)
    if t is None: return 0, nfr-1, None, (0, nfr-1)
    a, b = t
    return max(0, a - int(2.0*fps)), min(nfr-1, b + int(0.8*fps)), (a + b)//2, (a, min(nfr-1, b + int(.3*fps)))

# ---------- 2. pasada fina (recorte que sigue al atleta)
def pasada_fina(video, a, b, out, rapido, paso=1, lan=None, motor='yolo'):
    """Sigue al lanzador por continuidad (no a la persona más grande) y marca cuándo alguien le tapa."""
    import seguimiento as sg
    p = os.path.join(out, f'kp_raw_{motor}.csv')
    if os.path.exists(p): return pd.read_csv(p)
    if motor == 'rtm':      # YOLO solo para la caja; el cuerpo lo da RTMPose
        from rtm import RTM
        m = modelo('yolo26m-pose.pt'); rtm_ = RTM(CACHE)
    else: m = modelo('yolo26m-pose.pt' if rapido else 'yolo26l-pose.pt')
    os.makedirs(os.path.join(out, 'esqueleto'), exist_ok=True)
    semilla = lambda i: None if not lan else lan[min(lan, key=lambda f: abs(f - i))][0] if min(abs(f - i) for f in lan) <= 6 else None
    rows, box, perdidos = [], semilla(a), 0
    for i, f in leer(video, list(range(a, b+1, paso))):
        H, W = f.shape[:2]; res = None; otras = []
        if box is not None:
            x0, y0, x1, y1 = box; w, h = x1-x0, y1-y0
            X0, X1 = int(max(0, x0-.45*w)), int(min(W, x1+.45*w)); Y0, Y1 = int(max(0, y0-.3*h)), int(min(H, y1+.2*h))
            ds = [(d[0] + [X0, Y0, X0, Y0], d[1] + [X0, Y0], d[2]) for d in sg.todas(m(f[Y0:Y1, X0:X1], imgsz=416, verbose=False, conf=0.25)[0])]
            res = sg.mejor_coincidencia(ds, box, max_coste=0.6)
            otras = [d for d in ds if d is not res]
        if res is None:
            ds = sg.todas(m(f, imgsz=640, verbose=False, conf=0.25)[0])
            ref_box = box if box is not None else semilla(i)
            res = sg.mejor_coincidencia(ds, ref_box, max_coste=0.6 if box is not None else 1.0) if ref_box is not None else sg.mejor_coincidencia(ds, None)
            otras = [d for d in ds if d is not res]
        if res is None:                      # perdido: no saltar a otra persona; esperar y volver a la pista rápida
            perdidos += 1
            if perdidos > 3: box = semilla(i)
            continue
        perdidos = 0
        box, xy, cf = res
        # alguien delante: su caja tapa la del atleta y sus pies están más abajo (más cerca de la cámara)
        ocl = max([sg.solape(box, o[0]) for o in otras if o[0][3] >= box[3] - 0.05*(box[3]-box[1])] or [0.0])
        if motor == 'rtm': xy, cf = rtm_(f, box)          # cuerpo y pies con RTMPose-x sobre la caja del atleta
        xy = np.vstack([xy, np.full((NK - len(xy), 2), np.nan)]); cf = np.r_[cf, np.zeros(NK - len(cf))]
        rows.append([i] + [float(v) for j in range(NK) for v in (xy[j,0], xy[j,1], cf[j])] + [round(float(ocl), 3)])
        cv2.imwrite(os.path.join(out, 'esqueleto', f'f_{i:04d}.jpg'), f, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if len(rows) < 10: sys.exit('No se ha podido seguir al lanzador durante el lanzamiento.')
    df = pd.DataFrame(rows, columns=['frame'] + [f'{n}_{c}' for n in NAMES for c in 'xyc'] + ['ocl'])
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


# ---------- 3b. limpieza de puntos (gente delante, saltos, huesos imposibles)
HUESOS = [(11,13),(13,15),(12,14),(14,16),(5,7),(7,9),(6,8),(8,10)]      # (proximal, distal)
def limpiar(df, dfe, sc, fps):
    """Quita puntos poco fiables y los rellena por interpolación (huecos cortos). Devuelve un resumen."""
    n = len(df); st = max(1, int(np.median(np.diff(df.frame)))) if n > 1 else 1
    lim = max(2, round(0.13*fps/st))                     # hueco máximo que se rellena (~0,13 s)
    malo = np.zeros((n, NK), bool)
    ocl = df['ocl'].to_numpy() if 'ocl' in df else np.zeros(n)
    X = np.stack([dfe[f'{q}_x'].to_numpy() for q in NAMES], 1); Y = np.stack([dfe[f'{q}_y'].to_numpy() for q in NAMES], 1)
    Cf = np.stack([df[f'{q}_c'].to_numpy() for q in NAMES], 1)
    malo |= Cf < 0.3
    malo |= (ocl[:, None] > 0.2) & (Cf < 0.6)
    for j in range(NK):                                   # saltos respecto a la mediana local
        mx = pd.Series(np.where(malo[:, j], np.nan, X[:, j])).rolling(5, center=True, min_periods=2).median().to_numpy()
        my = pd.Series(np.where(malo[:, j], np.nan, Y[:, j])).rolling(5, center=True, min_periods=2).median().to_numpy()
        r = np.hypot(X[:, j] - mx, Y[:, j] - my)
        mad = np.nanmedian(np.abs(r - np.nanmedian(r))) if np.isfinite(r).any() else 0
        malo[:, j] |= r > max(0.15*sc, 5*1.4826*mad)
    for p, q in HUESOS:                                   # huesos más largos de lo posible
        L = np.hypot(X[:, p] - X[:, q], Y[:, p] - Y[:, q]); ok = ~(malo[:, p] | malo[:, q])
        if ok.sum() >= 5:
            Lmax = np.nanpercentile(L[ok], 90); malo[:, q] |= L > 1.2*Lmax
    resumen = {NAMES[j]: int(malo[:, j].sum()) for j in range(NK) if malo[:, j].any()}
    for d in (df, dfe):
        for j, q in enumerate(NAMES):
            for c in 'xy':
                s = d[f'{q}_{c}'].to_numpy(float).copy(); s[malo[:, j]] = np.nan
                d[f'{q}_{c}'] = pd.Series(s).interpolate(limit=lim, limit_area='inside').to_numpy()
            cc = d[f'{q}_c'].to_numpy(float).copy()
            relleno = malo[:, j] & np.isfinite(d[f'{q}_x'].to_numpy())
            cc[relleno] = 0.45; cc[malo[:, j] & ~relleno] = 0.0; d[f'{q}_c'] = cc
    return dict(puntos_corregidos=resumen, fotogramas_tapados=int((ocl > 0.2).sum()))

# ---------- 4. estabilización
def movimiento_camara(video, frames, df, out):
    os.makedirs(out, exist_ok=True); p = os.path.join(out, 'camara.npz')
    if os.path.exists(p):
        d = np.load(p); c = dict(zip(d['f'].tolist(), d['T']))
        if all(f in c for f in frames): return c      # si cambia la salida puede faltar algún fotograma
    prev = None; acum = np.eye(3); T = {}
    kp = df.set_index('frame')
    for n_, (i, img) in enumerate(leer(video, frames)):
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY); H, W = g.shape
        mask = np.full_like(g, 255)
        e = 0.5 if min(H, W) >= 1000 else 1.0     # flujo óptico a media resolución en vídeos de 1080p o más (4 veces menos píxeles)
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


# ---------- 4b. escala con el atleta de pie (antes o después del lanzamiento)
def escala_de_pie(video, lan, ini, fin, ref, df, fps, altura, out, rapido):
    """Mide ojos–tobillos con el atleta quieto y erguido fuera del lanzamiento y la pasa a la escala del
    fotograma de salida (corrige el zoom o el movimiento de la cámara entre medias)."""
    import seguimiento as sg
    cand = []
    for f in sorted(lan):
        if ini - 3*fps <= f < ini or fin < f <= fin + 3*fps:
            _, k, c = lan[f]
            if min(c[11], c[12], c[13], c[14], c[15], c[16]) < .5 or max(c[1], c[2], c[3], c[4]) < .5: continue
            kr, kl = sg._ang(k[12], k[14], k[16]), sg._ang(k[11], k[13], k[15])
            sh, hp = (k[5]+k[6])/2, (k[11]+k[12])/2
            lean = abs(np.degrees(np.arctan2(sh[0]-hp[0], hp[1]-sh[1])))
            if kr > 168 and kl > 168 and lean < 8: cand.append((abs(f - ini) if f < ini else abs(f - fin), f))
    cand = [f for _, f in sorted(cand)[:5]]
    if len(cand) < 2: return None
    m = modelo('yolo26m-pose.pt' if rapido else 'yolo26l-pose.pt'); med = []
    imgs = dict(leer(video, cand))
    for f in cand:
        x0, y0, x1, y1 = lan[f][0]; w, h = x1-x0, y1-y0; img = imgs[f]; H, W = img.shape[:2]
        X0, X1 = int(max(0, x0-.4*w)), int(min(W, x1+.4*w)); Y0, Y1 = int(max(0, y0-.25*h)), int(min(H, y1+.15*h))
        r = sg.mejor_coincidencia([(d[0] + [X0, Y0, X0, Y0], d[1] + [X0, Y0], d[2]) for d in sg.todas(m(img[Y0:Y1, X0:X1], imgsz=416, verbose=False)[0])], lan[f][0])
        if r is None: continue
        k, c = r[1], r[2]
        ojos = [k[j, 1] for j in (1, 2) if c[j] > .5]; orejas = [k[j, 1] for j in (3, 4) if c[j] > .5]
        tob = [k[j, 1] for j in (15, 16) if c[j] > .5]
        if not tob or not (ojos or orejas): continue
        cab = np.mean(ojos) if ojos else np.mean(orejas) + 0.005*altura   # orejas ~0,5 cm por debajo de los ojos
        med.append((f, max(tob) - cab))
    if len(med) < 2: return None
    # cámara: cadena continua desde esos fotogramas hasta la salida
    fs = [f for f, _ in med]; rango = list(range(min(fs + [ref]), max(fs + [ref]) + 1))
    T = movimiento_camara(video, rango, df, os.path.join(out, '_pie'))
    vals = []
    for f, d in med:
        M = T[ref] @ np.linalg.inv(T[f]); s = np.sqrt(abs(np.linalg.det(M[:2, :2])))
        vals.append(d*s/((0.936 - 0.039)*altura))
    return dict(px_por_m=float(np.median(vals)), fotogramas=fs, dispersion=float(np.ptp(vals)/np.median(vals)))

# ---------- 5. peso en vuelo
def detectar_peso(video, a, b, out, paso=1, cajas=None):
    """YOLO26m (clase 32) en los fotogramas a..b. Con las cajas del atleta busca solo en un recorte amplio a su
    alrededor (de 1,6 alturas por encima de la cabeza a las rodillas y 2,6 alturas a cada lado), con al menos la
    misma resolución que en la imagen entera: ~3 veces menos píxeles. Lo ya buscado en otra llamada se reutiliza."""
    import glob
    p = os.path.join(out, f'balones_{a}_{b}_{paso}.csv')
    if os.path.exists(p): return pd.read_csv(p)
    hechos = {}
    for q in glob.glob(os.path.join(out, 'balones_*.csv')):
        d = pd.read_csv(q)
        for f, g in d.groupby('frame'): hechos[int(f)] = g
        hechos.update({int(f): hechos.get(int(f), d.iloc[0:0]) for f in str_frames(q)})
    m = None; rows = []; nuevos = []
    pedir = [i for i in range(a, b+1, paso) if i not in hechos]
    for i, img in (leer(video, pedir) if pedir else []):
        if m is None: m = modelo('yolo26m.pt')
        H, W = img.shape[:2]; X0 = Y0 = 0; sub = img; isz = 960
        if cajas:
            c = cajas[min(cajas, key=lambda f: abs(f - i))]
            x0, y0, x1, y1 = c; h = y1 - y0; cx = (x0 + x1)/2
            X0, X1 = int(max(0, cx - 2.6*h)), int(min(W, cx + 2.6*h)); Y0, Y1 = int(max(0, y0 - 1.6*h)), int(min(H, y0 + 0.8*h))
            if X1 - X0 > 64 and Y1 - Y0 > 64:
                sub = img[Y0:Y1, X0:X1]
                isz = int(min(960, max(480, np.ceil(max(sub.shape[:2])*960/max(H, W)/32)*32)))
            else: X0 = Y0 = 0
        d = m(sub, imgsz=isz, conf=0.05, classes=[32], verbose=False)[0]
        for bb, cf in zip(d.boxes.xyxy.cpu().numpy(), d.boxes.conf.cpu().numpy()):
            rows.append([i, (bb[0]+bb[2])/2 + X0, (bb[1]+bb[3])/2 + Y0, ((bb[2]-bb[0])+(bb[3]-bb[1]))/4, float(cf)])
        nuevos.append(i)
    df = pd.DataFrame(rows, columns=['frame', 'x', 'y', 'r', 'conf'])
    viejos = [hechos[i] for i in range(a, b+1, paso) if i in hechos and len(hechos[i])]
    if viejos: df = pd.concat([df] + viejos, ignore_index=True).sort_values('frame').reset_index(drop=True)
    df.to_csv(p, index=False)
    with open(p + '.fotogramas', 'w') as fh: fh.write(','.join(str(i) for i in range(a, b+1, paso)))
    return df

def str_frames(q):
    try: return [int(x) for x in open(q + '.fotogramas').read().split(',') if x]
    except Exception: return []

def trayectoria(balls, T, ref, fps, sc_aprox):
    if balls.empty: return None
    b = balls[balls.conf >= 0.12].copy()
    if b.empty: return None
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
def puntos_suelo(dfe):
    """Con puntos del pie (RTMPose), el punto que toca el suelo es el más bajo de punta, talón y tobillo.
    Más preciso que el tobillo para apoyos y despegues (el tobillo sube antes que la punta)."""
    d = dfe.copy()
    for s in 'rl':
        if f'{s}toe_c' in d and (d[f'{s}toe_c'] > .4).mean() > .6:
            cand = [(f'{s}toe', .4), (f'{s}heel', .4), (f'{s}ank', .3)]
            ys = np.stack([np.where(d[f'{n}_c'] > c, d[f'{n}_y'], np.nan) for n, c in cand], 1)
            xs = np.stack([np.where(d[f'{n}_c'] > c, d[f'{n}_x'], np.nan) for n, c in cand], 1)
            ok = np.isfinite(ys).any(1); i = np.where(ok, np.nanargmax(np.where(np.isfinite(ys), ys, -1e9), 1), 0)
            d[f'{s}ank_x'] = np.where(ok, xs[np.arange(len(d)), i], d[f'{s}ank_x'])
            d[f'{s}ank_y'] = np.where(ok, ys[np.arange(len(d)), i], d[f'{s}ank_y'])
    return d

def eventos(dfe, fps, sc, rel):
    """Apoyos por pie con velocidad del punto de apoyo (coordenadas estabilizadas)."""
    dfe = puntos_suelo(dfe)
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
    # 5 lanzamientos a 30 fps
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
    nombres = [('loff', 'L-off'), ('ron', 'R-on'), ('lon', 'Fuerza' if ev.get('tipo') == 'parado' else 'L-on'), ('suelta', 'Salida')]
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
        for j in range(5, NK):
            if cf[j] > .3: cv2.circle(im, tuple(map(int, xy[j])), lw+1, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.imwrite(os.path.join(d, f'p_{f:04d}.jpg'), im, [cv2.IMWRITE_JPEG_QUALITY, 90])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('video'); ap.add_argument('out'); ap.add_argument('--altura', type=float, required=True)
    ap.add_argument('--fps-real', type=float); ap.add_argument('--marca', type=float); ap.add_argument('--contenedor', type=float)
    ap.add_argument('--ron', type=int); ap.add_argument('--lon', type=int); ap.add_argument('--suelta', type=int); ap.add_argument('--loff', type=int)
    ap.add_argument('--centro', type=int, help='fotograma aproximado de la salida, si no se encuentra solo')
    ap.add_argument('--rapido', action='store_true')
    ap.add_argument('--motor', choices=['rtm', 'yolo'], default='rtm', help='rtm: RTMPose-x con talón y punta del pie (por defecto si está); yolo: YOLO26l')
    ap.add_argument('--envergadura', type=float, help='envergadura del atleta en m')
    ap.add_argument('--sexo', choices=['H', 'M'], default='H'); ap.add_argument('--nivel', choices=['iniciacion', 'desarrollo', 'nacional', 'elite'])
    ap.add_argument('--peso', type=float, help='peso corporal del atleta en kg')
    ap.add_argument('--tipo', choices=['giro', 'medio', 'parado'], default='giro', help='giro completo, medio giro o de parado (posición de fuerza)')
    ap.add_argument('--calibracion', help='pares estimación:real de lanzamientos anteriores (misma cámara/sitio si se puede)')
    ap.add_argument('--circulo', help='F:x1,y1,x2,y2 extremos del diámetro largo del círculo en el fotograma F (escala más fiable)')
    ap.add_argument('--balon-manual', help='JSON [[frame, x, y], ...] con el peso marcado a mano en píxeles de cada imagen')
    ap.add_argument('--fps-analisis', type=float, default=120, help='como mucho, estas imágenes por segundo real en la pasada fina')
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); t0 = time.time()
    cap = cv2.VideoCapture(a.video); fps_file = cap.get(cv2.CAP_PROP_FPS) or 30.0
    nfr = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); W = int(cap.get(3)); H = int(cap.get(4)); cap.release()
    fps = a.fps_real or fps_file
    log(f'Vídeo: {W}x{H}, {nfr} fotogramas, {fps_file:.1f} fps de archivo, {fps:.1f} fps reales')
    lan, npistas = pasada_rapida(a.video, nfr, fps, a.out)
    ini, fin, rel0, buscar = ventana(lan, fps, nfr, a.centro)
    log(f'Pasada rápida: {npistas} personas seguidas; lanzador elegido por su movimiento. Ventana {ini}–{fin} (salida aprox. {rel0})')
    motor = a.motor
    if motor == 'rtm':
        try:
            from rtm import RTM; RTM(CACHE)
        except Exception as e:
            log(f'RTMPose no disponible ({type(e).__name__}): se usa YOLO26 (sin puntos del pie)'); motor = 'yolo'
    df = pasada_fina(a.video, ini, fin, a.out, a.rapido, max(1, round(fps/a.fps_analisis)), lan, motor)
    df, cambios = arreglar_lados(df.copy())
    log(f'Pasada fina: {len(df)} fotogramas; {cambios} cambios izquierda/derecha corregidos')
    frames = df.frame.astype(int).tolist()
    # escala aproximada para el seguimiento (muslo ~0,245·H)
    th = np.hypot(df.rhip_x-df.rkn_x, df.rhip_y-df.rkn_y); sc0 = float(np.nanpercentile(th, 90)/(0.245*a.altura))
    # salida aproximada en la pasada fina: muñeca derecha por encima de la cabeza con el codo estirado
    # (en el giro el peso va en el cuello: el codo está doblado). Probado en 5 vídeos.
    def puntuacion_brazo(df):
        P_ = lambda n: df[[f'{n}_x', f'{n}_y']].to_numpy(float)
        v1, v2 = P_('rsh') - P_('rel'), P_('rwr') - P_('rel')
        codo = np.degrees(np.arccos(np.clip((v1*v2).sum(1)/(np.linalg.norm(v1, axis=1)*np.linalg.norm(v2, axis=1) + 1e-9), -1, 1)))
        tronco = np.linalg.norm((P_('lsh') + P_('rsh'))/2 - (P_('lhip') + P_('rhip'))/2, axis=1) + 1e-6
        cab = np.fmin(df.nose_y.to_numpy(), np.fmin(df.lsh_y, df.rsh_y).to_numpy())
        v = np.clip((cab - df.rwr_y.to_numpy())/(0.25*tronco) + .5, 0, 1.5)*np.clip((codo - 110)/50, 0, 1)
        v[(df.rwr_c.to_numpy() < .3)] = 0
        return np.nan_to_num(v)
    v = puntuacion_brazo(df)
    frs_ = df.frame.to_numpy(); v[(frs_ < buscar[0]) | (frs_ > buscar[1])] = 0
    v = np.nan_to_num(v)
    if v.max() > 0:
        i_ = int(np.argmax(v))
        while i_ > 0 and v[i_-1] > .6*v[i_]: i_ -= 1
    else: i_ = int(np.argmin(np.abs(frs_ - (rel0 or frs_[len(frs_)//2]))))
    rel_aprox = a.suelta or int(frs_[i_])
    bp = max(1, round(fps/60))
    # cámara para toda la ventana (también sirve para buscar el peso en todo el tramo)
    todos = sorted(set(frames) | set(range(ini, fin+1, bp)))
    # cajas del atleta para buscar el peso solo a su alrededor (pasada fina; fuera de ella, la rápida)
    cajas_peso = {int(f): tuple(b) for f, (b, _, _) in lan.items()} if lan else {}
    _kx = df[[f'{n}_x' for n in NAMES[:17]]].to_numpy(); _ky = df[[f'{n}_y' for n in NAMES[:17]]].to_numpy()
    for j_, f_ in enumerate(df.frame.astype(int)):
        if np.isfinite(_kx[j_]).sum() >= 5:
            y0_, y1_ = np.nanmin(_ky[j_]), np.nanmax(_ky[j_]); h_ = y1_ - y0_
            cajas_peso[f_] = (np.nanmin(_kx[j_]), y0_ - .12*h_, np.nanmax(_kx[j_]), y1_)
    T = movimiento_camara(a.video, todos, df, a.out)
    if not a.suelta:
        # el brazo estirado arriba también aparece en el giro (o al confundir brazos): buscar el peso volando en
        # todo el tramo (a ~30 imágenes/s) y quedarse con la extensión del brazo justo antes de que aparezca
        import peso_movimiento as pm
        gb0, gb1, gp = buscar[0], min(fin, buscar[1] + int(.5*fps)), max(1, round(fps/30))
        gruesa = detectar_peso(a.video, gb0, gb1, a.out, gp, cajas_peso)
        ref0 = min(T, key=lambda f: abs(f - rel_aprox))
        yc0 = [(int(r.frame), *a_referencia(r.x, r.y, T[int(r.frame)], T[ref0]), float(r.conf)) for r in gruesa.itertuples() if int(r.frame) in T]
        dfe0 = {int(f): a_referencia(x, y, T[int(f)], T[ref0]) for f, x, y in zip(df.frame, df.rwr_x, df.rwr_y) if int(f) in T and np.isfinite(x)}
        vy0 = pm.vuelo_yolo(yc0, dfe0, gb0, sc0, fps, 0.) if len(yc0) >= 3 else None
        if not vy0:      # cadena de detecciones que cae como un objeto lanzado
            ch0 = trayectoria(gruesa[gruesa.frame.isin(list(T))], T, ref0, fps, sc0)
            if ch0 is not None and vuelo_creible(ch0, sc0, fps): vy0 = ch0
        if vy0:
            f_vuelo = min(p[0] for p in vy0)
            # ¿qué mano lanza? Si el vídeo está en espejo (o el modelo confunde los lados en todo el vídeo), la
            # trayectoria del peso sale de la muñeca "izquierda": se intercambian izquierda y derecha
            c0 = np.array([p[:3] for p in vy0], float); tb_ = c0[:, 0]
            pxx = np.polyfit(tb_, c0[:, 1], 1); pyy = np.polyfit(tb_, c0[:, 2], 2)
            dd = {'r': [], 'l': []}
            for f_ in range(int(f_vuelo - .2*fps), int(f_vuelo)):
                fila = df[df.frame == f_]
                if not len(fila) or f_ not in T: continue
                for s_ in 'rl':
                    x_, y_ = a_referencia(fila[f'{s_}wr_x'].iloc[0], fila[f'{s_}wr_y'].iloc[0], T[f_], T[ref0])
                    dd[s_].append(np.hypot(x_ - np.polyval(pxx, f_), y_ - np.polyval(pyy, f_)))
            if dd['r'] and np.nanmedian(dd['l']) < .6*np.nanmedian(dd['r']):
                for p_, q_ in [('lsh','rsh'),('lel','rel'),('lwr','rwr'),('lhip','rhip'),('lkn','rkn'),('lank','rank'),('leye','reye'),('lear','rear')]:
                    for c_ in 'xyc':
                        df[f'{p_}_{c_}'], df[f'{q_}_{c_}'] = df[f'{q_}_{c_}'].copy(), df[f'{p_}_{c_}'].copy()
                v = puntuacion_brazo(df); v[(frs_ < buscar[0]) | (frs_ > buscar[1])] = 0
                log('La mano que lanza sale como "izquierda" (vídeo en espejo o lados confundidos): se intercambian lados')
            ok_ = (frs_ >= f_vuelo - .35*fps) & (frs_ <= f_vuelo)
            if (v*ok_).max() > 0: rel_aprox = int(frs_[int(np.argmax(v*ok_))])
            else: rel_aprox = int(f_vuelo - max(1, round(.07*fps)))
            log(f'Peso visto volando desde el fotograma {f_vuelo}: salida aprox. {rel_aprox}')
    b0, b1 = max(ini, rel_aprox - int(0.1*fps)), min(fin, rel_aprox + int(0.5*fps))
    balls = detectar_peso(a.video, b0, b1, a.out, bp, cajas_peso)
    mov = max(np.hypot(*(T[f][:2, 2] - T[todos[0]][:2, 2])) for f in todos)
    log(f'Movimiento de cámara máximo: {mov:.0f} px' + (' (cámara fija)' if mov < 5 else ' (corrigiendo)'))
    ref = rel_aprox if rel_aprox in T else frames[-1]
    # coordenadas estabilizadas (referencia = salida)
    dfe = df.copy()
    for n in NAMES:
        xy = np.array([a_referencia(x, y, T[int(f)], T[ref]) for f, x, y in zip(df.frame, df[f'{n}_x'], df[f'{n}_y'])])
        dfe[f'{n}_x'], dfe[f'{n}_y'] = xy[:, 0], xy[:, 1]
    # después de la salida el atleta puede salir del encuadre (la cámara sigue al peso): cortar en el primer salto
    hipx = ((dfe.lhip_x + dfe.rhip_x)/2).to_numpy(); hipy = ((dfe.lhip_y + dfe.rhip_y)/2).to_numpy()
    salto = np.r_[0, np.hypot(np.diff(hipx), np.diff(hipy))]/np.maximum(np.r_[1, np.diff(df.frame.to_numpy())], 1)
    tras = np.where((df.frame.to_numpy() > rel_aprox) & (salto > 0.35*sc0*30/fps))[0]
    if len(tras):
        df = df.iloc[:tras[0]].reset_index(drop=True); dfe = dfe.iloc[:tras[0]].reset_index(drop=True)
        log(f'Seguimiento cortado en el fotograma {int(df.frame.iloc[-1])} (el atleta sale del encuadre o se cruza alguien)')
    limpieza = limpiar(df, dfe, sc0, fps)
    th = np.hypot(dfe.rhip_x-dfe.rkn_x, dfe.rhip_y-dfe.rkn_y); sc0 = float(np.nanpercentile(th, 85)/(0.245*a.altura))
    log(f'Limpieza: {sum(limpieza["puntos_corregidos"].values())} puntos corregidos; {limpieza["fotogramas_tapados"]} fotogramas con alguien delante')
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
    if ch is not None and not a.balon_manual and len(balls):
        # radio aparente de cada punto (sirve para corregir la perspectiva si el peso se acerca o se aleja)
        con_r = []
        for f_, X_, Y_ in ch:
            c_ = balls[balls.frame == int(f_)]; best = None
            for r_ in c_.itertuples():
                x_, y_ = a_referencia(r_.x, r_.y, T[int(f_)], T[ref]); d_ = np.hypot(x_ - X_, y_ - Y_)
                if best is None or d_ < best[0]:
                    M_ = T[ref] @ np.linalg.inv(T[int(f_)]); best = (d_, r_.r*np.sqrt(abs(np.linalg.det(M_[:2, :2]))))
            con_r.append((f_, X_, Y_, best[1] if best and best[0] < 6 else float('nan')))
        ch = con_r
    log(f'Peso en vuelo: {0 if ch is None else len(ch)} puntos')
    pie = escala_de_pie(a.video, lan, ini, fin, ref, df, fps, a.altura, a.out, a.rapido)
    log('Escala de pie: ' + (f"{pie['px_por_m']:.1f} px/m en {len(pie['fotogramas'])} fotogramas" if pie else 'no hay fotogramas de pie fuera del lanzamiento'))
    circ = None
    if a.circulo:   # F:x1,y1,x2,y2 = extremos del diámetro largo del círculo (2,135 m) en el fotograma F
        fc, xy = a.circulo.split(':'); x1, y1, x2, y2 = map(float, xy.split(',')); fc = int(fc)
        if fc not in T: T.update(movimiento_camara(a.video, list(range(min(fc, ref), max(fc, ref)+1)), df, os.path.join(a.out, '_circ')))
        p1, p2 = a_referencia(x1, y1, T[fc], T[ref]), a_referencia(x2, y2, T[fc], T[ref])
        circ = float(np.hypot(p1[0]-p2[0], p1[1]-p2[1])/2.135)
    df.insert(1, 't', df.frame/fps); dfe.insert(1, 't', dfe.frame/fps)
    est = os.path.join(a.out, 'estab'); os.makedirs(est, exist_ok=True)
    df.to_csv(os.path.join(a.out, 'kp.csv'), index=False)       # para dibujar (píxeles de cada imagen)
    dfe.to_csv(os.path.join(est, 'kp.csv'), index=False)         # para medir (sin movimiento de cámara)
    json.dump(dict(video=a.video, fps_archivo=fps_file, fps_real=fps, ancho=W, alto=H, fotogramas=nfr,
                   ventana=[ini, fin], referencia=ref, camara_px=float(mov), limpieza=limpieza,
                   escala_de_pie=pie, circulo_px_m=circ),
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
    m0 = json.load(open(os.path.join(a.out, 'medidas.json'))); rel = m0['salida']['fotograma_salida']
    # escala del peso por la gravedad: con >= 6 puntos limpios, g ajustada (ya corregida la perspectiva) dice a qué
    # escala está el peso. Se combina con la del cuerpo (más peso cuantos más puntos). En un caso real corrige un 8 %
    # que también se veía en la altura de salida.
    s0 = m0['salida']; sc_c = m0['escala']['px_por_m']; g0 = s0.get('g_estimada')
    if g0 and s0.get('puntos_usados', 0) >= 6 and s0.get('residuo_m', 1) < .03 and .8 < g0/9.81 < 1.25:
        w = .7*min(1., (s0['puntos_usados'] - 5)/5)
        sc_final = float(np.exp((1 - w)*np.log(sc_c) + w*np.log(sc_c*g0/9.81)))
        cmd += ['--escala', f'{sc_final:.3f}']
        log(f'Escala: cuerpo {sc_c:.1f} px/m, gravedad del peso {sc_c*g0/9.81:.1f} → {sc_final:.1f} px/m')
    ev = eventos(dfe, fps, sc0, rel)
    if a.tipo == 'giro' and not (a.ron and a.lon) and not (ev['ron'] < ev['lon'] < rel and ev['lon'] - ev['ron'] < 0.6*fps and rel - ev['lon'] < 0.6*fps):
        # no se han distinguido los apoyos: valores de partida para corregirlos con --ron y --lon
        lon_ = rel - round(0.2*fps); ron_ = lon_ - round(0.25*fps)
        ev = dict(loff=ron_ - round(0.05*fps), ron=ron_, lon=lon_, suelta=int(rel), dudoso=True)
    if a.ron: ev['ron'] = a.ron
    if a.lon: ev['lon'] = a.lon
    if a.loff: ev['loff'] = a.loff
    ev['vuelo_s'] = None if (ev['loff'] is None or ev['ron'] is None) else round((ev['ron'] - ev['loff'])/fps, 3)
    # avance del pie izquierdo en la imagen: ~1,5 m si la toma es lateral, mucho menos si es en diagonal
    if ev['loff'] is not None:
        j = [int(np.argmin(np.abs(dfe.frame.to_numpy() - ev[k]))) for k in ('loff', 'lon')]
        ev['avance_izq_m'] = round(float(abs(dfe.lank_x.iloc[j[1]] - dfe.lank_x.iloc[j[0]])/sc0), 2)
    if a.tipo == 'giro' and ev.get('avance_izq_m', 9) < 1.1 and not a.suelta and rel != rel_aprox:
        # toma en diagonal o de espaldas: la trayectoria del peso no sirve para fijar la salida; vale la del brazo
        rel = rel_aprox; ev2 = eventos(dfe, fps, sc0, rel)
        if ev2['ron'] < ev2['lon'] < rel: ev.update({k: ev2[k] for k in ('loff', 'ron', 'lon')})
        ev['suelta'] = int(rel)
        if ev['loff'] is not None: ev['vuelo_s'] = round((ev['ron'] - ev['loff'])/fps, 3)
    # señales de que los apoyos no son de fiar (piernas confundidas, poca luz, gente delante)
    if not (a.ron and a.lon) and a.tipo == 'giro' and (cambios >= max(8, 0.1*len(df)) or (ev.get('vuelo_s') or 0) < -0.1
            or ev.get('avance_izq_m', 9) < .5): ev['dudoso'] = True
    ev['tipo'] = a.tipo
    if a.tipo == 'medio':
        # medio giro: el derecho ya está en el centro (pivota) y solo viaja el izquierdo: no hay R-on ni vuelo
        ev['ron'] = None; ev['vuelo_s'] = None; ev.pop('dudoso', None)
        if a.ron: ev['ron'] = a.ron
        if ev['loff'] is not None and ev['loff'] < ev['lon']: ev['t_Loff_Lon'] = round((ev['lon'] - ev['loff'])/fps, 3)
    elif a.tipo == 'parado':
        # de parado: sin cambios de apoyo. "Posición de fuerza" = cadera más baja en los 0,7 s antes de soltar
        hy = ((dfe.lhip_y + dfe.rhip_y)/2).to_numpy(); fr_ = dfe.frame.to_numpy()
        ok_ = (fr_ >= rel - .7*fps) & (fr_ < rel)
        pf = int(fr_[ok_][int(np.nanargmax(hy[ok_]))]) if ok_.any() else rel - round(.3*fps)
        ev = dict(loff=None, ron=None, lon=a.lon or pf, suelta=int(rel), vuelo_s=None, tipo='parado')
    ev['cambios_lado'] = cambios
    ev['manual'] = bool(a.ron and a.lon)      # apoyos revisados a mano: se dan por buenos
    json.dump(ev, open(os.path.join(a.out, 'eventos.json'), 'w'))
    cmd = [c for c in cmd if c != '--solo-json']
    cmd += (['--ron', str(ev['ron'])] if ev.get('ron') else []) + ['--lon', str(ev['lon']), '--suelta', str(rel)]
    if a.marca: cmd += ['--marca', str(a.marca)]
    if a.contenedor is not None: cmd += ['--contenedor', str(a.contenedor)]
    cal = a.calibracion
    if not cal:     # pares guardados de lanzamientos anteriores del usuario
        try: cal = ','.join(json.load(open(os.path.join(AQUI, '..', 'references', 'casos_prueba.json')))['calibracion_actual']['pares'])
        except Exception: cal = None
    if cal: cmd += ['--calibracion', cal]
    if a.envergadura: cmd += ['--envergadura', str(a.envergadura)]
    if a.peso: cmd += ['--peso', str(a.peso)]
    r = subprocess.run(cmd, check=True, capture_output=True, text=True)
    hoja_eventos(a.out, ev, fps, df)
    # spec base para anotar.py
    paso = max(1, round(fps/30))
    fin_ = int(df.frame.max())
    if a.tipo == 'parado':
        fases = [('Preparación', max(int(df.frame.min()), ev['lon'] - 12*paso)),
                 ('Carga hacia atrás', ev['lon'] - 5*paso),
                 ('Posición de fuerza (más baja)', ev['lon']),
                 ('Empuje de piernas', (ev['lon'] + rel)//2),
                 ('Bloqueo izquierdo', rel - 2*paso),
                 ('Salida del peso', rel),
                 ('Recuperación', min(rel + 5*paso, fin_))]
        panel = [2, 3, 4, 5]
    elif a.tipo == 'medio':
        lo = ev['loff'] or ev['lon'] - 8*paso
        fases = [('Posición inicial en el centro', lo - 8*paso),
                 ('Despega el izquierdo: pivote sobre el derecho', lo),
                 ('Giro: la izquierda va al contenedor', (lo + ev['lon'])//2),
                 ('Posición de fuerza (apoya el izquierdo)', ev['lon']),
                 ('Empuje', (ev['lon'] + rel)//2),
                 ('Salida del peso', rel),
                 ('Recuperación', min(rel + 5*paso, fin_))]
        panel = [1, 2, 3, 5]
    else:
        fases = [('Giro sobre el pie izquierdo', ev['loff'] - 6*paso if ev['loff'] else ev['ron'] - 10*paso),
                 ('Salida hacia el centro (despega el izquierdo)', ev['loff'] or ev['ron'] - 3*paso),
                 ('Apoyo del pie derecho en el centro', ev['ron']),
                 ('Transición: llega el izquierdo', (ev['ron'] + ev['lon'])//2),
                 ('Posición de fuerza (apoya el izquierdo)', ev['lon']),
                 ('Empuje', (ev['lon'] + rel)//2),
                 ('Salida del peso', rel),
                 ('Recuperación', min(rel + 5*paso, fin_))]
        panel = [2, 3, 4, 6]
    disp = set(df.frame.astype(int))
    imgs = []
    for tit, f in fases:
        f = min(disp, key=lambda x: abs(x - f))
        imgs.append(dict(frame=int(f), titulo=tit, estado='neutro', haces='', mejorar='', bien='', corto='',
                         marcas=[{"tipo": "angulo", "puntos": ["rhip", "rkn", "rank"], "texto": "rodilla der."}]))
    spec = dict(dirs=[os.path.abspath(a.out)], fps=fps, imagenes=imgs,
                panel=[imgs[i]['frame'] for i in panel])
    json.dump(spec, open(os.path.join(a.out, 'spec_base.json'), 'w'), indent=1, ensure_ascii=False)
    # sin toma lateral (o con eventos inventados) la velocidad y el ángulo salen falseados: no se da distancia
    lim = dict(giro=1.1, medio=0.7).get(a.tipo)
    # (los apoyos dudosos no invalidan la salida: sale del vuelo del peso, no de las piernas)
    no_lat = lim is not None and ev.get('avance_izq_m', 9) < lim and not ev.get('cambios_lado', 0) >= max(8, 0.1*len(df))
    try:
        mp_ = os.path.join(a.out, 'medidas.json'); M_ = json.load(open(mp_)); s_ = M_.get('salida') or {}
        raro = not (15 <= (s_.get('angulo') or 0) <= 50 and 1.4 <= (s_.get('altura') or 0) <= 2.7 and 6 <= (s_.get('v') or 0) <= 16)
        if no_lat or raro:
            c_ = M_.get('caida') or {}
            M_['caida'] = dict(valida=False, marca_real=c_.get('marca_real'), motivo=('toma no lateral'
                               if no_lat else 'salida fuera de lo normal (ángulo o altura)') +
                               ': no se da velocidad, ángulo ni distancia; los tiempos de fase sí valen.')
            M_.pop('y_si', None); M_['salida']['no_fiable'] = True
            json.dump(M_, open(mp_, 'w'), indent=1, ensure_ascii=False, default=float)
            tj = os.path.join(a.out, 'trayectoria.jpg')
            if os.path.exists(tj): os.remove(tj)      # llevaba una caída que no vale
            log('Distancia no calculada: ' + M_['caida']['motivo'])
        elif (M_.get('escala') or {}).get('px_por_m', 999) < 100:
            M_['caida']['aviso'] = (f"Atleta pequeño en la imagen ({M_['escala']['px_por_m']*a.altura:.0f} px de alto): la escala puede fallar "
                                    "un 10–15 % y la distancia un 20–30 %. Toma la caída como orientativa.")
            M_['caida']['orientativa'] = True; json.dump(M_, open(mp_, 'w'), indent=1, ensure_ascii=False, default=float)
        elif ev.get('dudoso'): M_['caida']['aviso'] = 'Apoyos dudosos: la salida sale del vuelo del peso, pero revisa la hoja de eventos.'; json.dump(M_, open(mp_, 'w'), indent=1, ensure_ascii=False, default=float)
    except Exception as e: log(f'Comprobación de la toma sin hacer ({type(e).__name__})')
    try:
        import tipo as tp
        json.dump(tp.clasificar(a.out), open(os.path.join(a.out, 'tipo.json'), 'w'), ensure_ascii=False, indent=1)
    except Exception as e: log(f'Tipo de lanzador sin calcular ({type(e).__name__})')
    try:      # comparativa adaptada a nivel y tipo, y metros que ganaría (ideas de la skill de jabalina)
        import referencias as rf, mejoras as mj
        M_, E_, T_ = rf.cargar(a.out); C_ = rf.evaluar(M_, E_, T_, a.sexo, a.nivel)
        json.dump(C_, open(os.path.join(a.out, 'comparativa.json'), 'w'), ensure_ascii=False, indent=1)
        R_ = mj.calcular(M_, C_); json.dump(R_, open(os.path.join(a.out, 'mejoras.json'), 'w'), ensure_ascii=False, indent=1)
        print(f"Comparativa (nivel {C_['nivel']}):")
        for x_ in C_['medidas']:
            if x_['estado'] != 'bien': print(f"  {x_['estado']:8} {x_['medida']}: {x_['valor']}  (ref. {x_['referencia']})")
        mj.imprimir(R_)
    except Exception as e: log(f'Comparativa o metros sin calcular ({type(e).__name__}: {e})')
    log(f'Eventos: {ev}  ·  total {time.time()-t0:.0f} s')
    print(r.stdout)

if __name__ == '__main__':
    main()
