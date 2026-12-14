#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Análisis completo de un lanzamiento de disco en lateral, con un solo comando.

Uso: python analizar.py VIDEO OUT --altura 1.80 [--fps-real 240] [--marca M] [--centro F] [--desde F --hasta F]
                        [--zurdo | --diestro] [--roff F --loff F --ron F --lon F --suelta F]
                        [--apoyo-salida dos|uno|ninguno] [--disco-manual pts.json] [--motor rtm|yolo]

1. Pasada rápida (YOLO26s-pose) para encontrar el lanzamiento y saber si es diestro o zurdo.
2. Pasada fina: RTMPose-x Halpe26 (cuerpo + talón y punta del pie) sobre el recorte del atleta.
3. Corrección izquierda/derecha y del movimiento de cámara.
4. Disco en vuelo: YOLO26m (frisbee/pelota) y, si no, por movimiento con parábola.
5. Eventos: R-off, L-off, R-on, L-on, salida y apoyos en la salida (hoja_eventos.jpg), con su confianza (apoyos.py).
6. medidas.json, series.csv, spec_base.json y tipo de lanzador (tipo.json, con tipo.py).
Todo se guarda en OUT: repetir con eventos corregidos tarda segundos. Los fotogramas son los del vídeo original.
Los zurdos se analizan en espejo: "derecha" significa siempre el lado del brazo que lanza.
"""
import argparse, json, os, sys, time
import cv2, numpy as np, pandas as pd
import base, disco_movimiento as dm, tipo, apoyos
from base import log, leer, modelo, mayor, a_referencia, prog

G = 9.81
PIES = ['ltoe', 'rtoe', 'lheel', 'rheel']
NAMES = base.NAMES + PIES
COLS = [f'{n}_{c}' for n in NAMES for c in 'xyc']
EVS = ('roff', 'loff', 'ron', 'lon', 'suelta')
SEG = {('rhip','rkn'): .245, ('lhip','lkn'): .245, ('rkn','rank'): .246, ('lkn','lank'): .246,
       ('rsh','rel'): .186, ('lsh','lel'): .186, ('rel','rwr'): .146, ('lel','lwr'): .146}

def guardar(o, p): json.dump(o, open(p, 'w', encoding='utf8'), indent=1, ensure_ascii=False, default=float)

# ---------- 1. pasada rápida
def pasada_rapida(video, fps, out, desde, hasta):
    p = os.path.join(out, f'rapida_{desde}_{hasta}.npz')
    if os.path.exists(p): d = np.load(p); return d['f'], d['k'], d['c'], d['b']
    # todas las personas, enlazadas por solape; el lanzador es quien más rápido mueve un brazo estirado, no el más grande
    m = modelo('yolo26s-pose.pt'); pistas = []; hueco = max(1, round(fps/15))*4
    for i, img in leer(video, range(desde, hasta, max(1, round(fps/15)))):
        prog('rapida', i - desde, hasta - desde)
        r = m(img, imgsz=640, verbose=False, conf=.25)[0]
        if r.keypoints is None or not len(r.boxes): continue
        usadas = set()
        for b, k, c in zip(r.boxes.xyxy.cpu().numpy(), r.keypoints.xy.cpu().numpy(), r.keypoints.conf.cpu().numpy()):
            if b[3] - b[1] < .12*img.shape[0]: continue
            mejor = None
            for j, t in enumerate(pistas):
                if j in usadas or i - t[-1][0] > hueco: continue
                q = t[-1][1]; iw, ih = min(b[2], q[2]) - max(b[0], q[0]), min(b[3], q[3]) - max(b[1], q[1])
                if iw <= 0 or ih <= 0: continue
                u = iw*ih/((b[2]-b[0])*(b[3]-b[1]) + (q[2]-q[0])*(q[3]-q[1]) - iw*ih)
                if u > .15 and (mejor is None or u > mejor[0]): mejor = (u, j)
            if mejor: usadas.add(mejor[1]); pistas[mejor[1]].append((i, b, k, c))
            else: usadas.add(len(pistas)); pistas.append([(i, b, k, c)])
    pistas = [t for t in pistas if len(t) >= 5]
    def nota(t):
        f, k, c = np.array([x[0] for x in t]), np.array([x[2] for x in t]), np.array([x[3] for x in t]); alto = np.median([x[1][3] - x[1][1] for x in t])
        return max(velocidad_brazo(f, k, c, fps, l).max() for l in ('der', 'izq'))*min(1, len(t)/12)*alto**.3
    if not pistas: raise SystemExit('No se ve a una persona lanzando (o sale muy pequeña).')
    # si hay cortes de plano se unen las pistas buenas que no coinciden en el tiempo
    pistas.sort(key=nota, reverse=True); eleg = []
    for t in pistas:
        if all(t[-1][0] < e[0][0] or t[0][0] > e[-1][0] for e in eleg): eleg.append(t)
    todo = sorted((x for t in eleg for x in t), key=lambda x: x[0]); F, B, K, C = ([x[j] for x in todo] for j in range(4))
    if len(F) < 5: raise SystemExit('No se ve a una persona lanzando (o sale muy pequeña).')
    F, K, C, B = map(np.array, (F, K, C, B)); np.savez(p, f=F, k=K, c=C, b=B); return F, K, C, B

def velocidad_brazo(F, K, C, fps, lado):
    """Velocidad de la muñeca respecto a la cadera (estaturas/s) con el brazo estirado."""
    w, s, h = (9, 5, 11) if lado == 'izq' else (10, 6, 12)
    H = np.nanmedian(np.linalg.norm((K[:,5] + K[:,6] - K[:,11] - K[:,12])/2, axis=1))/.29
    dt = np.diff(F)/fps; v = np.r_[0, np.linalg.norm(np.diff(K[:,w] - K[:,h], axis=0), axis=1)/dt]/H
    ext = np.linalg.norm(K[:,w] - K[:,s], axis=1)/(.33*H)
    v = v*np.clip((np.maximum(ext, np.r_[ext[0], ext[:-1]]) - .4)/.4, 0, 1)
    v[(C[:,w] < .3) | (np.r_[9, dt] > .25) | (v > 14)] = 0        # huecos, cortes de plano o saltos de persona
    v[np.minimum(C[:,15], C[:,16]) < .3] = 0                      # sin los dos tobillos no es un plano de cuerpo entero
    return v

def picos(F, v, fps):
    """Lanzamientos candidatos: máximos separados al menos 2 s."""
    res, u = [], v.copy()
    while len(res) < 8 and u.max() > .55*v.max() and u.max() > 0:
        j = int(u.argmax()); res.append((int(F[j]), round(float(u[j]), 2))); u[np.abs(F - F[j]) < 2*fps] = 0
    return res

def elegir(F, K, C, fps, lados, cerca):
    """Ordena los candidatos de los brazos indicados. Devuelve [(fotograma, velocidad, lado, grados girados)], el mejor primero.

    El brazo más rápido en la imagen no basta: un balanceo o la frenada tras soltar pueden parecer más rápidos que la salida.
    En un lanzamiento el cuerpo viene girando, y hacia el lado que toca a ese brazo (diestro: antihorario visto desde arriba).
    """
    KK = np.concatenate([K, C[..., None]], 2); res = []
    for l in lados:
        for f, v in picos(F, velocidad_brazo(F, K, C, fps, l)*cerca, fps):
            ev, gr = apoyos.sentido(F, KK, fps, f, False); d = 1 if l == 'der' else -1
            giro = d*gr if d*ev > 0 else 0.               # si gira al revés que su brazo, no cuenta
            res.append((v*(.3 + .7*float(np.clip((giro - 90)/240, 0, 1))), f, v, l, round(giro)))
    return [x[1:] for x in sorted(res, reverse=True)]

# ---------- 2. pasada fina
def pasada_fina(video, a, b, out, paso, motor, caja):
    p = os.path.join(out, f'kp_raw_{motor}_{a}_{b}.csv')
    if os.path.exists(p): return pd.read_csv(p)
    os.makedirs(os.path.join(out, 'esqueleto'), exist_ok=True)
    if motor == 'yolo':
        df = base.pasada_fina(video, a, b, out, False, paso, caja); os.replace(os.path.join(out, 'kp_raw.csv'), p)
        for n in PIES:                                   # sin puntos del pie: se usa el tobillo
            for c in 'xyc': df[f'{n}_{c}'] = df[f'{n[0]}ank_{c}'] if c != 'c' else 0.
        df.to_csv(p, index=False); return df
    from rtm import RTM
    det, pose = modelo('yolo26s-pose.pt'), RTM(base.CACHE); filas = []; altos = [float(caja[3] - caja[1])]*5
    for i, f in leer(video, range(a, b + 1, paso)):
        prog('fina', i - a, b - a)
        H, W = f.shape[:2]; x0, y0, x1, y1 = caja; w, h = x1 - x0, y1 - y0
        X0, X1 = int(max(0, x0 - .5*w)), int(min(W, x1 + .5*w)); Y0, Y1 = int(max(0, y0 - .3*h)), int(min(H, y1 + .2*h))
        r = mayor(det(f[Y0:Y1, X0:X1], imgsz=416, verbose=False, conf=.25)[0], np.array(caja) - [X0, Y0, X0, Y0])
        if r is not None:                                 # solo vale una caja de cuerpo entero: si encoge de golpe, es un trozo
            n_ = r[0] + [X0, Y0, X0, Y0]; altos.append(n_[3] - n_[1]); ref_ = np.median(altos[-25:])
            if n_[3] - n_[1] > .6*ref_: caja = n_
            else: altos.pop()
        xy, c = pose(f, caja)
        filas.append([i] + [float(v) for j in range(21) for v in (*xy[j], c[j])])
        cv2.imwrite(os.path.join(out, 'esqueleto', f'f_{i:04d}.jpg'), f, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if len(filas) < 10: raise SystemExit('No se ha podido seguir al lanzador.')
    df = pd.DataFrame(filas, columns=['frame'] + COLS); df.to_csv(p, index=False); return df

def arreglar_lados(df):
    K, n_ = apoyos.lados(df[COLS].to_numpy().reshape(len(df), len(NAMES), 3)); df = df.copy(); df[COLS] = K.reshape(len(df), -1); return df, n_

def P(df, n, minc=.3):
    xy = df[[f'{n}_x', f'{n}_y']].to_numpy(float).copy(); xy[df[f'{n}_c'].to_numpy() < minc] = np.nan
    return pd.DataFrame(xy).interpolate(limit=3, limit_area='inside').rolling(3, center=True, min_periods=1).median().to_numpy()

def ang(a, b, c):
    u, v = a - b, c - b
    return np.degrees(np.arccos(np.clip((u*v).sum(1)/np.linalg.norm(u, axis=1)/np.linalg.norm(v, axis=1), -1, 1)))

def escala(df, H):
    e = []
    for (p, q), r in SEG.items():
        L = np.linalg.norm(P(df, p, .5) - P(df, q, .5), axis=1)
        if np.isfinite(L).sum() >= 5: e.append(np.nanpercentile(L, 90)/(r*H))
    if not e: raise SystemExit('No se pudo calcular la escala.')
    return float(np.median(e)), float(np.std(e)/np.median(e))

# ---------- 5. eventos
def contactos(df, fps, sc):
    """Altura del punto más bajo de cada pie sobre el suelo local y probabilidad de apoyo (coordenadas estabilizadas)."""
    st = int(np.median(np.diff(df.frame))); n = max(2, round(.2*fps/st)) + 1; con_pies = df.ltoe_c.max() > 0
    J = {k: P(df, k, 0) for k in ['lank', 'rank'] + PIES}; alt, pr = {}, {}
    bajo = {s: np.maximum(J[f'{s}toe'][:,1], J[f'{s}heel'][:,1]) for s in 'lr'}
    g = pd.Series(np.maximum(bajo['l'], bajo['r']))
    suelo = np.minimum(g.rolling(n, min_periods=1).max().to_numpy(), g[::-1].rolling(n, min_periods=1).max().to_numpy()[::-1])
    for s in 'lr':
        q = J[f'{s}toe' if con_pies else f'{s}ank']; v = np.hypot(np.gradient(q[:,0]), np.gradient(q[:,1]))*fps/(sc*st); alt[s] = (suelo - bajo[s])/sc
        pr[s] = apoyos.prob_apoyo(alt[s] - (0 if con_pies else .04), v, np.minimum(df[f'{s}toe_c'], df[f'{s}heel_c']) if con_pies else df[f'{s}ank_c'])
    return alt, pr, suelo

def alcance(v, th, h): return v*np.cos(th)/G*(v*np.sin(th) + np.sqrt((v*np.sin(th))**2 + 2*G*h))

def medir_salida(ch, f, sc, fps, sent, suelo, mano, H, manual):
    """Ajuste solo al principio del vuelo (0,4 s): después el aire curva la trayectoria."""
    c = np.array(ch, float); t0 = c[0,0]; c = c[(c[:,0] - t0)/fps <= .4]
    t = c[:,0]/fps; X = sent*c[:,1]/sc; Y = -c[:,2]/sc; px = np.polyfit(t, X, 1)
    A = np.c_[np.ones_like(t), t]; cy = np.linalg.lstsq(A, Y + G/2*t**2, rcond=None)[0]
    res = float(np.sqrt(np.mean((A@cy - G/2*t**2 - Y)**2))); fs = manual
    if fs is None:                                       # último fotograma con el disco aún en la mano
        fs = int(t0)
        for g in f[(f <= t0) & (f >= t0 - .25*fps)]:
            i = int(np.where(f == g)[0][0]); u = g/fps
            if np.hypot(np.polyval(px, u) - sent*mano[i,0]/sc, cy[0] + cy[1]*u - G/2*u*u + mano[i,1]/sc) < .35: fs = int(g)
    ts = fs/fps; i = int(np.argmin(np.abs(f - fs))); vx = float(px[0]); vy = float(cy[1] - G*ts); v = float(np.hypot(vx, vy)); th = float(np.degrees(np.arctan2(vy, vx)))
    h = float(cy[0] + cy[1]*ts - G/2*ts**2 + suelo[i]/sc); sv = max(.04, 2*res/max(t[-1] - t[0], 1/fps)/max(v, 1)); av = []
    if not 10 < v < 28: av.append('Velocidad fuera de 10–28 m/s: revisa los fps reales y la escala.')
    if not 20 <= th <= 50: av.append('Ángulo fuera de 20–50°: revisa que la toma sea lateral y el disco esté bien seguido.')
    if not .55 <= h/H <= 1.25: av.append('Altura de salida rara: revisa el suelo y la escala.')
    M = [alcance(v*(1 + s*sv), np.radians(th), max(h, .5)) for s in (-1.6, 0, 1.6)]
    return fs, dict(v=round(v, 1), angulo=round(th, 1), altura=round(h, 2), altura_rel=round(h/H, 2), vx=round(vx, 1), vy=round(vy, 1), puntos=len(c), residuo_m=round(res, 3),
                    incert_v_rel=round(sv, 3), alcance_sin_aire_m=round(M[1], 1), intervalo_m=[round(M[0]*.92, 1), round(M[2]*1.10, 1)], trayectoria=c.tolist(), avisos=av)

# ---------- imágenes
def hoja_eventos(out, ev, fps, df):
    from PIL import Image, ImageDraw, ImageFont
    fnt = ImageFont.truetype(os.path.join(base.AQUI, 'fuentes', 'DejaVuSans-Bold.ttf'), 18); fr = df.frame.to_numpy().astype(int); filas = []
    st = max(1, round(fps/30/np.median(np.diff(fr)))); xs, ys = df[[f'{n}_x' for n in NAMES]].to_numpy(), df[[f'{n}_y' for n in NAMES]].to_numpy()
    for k, nom in zip(EVS, ('R-off', 'L-off', 'R-on', 'L-on', 'Salida')):
        if ev.get(k) is None: continue
        j0 = int(np.argmin(np.abs(fr - ev[k]))); fila = Image.new('RGB', (1250, 290))
        for c, d in enumerate((-2, -1, 0, 1, 2)):
            j = j0 + d*st
            if not 0 <= j < len(fr): continue
            im = Image.open(os.path.join(out, 'esqueleto', f'p_{fr[j]:04d}.jpg')); h = np.ptp(ys[j]); cx, cy = (xs[j].min() + xs[j].max())/2, (ys[j].min() + ys[j].max())/2
            im = im.crop((int(cx - .55*h), int(cy - .65*h), int(cx + .55*h), int(cy + .62*h))).resize((250, 290)); dr = ImageDraw.Draw(im)
            dr.text((4, 2), f'{nom} {fr[j]}' if d == 0 else str(fr[j]), font=fnt, fill=(255, 255, 0) if d == 0 else 'white', stroke_width=3, stroke_fill='black'); fila.paste(im, (c*250, 0))
        filas.append(fila)
    S = Image.new('RGB', (1250, 290*len(filas)))
    for i, x in enumerate(filas): S.paste(x, (0, 290*i))
    S.save(os.path.join(out, 'hoja_eventos.jpg'), quality=85)

def dibujar(out, df):
    base.dibujar_esqueletos(out, df)
    if df.ltoe_c.max() <= 0: return
    for r in df.itertuples(index=False):                  # añadir los pies
        p = os.path.join(out, 'esqueleto', f'p_{int(r.frame):04d}.jpg'); im = cv2.imread(p); lw = max(1, round(im.shape[1]/500))
        for s, col in (('l', (255, 190, 0)), ('r', (0, 255, 255))):
            q = [(int(getattr(r, f'{s}{k}_x')), int(getattr(r, f'{s}{k}_y'))) for k in ('ank', 'heel', 'toe')]
            cv2.polylines(im, [np.array(q)], True, col, lw, cv2.LINE_AA)
        cv2.imwrite(p, im, [cv2.IMWRITE_JPEG_QUALITY, 90])

def dibujar_trayectoria(out, sal, ref):
    im = cv2.imread(os.path.join(out, 'esqueleto', f'p_{ref:04d}.jpg'))
    if im is None: return
    pts = [(int(x), int(y)) for _, x, y in sal['trayectoria']]; cv2.polylines(im, [np.array(pts)], False, (255, 0, 255), 2)
    for q in pts: cv2.circle(im, q, 6, (255, 0, 255), 2)
    s = im.shape[1]/1000; tx = f"v {sal['v']} m/s   angulo {sal['angulo']:.0f}   h {sal['altura']} m"
    for c, g in (((0, 0, 0), 5), ((255, 255, 255), 2)): cv2.putText(im, tx, (10, im.shape[0] - 15), 0, s, c, g, cv2.LINE_AA)
    cv2.imwrite(os.path.join(out, 'trayectoria.jpg'), im)

def buscar_disco(a, df, dfe, T, ref, sc, fps, rel, b0, b1, bp, mano, sent):
    """Devuelve ([(fotograma, X, Y)] en coordenadas de referencia o None, origen)."""
    fr = df.frame.astype(int).to_numpy(); p = os.path.join(a.out, f'disco_{b0}_{b1}_{int(base.ESPEJO)}.csv')
    if os.path.exists(p): cand = pd.read_csv(p).to_numpy().tolist()
    else:
        m = modelo('yolo26m.pt'); cand = []
        for f, img in leer(a.video, range(b0, b1 + 1, bp)):
            prog('peso', f - b0, b1 - b0); d = m(img, imgsz=1280, conf=.05, classes=[29, 32], verbose=False)[0].boxes
            cand += [[f, float(q[0]), float(q[1]), float(c)] for q, c in zip(d.xywh, d.conf)]
        pd.DataFrame(cand, columns=['f', 'x', 'y', 'c']).to_csv(p, index=False)
    ce = [(int(f), *a_referencia(x, y, T[int(f)], T[ref]), c) for f, x, y, c in cand if int(f) in T]
    cerca = {int(f): tuple(m_) for f, m_ in zip(fr, mano) if abs(f - rel) <= .15*fps and np.isfinite(m_).all()}
    ch = dm.vuelo_yolo(ce, cerca, rel, sc, fps, sent)
    if ch is not None: return ch, 'YOLO26m'
    i = int(np.argmin(np.abs(fr - rel)))
    if not np.isfinite(mano[i]).all(): return None, None
    X, Y = df[[f'{n}_x' for n in NAMES]].to_numpy(), df[[f'{n}_y' for n in NAMES]].to_numpy(); e = .1*sc
    cajas = {int(f): (X[j].min() - e, Y[j].min() - 2*e, X[j].max() + e, Y[j].max() + e) for j, f in enumerate(fr)}
    imgs = {f: x for f, x in leer(a.video, range(max(b0, rel - 2*bp), b1 + 1, bp)) if f in T}
    return dm.parabola(dm.candidatos(imgs, T, ref, cajas, sc), mano[i], rel, sc, fps, sent), 'movimiento'

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('video'); ap.add_argument('out'); ap.add_argument('--altura', type=float, required=True)
    ap.add_argument('--fps-real', type=float); ap.add_argument('--marca', type=float); ap.add_argument('--fps-analisis', type=float, default=120)
    for k in ('centro', 'desde', 'hasta') + EVS: ap.add_argument(f'--{k}', type=int)
    ap.add_argument('--sexo', choices=['H', 'M'], default='H'); ap.add_argument('--nivel', choices=['iniciacion', 'desarrollo', 'nacional', 'elite'])
    ap.add_argument('--zurdo', action='store_true'); ap.add_argument('--diestro', action='store_true'); ap.add_argument('--disco-manual')
    ap.add_argument('--apoyo-salida', choices=['dos', 'uno', 'ninguno']); ap.add_argument('--motor', choices=['rtm', 'yolo'], default='rtm')
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); t0 = time.time(); H = a.altura
    cap = cv2.VideoCapture(a.video); fa = cap.get(5) or 30.; nfr = int(cap.get(7)); W_, H_ = int(cap.get(3)), int(cap.get(4)); cap.release(); fps = a.fps_real or fa
    log(f'Vídeo {W_}x{H_}, {nfr} fotogramas, {fa:.1f} fps de archivo, {fps:.1f} reales')
    F, K, C, B = pasada_rapida(a.video, fps, a.out, a.desde or 0, a.hasta or nfr)
    cerca = np.abs(F - a.centro) < .4*fps if a.centro is not None else np.ones(len(F), bool)
    lista = elegir(F, K, C, fps, ['izq'] if a.zurdo else ['der'] if a.diestro else ['der', 'izq'], cerca)
    zurdo = a.zurdo or (not a.diestro and bool(lista) and lista[0][2] == 'izq'); rel0 = a.suelta or (lista[0][0] if lista else a.centro)
    if rel0 is None: raise SystemExit('No se encuentra el lanzamiento: usa --centro F.')
    log(f"Posibles lanzamientos (fotograma, velocidad, brazo, grados girados antes): {lista}")
    auto = lista[0][0] if lista else rel0                # mover la salida unos fotogramas no cambia el tramo: se aprovecha la caché
    cen = a.centro or (auto if abs(auto - rel0) < 1.2*fps else rel0)
    ini, fin = max(a.desde or 0, int(cen - 2*fps)), min((a.hasta or nfr) - 1, int(cen + .7*fps))
    caja = B[int(np.argmin(np.abs(F - ini)))].copy()
    df = pasada_fina(a.video, ini, fin, a.out, max(1, round(fps/a.fps_analisis)), a.motor, caja)
    df, cambios = arreglar_lados(df); fr = df.frame.astype(int).to_numpy(); tres = lambda d: (np.stack([d[[f'{n}_x', f'{n}_y']].to_numpy() for n in base.NAMES], 1), np.stack([d[f'{n}_c'].to_numpy() for n in base.NAMES], 1))
    Kf, Cf = tres(df); cr = np.abs(fr - rel0) <= .3*fps; bz = [velocidad_brazo(fr, Kf, Cf, fps, l)*cr for l in ('der', 'izq')]
    evg, gr = apoyos.sentido(fr, df[COLS].to_numpy().reshape(len(df), len(NAMES), 3), fps, rel0, a.motor == 'rtm')
    zauto, zconf, ztxt = apoyos.lanzador(evg, gr, bz[0].max(), bz[1].max()); log(f'Lanzador: {ztxt}; confianza {zconf}')
    if a.zurdo or a.diestro: zconf = 'manual'            # lo que diga el usuario manda
    else: zurdo = zauto
    log('Zurdo: se analiza en espejo' if zurdo else 'Diestro'); base.ESPEJO = bool(zurdo)
    if zurdo:                                            # espejo: x al revés e izquierda por derecha
        o = df.copy()
        for n in NAMES:
            m_ = n if n == 'nose' else {'l': 'r', 'r': 'l'}[n[0]] + n[1:]
            df[f'{n}_x'], df[f'{n}_y'], df[f'{n}_c'] = W_ - o[f'{m_}_x'], o[f'{m_}_y'], o[f'{m_}_c']
    log(f'Pasada fina: {len(df)} fotogramas, {cambios} cambios de lado')
    idx = lambda f: int(np.argmin(np.abs(fr - f)))
    Kf, Cf = tres(df)
    vf = velocidad_brazo(fr, Kf, Cf, fps, 'der'); vf[np.abs(fr - rel0) > .3*fps] = 0
    rel = a.suelta or (int(fr[int(vf.argmax())]) if vf.max() > 0 else rel0); sc, dsc = escala(df, H)
    b0, b1, bp = max(ini, rel - int(.1*fps)), min(nfr - 1, rel + int(.6*fps)), max(1, round(fps/60))
    T = base.movimiento_camara(a.video, sorted(set(fr.tolist()) | set(range(b0, b1 + 1, bp))), df, os.path.join(a.out, 'camara_espejo' if zurdo else 'camara'))
    T0 = T[min(T)]; mov = max(np.hypot(*(M[:2,2] - T0[:2,2])) for M in T.values()); ref = rel if rel in T else int(fr[-1]); dfe = df.copy()
    for n in NAMES:
        q = np.array([a_referencia(x, y, T[f], T[ref]) for f, x, y in zip(fr, df[f'{n}_x'], df[f'{n}_y'])]); dfe[f'{n}_x'], dfe[f'{n}_y'] = q[:,0], q[:,1]
    alt, pie, suelo = contactos(dfe, fps, sc); J = {n: P(dfe, n) for n in NAMES}; hip, sh = (J['lhip'] + J['rhip'])/2, (J['lsh'] + J['rsh'])/2
    mano = J['rwr'] + (J['rwr'] - J['rel'])*.35                       # centro del disco, algo más allá de la muñeca
    av = hip[idx(rel),0] - hip[idx(rel - fps),0]; sent = float(np.sign(av)) if abs(av)/sc > .5 else 0.
    if a.disco_manual:
        pts = json.load(open(a.disco_manual)); ch = [(f, *a_referencia(W_ - x if zurdo else x, y, T[int(f)], T[ref])) for f, x, y in pts if int(f) in T]; origen = 'manual'
    else: ch, origen = buscar_disco(a, df, dfe, T, ref, sc, fps, rel, b0, b1, bp, mano, sent)
    sal = None
    if ch is not None and len(ch) >= 3:
        sent = sent or float(np.sign(ch[-1][1] - ch[0][1])); rel, sal = medir_salida(ch, fr, sc, fps, sent, suelo, mano, H, a.suelta); sal['origen'] = origen
    log(f'Disco en vuelo: {0 if ch is None else len(ch)} puntos'); ir = idx(rel)
    fijos = {k: getattr(a, k) for k in apoyos.EVS if getattr(a, k) is not None}
    ev, conf, encaje = apoyos.secuencia(fr, pie['l'], pie['r'], rel, fps, fijos); ev.update(fijos); ev['suelta'] = int(rel)
    dif = lambda p, q: None if ev[p] is None or ev[q] is None else round((ev[q] - ev[p])/fps, 3)
    fases = dict(entrada_s=dif('roff', 'loff'), vuelo_s=dif('loff', 'ron'), transicion_s=dif('ron', 'lon'), final_s=dif('lon', 'suelta'))
    lim = dict(entrada_s=(.2, .75), vuelo_s=(-.07, .25), transicion_s=(.08, .45), final_s=(.08, .45))
    raro = [k for k, (lo, hi) in lim.items() if fases[k] is None or not lo <= fases[k] <= hi]; flojo = [k for k in apoyos.EVS if conf[k] < .5]
    conf['suelta'] = 1. if a.suelta else .8 if sal else .4; flojo += ['suelta']*(conf['suelta'] < .5)    # sin disco en vuelo sale de la mano
    ev.update(confianza=conf, encaje=encaje, fases_raras=raro, dudosos=flojo, dudoso=bool(raro or set(flojo) - {'suelta'} or encaje < .6) and len(fijos) < 4)
    avance = None if ev['loff'] is None or ev['lon'] is None else round(float(abs(J['lank'][idx(ev['lon']),0] - J['lank'][idx(ev['loff']),0])/sc), 2)
    ev.update(avance_izq_m=avance, sentido=int(sent), lateral=None if avance is None else avance >= 1.1, cambios_lado=cambios, zurdo=bool(zurdo), lado_confianza=zconf, lado_motivo=ztxt)
    w = slice(max(0, ir - 1), ir + 1); ap_ = {s: round(float(np.nanmin(alt[s][w])), 2) for s in 'lr'}; n = sum(x < .08 for x in ap_.values())
    pies = dict(altura_pie_izq_m=ap_['l'], altura_pie_der_m=ap_['r'], apoyo=a.apoyo_salida or ('ninguno', 'uno', 'dos')[n], manual=bool(a.apoyo_salida),
                dudoso=not a.apoyo_salida and (a.motor == 'yolo' or any(.04 < x < .14 for x in ap_.values())))
    S = pd.DataFrame(dict(frame=fr, t=fr/fps, rodilla_der=ang(J['rhip'], J['rkn'], J['rank']), rodilla_izq=ang(J['lhip'], J['lkn'], J['lank']), codo_der=ang(J['rsh'], J['rel'], J['rwr']),
                          tronco_incl=np.degrees(np.arctan2((sent or 1)*(sh[:,0] - hip[:,0]), hip[:,1] - sh[:,1])), altura_cadera=(suelo - hip[:,1])/sc/H, altura_mano=(suelo - mano[:,1])/sc/H,
                          pie_izq_m=alt['l'], pie_der_m=alt['r'], apoyo_izq=pie['l'], apoyo_der=pie['r'])); S.round(3).to_csv(os.path.join(a.out, 'series.csv'), index=False)
    pos = {k: {c: round(float(S[c].iloc[idx(ev[k])]), 2) for c in ('rodilla_der', 'rodilla_izq', 'tronco_incl', 'altura_cadera', 'altura_mano')} for k in EVS if ev[k] is not None}
    ex = {}
    if ev['lon'] is not None and ev['lon'] < rel:
        il = idx(ev['lon']); ex = dict(subida_cadera_final_rel=S.altura_cadera.iloc[ir] - S.altura_cadera.iloc[il], rodilla_izq_min_final=S.rodilla_izq.iloc[il:ir+1].min(), disco_min_final_rel=S.altura_mano.iloc[il:ir+1].min())
        if ev['ron'] is not None: z = S.iloc[idx(ev['ron']):il+1]; ex.update(disco_max_transicion_rel=z.altura_mano.max(), subida_cadera_antes_de_Lon_rel=S.altura_cadera.iloc[il] - z.altura_cadera.min())
        ex = {k: round(float(x), 2) for k, x in ex.items()}
    M = dict(video=os.path.abspath(a.video), motor=a.motor, fps_real=fps, fps_archivo=fa, fotogramas=nfr, ancho=W_, alto=H_, altura=H, escala_px_m=round(sc, 1), escala_dispersion=round(dsc, 3), camara_px=round(float(mov)), eventos=ev, fases=fases,
             apoyo_salida=pies, posiciones=pos, recorrido=ex, salida=sal, marca_real=a.marca)
    # controles de la distancia (de la skill de peso): toma no lateral, lanzador pequeño en la imagen y ajuste con marcas reales
    if sal:
        if ev.get('lateral') is False:
            sal.update(valida=False, motivo='toma no lateral: no se dan velocidad, ángulo ni distancia; los tiempos sí valen')
        elif sc*H < 180:
            sal['orientativa'] = f'Lanzador pequeño en la imagen ({sc*H:.0f} px): la escala puede fallar un 10–15 % y la distancia un 20–30 %.'
        try:
            pares = json.load(open(os.path.join(base.AQUI, '..', 'references', 'casos_prueba.json'), encoding='utf8'))['calibracion']['pares']
            k = [r/e for e, r in (map(float, x.split(':')) for x in pares)]
            if len(k) >= 2 and sal.get('valida', True):
                sal['calibrada'] = dict(marca=round(sal['alcance_sin_aire_m']*float(np.median(k)), 1), factor=round(float(np.median(k)), 3), pares=len(k))
        except Exception: pass
    tp = tipo.clasificar(M); guardar(M, os.path.join(a.out, 'medidas.json')); guardar(tp, os.path.join(a.out, 'tipo.json'))
    try:      # comparativa por nivel y tipo, y metros que ganaría (de la skill de jabalina)
        import referencias as rf, mejoras as mj
        C = rf.evaluar(M, tp, a.sexo, a.nivel); guardar(C, os.path.join(a.out, 'comparativa.json'))
        R = mj.calcular(M, C); guardar(R, os.path.join(a.out, 'mejoras.json'))
        print(f"Comparativa (nivel {C['nivel']}):", file=sys.stderr)
        for x in C['medidas']:
            if x['estado'] != 'bien': print(f"  {x['estado']:8} {x['medida']}: {x['valor']}  (ref. {x['referencia']})", file=sys.stderr)
    except Exception as e: log(f'Comparativa o metros sin calcular ({type(e).__name__}: {e})')
    df.to_csv(os.path.join(a.out, 'kp.csv'), index=False); dibujar(a.out, df); hoja_eventos(a.out, ev, fps, df)
    if sal: dibujar_trayectoria(a.out, sal, ref)
    p = max(1, round(fps/30)); g = lambda k, x: ev[k] if ev[k] is not None else x; im = []
    lon = g('lon', rel - 5*p); ron = g('ron', lon - 6*p); loff = g('loff', ron - 2*p); roff = g('roff', loff - 11*p)
    for tit, f, s in [('Balanceo máximo', roff - 14*p, 'l'), ('Despega el pie derecho', roff, 'l'), ('Giro sobre el izquierdo', (roff + loff)//2, 'l'), ('Despega el izquierdo', loff, 'l'), ('Apoyo del derecho en el centro', ron, 'r'),
                      ('Posición de fuerza (apoya el izquierdo)', lon, 'r'), ('Final', (lon + rel)//2, 'r'), ('Salida del disco', rel, 'l'), ('Recuperación', rel + 6*p, 'l')]:
        im.append(dict(frame=int(fr[idx(f)]), titulo=tit, estado='neutro', haces='', mejorar='', bien='', corto='', marcas=[dict(tipo='angulo', puntos=[s + 'hip', s + 'kn', s + 'ank'], texto='rodilla ' + ('izq.' if s == 'l' else 'der.'))]))
    guardar(dict(dirs=[os.path.abspath(a.out)], fps=fps, imagenes=im, panel=[im[q]['frame'] for q in (2, 4, 5, 7)]), os.path.join(a.out, 'spec_base.json'))
    log(f'Hecho en {time.time() - t0:.0f} s'); M['salida'] = sal and {k: x for k, x in sal.items() if k != 'trayectoria'}
    print(json.dumps(dict(medidas=M, tipo=tp), ensure_ascii=False, default=float))

if __name__ == '__main__': main()
