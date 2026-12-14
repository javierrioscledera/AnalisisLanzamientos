#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Análisis completo de un lanzamiento de jabalina en lateral, con un solo comando.

Uso: python analizar.py VIDEO OUT --altura 1.80 --sexo H|M [--jabalina 800] [--marca M] [--linea M] [--nivel N] [--fps-real 240]
                        [--modo carrera|pasos|parado] [--alineacion lineal|envolvente|por_encima] [--centro F] [--desde F --hasta F]
                        [--limp F --loff F --ron F --lon F --suelta F] [--jabalina-manual pts.json] [--horizonte GRADOS] [--sentido derecha|izquierda] [--motor rtm|yolo]

1. Pasada rápida (YOLO26s-pose) para encontrar el lanzamiento y a quien lanza.
2. Pasada fina: RTMPose-x Halpe26 (cuerpo + talón y punta del pie) sobre el recorte del atleta.
3. Corrección izquierda/derecha, del movimiento de cámara (casi siempre sigue la carrera) y de su inclinación (los apoyos marcan el suelo, que es horizontal).
4. Jabalina en la mano y en vuelo, por movimiento (jabalina.py).
5. Apoyos: limp y loff (último izquierdo antes del cruce), ron (último derecho), lon (bloqueo) y salida, con su confianza (apoyos.py).
6. medidas.json, series.csv, tipo.json (tipo.py), comparativa.json (referencias.py), mejoras.json (mejoras.py: metros por ajuste) y spec_base.json.
Todo se guarda en OUT: repetir con eventos corregidos tarda poco. Los fotogramas son los del vídeo original.
Solo para lanzadores diestros.
"""
import argparse, json, os, time
import cv2, numpy as np, pandas as pd
import base, jabalina as jb, tipo, apoyos, referencias, mejoras
from base import log, leer, modelo, mayor, a_referencia, prog

G = 9.81
PIES = ['ltoe', 'rtoe', 'lheel', 'rheel']
NAMES = base.NAMES + PIES
COLS = [f'{n}_{c}' for n in NAMES for c in 'xyc']
EVS = apoyos.EVS + ('suelta',)
ROT = dict(limp='L-on impulso', loff='L-off', ron='R-on', lon='L-on bloqueo', suelta='Salida')
SEG = {('rhip','rkn'): .245, ('lhip','lkn'): .245, ('rkn','rank'): .246, ('lkn','lank'): .246,
       ('rsh','rel'): .186, ('lsh','lel'): .186, ('rel','rwr'): .146, ('lel','lwr'): .146}

def limpio(x):
    """Tipos de numpy a JSON normal; lo que no es un número, a null."""
    if isinstance(x, dict): return {k: limpio(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)): return [limpio(v) for v in x]
    if isinstance(x, (bool, np.bool_)): return bool(x)
    if isinstance(x, (float, np.floating)): return float(x) if np.isfinite(x) else None
    return int(x) if isinstance(x, np.integer) else x

def guardar(o, p):
    with open(p, 'w', encoding='utf8') as f: json.dump(limpio(o), f, indent=1, ensure_ascii=False)

def rd(x, d=2): return None if x is None or not np.isfinite(x) else round(float(x), d)

# ---------- 1. pasada rápida
def pasada_rapida(video, fps, out, desde, hasta):
    p = os.path.join(out, f'rapida_{desde}_{hasta}.npz')
    if os.path.exists(p): d = np.load(p); return d['f'], d['k'], d['c'], d['b']
    # todas las personas, enlazadas por solape; quien lanza es quien más rápido mueve un brazo estirado, no el más grande
    m = modelo('yolo26s-pose.pt'); pistas = []; st = max(1, round(fps/20)); hueco = st*4
    for i, img in leer(video, range(desde, hasta, st)):
        prog('rapida', i - desde, hasta - desde)
        r = m(img, imgsz=640, verbose=False, conf=.25)[0]
        if r.keypoints is None or not len(r.boxes): continue
        usadas = set()
        for b, k, c in zip(r.boxes.xyxy.cpu().numpy(), r.keypoints.xy.cpu().numpy(), r.keypoints.conf.cpu().numpy()):
            if b[3] - b[1] < .10*img.shape[0]: continue
            mejor = None
            for j, t in enumerate(pistas):
                if j in usadas or i - t[-1][0] > hueco: continue
                q = t[-1][1]
                if len(t) > 1 and i - t[-2][0] <= hueco:         # corre: se compara con donde debería estar ya
                    q = q + (t[-1][1] - t[-2][1])*(i - t[-1][0])/(t[-1][0] - t[-2][0])
                iw, ih = min(b[2], q[2]) - max(b[0], q[0]), min(b[3], q[3]) - max(b[1], q[1])
                if iw <= 0 or ih <= 0: continue
                u = iw*ih/((b[2]-b[0])*(b[3]-b[1]) + (q[2]-q[0])*(q[3]-q[1]) - iw*ih)
                if u > .15 and (mejor is None or u > mejor[0]): mejor = (u, j)
            if mejor: usadas.add(mejor[1]); pistas[mejor[1]].append((i, b, k, c))
            else: usadas.add(len(pistas)); pistas.append([(i, b, k, c)])
    pistas = [t for t in pistas if len(t) >= 5]
    def nota(t):
        f, k, c = np.array([x[0] for x in t]), np.array([x[2] for x in t]), np.array([x[3] for x in t]); alto = np.median([x[1][3] - x[1][1] for x in t])
        return velocidad_brazo(f, k, c, fps).max()*min(1, len(t)/12)*alto**.3
    if not pistas: raise SystemExit('No se ve a una persona lanzando (o sale muy pequeña).')
    pistas.sort(key=nota, reverse=True); eleg = []               # con cortes de plano se unen las pistas buenas que no coinciden en el tiempo
    for t in pistas:
        if all(t[-1][0] < e[0][0] or t[0][0] > e[-1][0] for e in eleg): eleg.append(t)
    todo = sorted((x for t in eleg for x in t), key=lambda x: x[0]); F, B, K, C = (np.array([x[j] for x in todo]) for j in range(4))
    np.savez(p, f=F, k=K, c=C, b=B); return F, K, C, B

def velocidad_brazo(F, K, C, fps, lado='der'):
    """Velocidad de la muñeca (derecha o izquierda) respecto a la cadera (estaturas/s) con el brazo estirado."""
    w, s, h = (10, 6, 12) if lado == 'der' else (9, 5, 11)
    H = np.nanmedian(np.linalg.norm((K[:,5] + K[:,6] - K[:,11] - K[:,12])/2, axis=1))/.29
    dt = np.diff(F)/fps; v = np.r_[0, np.linalg.norm(np.diff(K[:,w] - K[:,h], axis=0), axis=1)/dt]/H
    ext = np.linalg.norm(K[:,w] - K[:,s], axis=1)/(.33*H)
    v = v*np.clip((np.maximum(ext, np.r_[ext[0], ext[:-1]]) - .4)/.4, 0, 1)
    v[(C[:,w] < .3) | (np.r_[9, dt] > .25) | (v > 17)] = 0        # huecos, cortes de plano o saltos de persona
    v[np.minimum(C[:,15], C[:,16]) < .3] = 0                      # sin los dos tobillos no es un plano de cuerpo entero
    return v

def picos(F, v, fps):
    """Lanzamientos candidatos: máximos separados al menos 2 s."""
    res, u = [], v.copy()
    while len(res) < 8 and u.max() > .55*v.max() and u.max() > 0:
        j = int(u.argmax()); res.append((int(F[j]), round(float(u[j]), 2))); u[np.abs(F - F[j]) < 2*fps] = 0
    return res

# ---------- 2. pasada fina
def pasada_fina(video, a, b, out, paso, motor, F, B):
    p = os.path.join(out, f'kp_raw_{motor}_{a}_{b}{"_espejo" if base.ESPEJO else ""}.csv')
    if os.path.exists(p): return pd.read_csv(p)
    os.makedirs(os.path.join(out, 'esqueleto'), exist_ok=True)
    a = max(a, int(F[0]) if F[0] < b else a); caja = B[int(np.argmin(np.abs(F - a)))].astype(float)      # no antes de que entre en el plano
    if motor == 'yolo':
        df = base.pasada_fina(video, a, b, out, False, paso, caja); os.remove(os.path.join(out, 'kp_raw.csv'))
        for n in PIES:                                   # sin puntos del pie: se usa el tobillo
            for c in 'xyc': df[f'{n}_{c}'] = df[f'{n[0]}ank_{c}'] if c != 'c' else 0.
        df.to_csv(p, index=False); return df
    from rtm import RTM
    det, pose = modelo('yolo26s-pose.pt'), RTM(base.CACHE); filas = []; altos = [float(caja[3] - caja[1])]*5; vacio = 0; st = max(1, int(np.median(np.diff(F))))
    for i, f in leer(video, range(a, b + 1, paso)):
        prog('fina', i - a, b - a)
        H, W = f.shape[:2]; x0, y0, x1, y1 = caja; w, h = x1 - x0, y1 - y0
        X0, X1 = int(max(0, x0 - .6*w)), int(min(W, x1 + .6*w)); Y0, Y1 = int(max(0, y0 - .3*h)), int(min(H, y1 + .2*h))
        r = mayor(det(f[Y0:Y1, X0:X1], imgsz=416, verbose=False, conf=.25)[0], np.array(caja) - [X0, Y0, X0, Y0]) if X1 - X0 > 8 and Y1 - Y0 > 8 else None
        if r is None:                                     # perdido (barrido de cámara): se vuelve a donde lo vio la pasada rápida
            vacio += 1; j = int(np.argmin(np.abs(F - i)))
            if abs(F[j] - i) <= st: caja = B[j].astype(float); vacio = 0
            if vacio*paso > 4*st: continue                # ha salido del plano
        else:                                             # solo vale una caja de cuerpo entero: si encoge de golpe, es un trozo
            vacio = 0; n_ = r[0] + [X0, Y0, X0, Y0]; altos.append(n_[3] - n_[1])
            if n_[3] - n_[1] > .6*np.median(altos[-25:]): caja = n_
            else: altos.pop()
        xy, c = pose(f, caja); filas.append([i] + [float(v) for j in range(21) for v in (*xy[j], c[j])])
        cv2.imwrite(os.path.join(out, 'esqueleto', f'f_{i:04d}.jpg'), f, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if len(filas) < 10: raise SystemExit('No se ha podido seguir al lanzador.')
    df = pd.DataFrame(filas, columns=['frame'] + COLS); df.to_csv(p, index=False); return df

def P(df, n, minc=.3):
    xy = df[[f'{n}_x', f'{n}_y']].to_numpy(float).copy(); xy[df[f'{n}_c'].to_numpy() < minc] = np.nan
    return pd.DataFrame(xy).interpolate(limit=3, limit_area='inside').rolling(3, center=True, min_periods=1).median().to_numpy()

def ang(a, b, c):
    u, v = a - b, c - b
    with np.errstate(all='ignore'): return np.degrees(np.arccos(np.clip((u*v).sum(1)/np.linalg.norm(u, axis=1)/np.linalg.norm(v, axis=1), -1, 1)))

def vel(x, t, w=.05):
    """Derivada por recta local de ±w segundos (al menos ±1 fotograma)."""
    x = np.asarray(x, float).reshape(len(t), -1); r = np.full(x.shape, np.nan); w = max(w, 1.01*float(np.median(np.diff(t)))); ok = np.isfinite(x).all(1)
    for i in range(len(t)):
        k = (np.abs(t - t[i]) <= w) & ok
        if k.sum() >= 2: u = t[k] - t[k].mean(); r[i] = (u[:, None]*x[k]).sum(0)/(u*u).sum()
    return r

def escala(df, H):
    e = []
    for (p, q), r in SEG.items():
        L = np.linalg.norm(P(df, p, .5) - P(df, q, .5), axis=1)
        if np.isfinite(L).sum() < 5: continue
        d2 = np.abs(np.diff(L, 2)); ruido = float(np.nanmedian(d2))/.6745/2.45 if np.isfinite(d2).any() else 0.       # el percentil alto suma el temblor de la pose: se resta
        e.append((np.nanpercentile(L, 90) - min(1.3*ruido, .08*np.nanmedian(L)))/(r*H))
    if not e: raise SystemExit('No se pudo calcular la escala.')
    return float(np.median(e)), float(np.std(e)/np.median(e))

# ---------- 5. eventos
def contactos(df, fps, sc):
    """Altura del punto más bajo de cada pie sobre el suelo local y probabilidad de apoyo (coordenadas estabilizadas)."""
    st = float(np.median(np.diff(df.frame))); n = max(3, round(.32*fps/st)) + 1; con_pies = df.ltoe_c.max() > 0; t = df.frame.to_numpy()/fps
    J = {k: P(df, k, 0) for k in ['lank', 'rank'] + PIES}; alt, pr = {}, {}
    bajo = {s: np.maximum(J[f'{s}toe'][:,1], J[f'{s}heel'][:,1]) for s in 'lr'}; g = pd.Series(np.maximum(bajo['l'], bajo['r']))
    suelo = np.minimum(g.rolling(n, min_periods=1).max().to_numpy(), g[::-1].rolling(n, min_periods=1).max().to_numpy()[::-1])
    for s in 'lr':
        # pie quieto: la punta o el talón, lo que menos se mueva (el bloqueo entra de talón)
        v = np.min([np.linalg.norm(vel(J[f'{s}{q}'], t, .02), axis=1) for q in (('toe', 'heel') if con_pies else ('ank',))], 0)/sc; alt[s] = (suelo - bajo[s])/sc
        pr[s] = apoyos.prob_apoyo(alt[s] - (0 if con_pies else .04), v, np.minimum(df[f'{s}toe_c'], df[f'{s}heel_c']).to_numpy() if con_pies else df[f'{s}ank_c'].to_numpy())
    return alt, pr, suelo

def pendiente(dfe, pie, t, sc):
    """Inclinación del suelo en la imagen (grados, + = baja hacia la derecha) con los apoyos: el pasillo es horizontal, así que lo que se incline es la cámara.

    Solo se da con 3 apoyos o más repartidos en 2,5 m y bien alineados; si no, None."""
    dt = float(np.median(np.diff(t))); X, Y = [], []
    for s in 'lr':
        ok = pie[s] > .6; i = 0
        while i < len(ok):
            j = i
            while j < len(ok) and ok[j]: j += 1
            if (j - i)*dt >= .06:
                yy = np.maximum(dfe[f'{s}toe_y'].to_numpy()[i:j], dfe[f'{s}heel_y'].to_numpy()[i:j]); X.append(float(np.median((dfe[f'{s}toe_x'] + dfe[f'{s}heel_x']).to_numpy()[i:j]/2))); Y.append(float(np.median(yy)))
            i = j + 1
    X, Y = np.array(X), np.array(Y)
    if len(X) < 3 or np.ptp(X) < 2.5*sc: return None
    m = np.median([(Y[j] - Y[i])/(X[j] - X[i]) for i in range(len(X)) for j in range(i + 1, len(X)) if abs(X[j] - X[i]) > .5*sc]); e = np.abs(Y - m*X - np.median(Y - m*X))
    return float(np.degrees(np.arctan(m))) if np.median(e) < .04*sc else None

def medir_salida(ch, f, sc, fps, sent, suelo, mano, H, L, manual):
    """Ajuste solo al principio del vuelo (0,35 s): después la sustentación curva la trayectoria."""
    c = [x for x in ch if (x[0] - ch[0][0])/fps <= .35]; t = np.array([x[0] for x in c])/fps; t0 = ch[0][0]
    pu, co = np.array([x[1] for x in c], float), np.array([x[2] for x in c], float); cg = pu + jb.CG*(co - pu)
    X, Y = sent*cg[:,0]/sc, -cg[:,1]/sc; an = np.degrees(np.arctan2(co[:,1] - pu[:,1], sent*(pu[:,0] - co[:,0]))); lar = np.hypot(*(pu - co).T)/sc/L
    tm = t.mean(); px = np.polyfit(t - tm, X, 1); A = np.c_[np.ones_like(t), t - tm]; cy = np.linalg.lstsq(A, Y + G/2*(t - tm)**2, rcond=None)[0]
    en = lambda u: (np.polyval(px, u), cy[0] + cy[1]*u - G/2*u*u)
    lv = float(np.median(lar)); fe = 1/np.sqrt(np.clip(lv, .8, 1.04))     # la jabalina mide lo que mide: corrige a medias la escala del cuerpo. Si sale larga suele ser imagen movida: no cuenta
    res = float(np.sqrt(np.mean((en(t - tm)[0] - X)**2 + (en(t - tm)[1] - Y)**2))); fs = manual
    if fs is None:                                       # último fotograma con la jabalina aún en la mano
        k = np.where((f <= t0 + .05*fps) & (f >= t0 - .2*fps))[0]; k = k if len(k) else np.array([int(np.argmin(np.abs(f - t0)))]); x, y = en(f[k]/fps - tm)
        d = np.nan_to_num(np.hypot(x - sent*mano[k,0]/sc, y + mano[k,1]/sc), nan=9.); fs = int(f[k[np.where(d <= d.min() + .12)[0][-1]]])
    u = fs/fps - tm; i = int(np.argmin(np.abs(f - fs))); vx, vy = float(px[0])*fe, float(cy[1] - G*u)*fe; v, th = float(np.hypot(vx, vy)), float(np.degrees(np.arctan2(vy, vx)))
    h = float(en(u)[1] + suelo[i]/sc); sv = max(.05, 2*res/max(t[-1] - t[0], 1/fps)/max(v, 1)); av = []
    pos = float(np.polyval(np.polyfit(t - tm, an, 1), max(u, t[0] - tm - .06))) if len(t) >= 6 else float(np.median(an))
    if not 8 < v < 34: av.append('Velocidad fuera de 8–34 m/s: revisa los fps reales y la escala.')
    if not 12 <= th <= 55: av.append('Ángulo fuera de 12–55°: revisa la toma y el seguimiento de la jabalina.')
    if not .80 <= h/H <= 1.35: av.append('Altura de salida rara: revisa el suelo y la escala.')
    if lv < .80: av.append(f'La jabalina se ve al {100*lv:.0f} % de su largo: no vuela en el plano de la imagen o la escala está mal.')
    if lv > 1.18: av.append('La jabalina sale más larga de lo que es: imagen movida (poca luz), o estatura, peso de la jabalina o seguimiento equivocados.')
    return fs, dict(v=round(v, 1), angulo=round(th, 1), posicion=round(pos, 1), ataque=round(pos - th, 1), altura=round(h, 2), altura_rel=round(h/H, 2), vx=round(vx, 1), vy=round(vy, 1),
                    puntos=len(t), residuo_m=round(res, 3), largo_visto_rel=round(lv, 2), incert_v_rel=round(sv, 3),
                    trayectoria=[[x[0], *x[1], *x[2]] for x in c], avisos=av)

# ---------- imágenes
def hoja_eventos(out, ev, fps, df):
    from PIL import Image, ImageDraw, ImageFont
    fnt = ImageFont.truetype(os.path.join(base.AQUI, 'fuentes', 'DejaVuSans-Bold.ttf'), 17); fr = df.frame.to_numpy().astype(int); filas = []
    st = max(1, round(fps/30/np.median(np.diff(fr)))); xs, ys = df[[f'{n}_x' for n in NAMES]].to_numpy(), df[[f'{n}_y' for n in NAMES]].to_numpy()
    for k in EVS:
        if ev.get(k) is None: continue
        j0 = int(np.argmin(np.abs(fr - ev[k]))); fila = Image.new('RGB', (1250, 290))
        for c, d in enumerate((-2, -1, 0, 1, 2)):
            j = j0 + d*st
            if not 0 <= j < len(fr): continue
            im = Image.open(os.path.join(out, 'esqueleto', f'p_{fr[j]:04d}.jpg')); h = np.ptp(ys[j]); cx, cy = (xs[j].min() + xs[j].max())/2, (ys[j].min() + ys[j].max())/2
            im = im.crop((int(cx - .55*h), int(cy - .65*h), int(cx + .55*h), int(cy + .62*h))).resize((250, 290)); dr = ImageDraw.Draw(im)
            dr.text((4, 2), f'{ROT[k]} {fr[j]}' if d == 0 else str(fr[j]), font=fnt, fill=(255, 255, 0) if d == 0 else 'white', stroke_width=3, stroke_fill='black'); fila.paste(im, (c*250, 0))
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

def texto(im, tx, xy, e):
    for c, g in (((0, 0, 0), 5), ((255, 255, 255), 2)): cv2.putText(im, tx, xy, 0, e, c, max(1, round(g*e)), cv2.LINE_AA)

def hoja_jabalina(out, video, en, mano, ch, T, ref, ev, L, sc, sent):
    """Comprobación visual: la línea que ha seguido el programa, en la mano (amarilla, o gris si no se fía) y en vuelo (magenta). El punto es la punta."""
    p_ = os.path.join(out, 'hoja_jabalina.jpg'); sel, tl = [], []
    if os.path.exists(p_): os.remove(p_)
    inv = lambda p, f: np.array(a_referencia(*p, T[ref], T[f]))
    for k in ('ron', 'lon', 'suelta'):
        if not en or ev.get(k) is None: continue
        f = min(en, key=lambda f: abs(f - ev[k])); th = np.radians(en[f][0]); u = np.array([sent*np.cos(th), -np.sin(th)])*sc; c = np.array(mano[f])
        sel.append((f, c + jb.CG*L*u, c - (1 - jb.CG)*L*u, (0, 255, 255) if en[f][1] >= .4 else (150, 150, 150), f'{ROT[k]} {f}: {en[f][0]:.0f} grados'))
    for x in [ch[i] for i in sorted({0, len(ch)//2, len(ch) - 1})] if ch else []:
        if x[0] in T: sel.append((x[0], inv(x[1], x[0]), inv(x[2], x[0]), (255, 0, 255), f'vuelo {x[0]}'))
    imgs = dict(leer(video, [x[0] for x in sel])) if sel else {}
    for f, p, q, col, tx in sel:
        if f not in imgs: continue
        im = imgs[f].copy(); m = (p + q)/2; w = 1.75*sc; pt = lambda v: tuple(int(x) for x in v)
        cv2.line(im, pt(p), pt(q), col, max(1, round(sc/90)), cv2.LINE_AA); cv2.circle(im, pt(p), max(3, round(sc/25)), col, -1)
        im = cv2.warpAffine(im, np.float32([[300/w, 0, 300 - m[0]*300/w], [0, 300/w, 210 - m[1]*300/w]]), (600, 420)); texto(im, tx, (8, 26), .75); tl.append(im)
    if tl:
        while len(tl) % 3: tl.append(np.zeros_like(tl[0]))
        cv2.imwrite(p_, np.vstack([np.hstack(tl[i:i+3]) for i in range(0, len(tl), 3)]))

def dibujar_trayectoria(out, sal, ref, inv):
    im = cv2.imread(os.path.join(out, 'esqueleto', f'p_{ref:04d}.jpg'))
    if im is None: return
    e = im.shape[1]/1000; q = np.array([[*inv(x[1:3]), *inv(x[3:5])] for x in sal['trayectoria']]); g = max(1, round(2*e))
    for a in q[::max(1, len(q)//5)].astype(int): cv2.line(im, tuple(a[:2].tolist()), tuple(a[2:].tolist()), (255, 0, 255), g, cv2.LINE_AA)
    cv2.polylines(im, [(q[:, :2] + jb.CG*(q[:, 2:] - q[:, :2])).astype(np.int32)], False, (0, 255, 0), g, cv2.LINE_AA)
    texto(im, f"v {sal['v']} m/s   salida {sal['angulo']:.0f}   posicion {sal['posicion']:.0f}   ataque {sal['ataque']:.0f}   h {sal['altura']} m", (10, im.shape[0] - 15), .8*e)
    cv2.imwrite(os.path.join(out, 'trayectoria.jpg'), im)

# ---------- principal
def argumentos():
    ap = argparse.ArgumentParser(); ap.add_argument('video'); ap.add_argument('out'); ap.add_argument('--altura', type=float, required=True); ap.add_argument('--sexo', choices=['H', 'M'], required=True)
    ap.add_argument('--jabalina', type=int, choices=sorted(jb.LARGO), help='gramos; por defecto 800 hombres, 600 mujeres'); ap.add_argument('--largo-jabalina', type=float, help='metros')
    ap.add_argument('--nivel', choices=referencias.NIVELES); ap.add_argument('--modo', choices=['carrera', 'pasos', 'parado']); ap.add_argument('--alineacion', choices=['lineal', 'envolvente', 'por_encima'])
    ap.add_argument('--linea', type=float, help='metros del pie de bloqueo a la línea'); ap.add_argument('--fps-real', type=float); ap.add_argument('--marca', type=float); ap.add_argument('--fps-analisis', type=float, default=120)
    for k in ('centro', 'desde', 'hasta') + EVS: ap.add_argument(f'--{k}', type=int)
    ap.add_argument('--sentido', choices=['derecha', 'izquierda'], help='hacia dónde lanza en la imagen'); ap.add_argument('--horizonte', type=float, help='inclinación de la cámara en grados (+ = el suelo baja hacia la derecha); 0 = no corregir'); ap.add_argument('--jabalina-manual'); ap.add_argument('--motor', choices=['rtm', 'yolo'], default='rtm')
    ap.add_argument('--zurdo', action='store_true', help='lanza con la izquierda: se analiza en espejo'); ap.add_argument('--diestro', action='store_true')
    return ap.parse_args()

def main():
    a = argumentos(); os.makedirs(a.out, exist_ok=True); t0 = time.time(); H = a.altura; gr = a.jabalina or (800 if a.sexo == 'H' else 600); L = a.largo_jabalina or jb.LARGO[gr]
    cap = cv2.VideoCapture(a.video); fa = cap.get(5) or 30.; nfr = int(cap.get(7)); W_, H_ = int(cap.get(3)), int(cap.get(4)); cap.release(); fps = a.fps_real or fa
    log(f'Vídeo {W_}x{H_}, {nfr} fotogramas, {fa:.1f} fps de archivo, {fps:.1f} reales')

    # --- encontrar el lanzamiento y seguir el cuerpo
    F, K, C, B = pasada_rapida(a.video, fps, a.out, a.desde or 0, a.hasta or nfr)
    cerca = np.abs(F - a.centro) < .4*fps if a.centro is not None else np.ones(len(F), bool)
    # zurdos (de la skill de disco): si el brazo izquierdo es claramente el que lanza, se analiza el vídeo en espejo como si fuera diestro
    vd, vi = velocidad_brazo(F, K, C, fps, 'der'), velocidad_brazo(F, K, C, fps, 'izq')
    zurdo = a.zurdo or (not a.diestro and (vi*cerca).max() > 1.15*(vd*cerca).max())
    lista = picos(F, (vi if zurdo else vd)*cerca, fps)
    if zurdo:
        base.ESPEJO = True; B = B.copy(); B[:, [0, 2]] = W_ - B[:, [2, 0]]
        if a.sentido: a.sentido = {'derecha': 'izquierda', 'izquierda': 'derecha'}[a.sentido]
        log('Zurdo' + (' (indicado)' if a.zurdo else f' (brazo izquierdo {(vi*cerca).max():.1f} frente a derecho {(vd*cerca).max():.1f})') + ': se analiza en espejo; las imágenes salen en espejo')
    rel0 = a.suelta or (lista[0][0] if lista else a.centro)
    if rel0 is None: raise SystemExit('No se encuentra el lanzamiento: usa --centro F.')
    log(f'Posibles lanzamientos (fotograma, velocidad): {lista}')
    auto = lista[0][0] if lista else rel0; cen = a.centro or (auto if abs(auto - rel0) < 1.2*fps else rel0)        # mover la salida unos fotogramas no cambia el tramo: vale la caché
    ini, fin = max(a.desde or 0, int(cen - 2*fps)), min((a.hasta or nfr) - 1, int(cen + .7*fps))
    df = pasada_fina(a.video, ini, fin, a.out, max(1, round(fps/a.fps_analisis)), a.motor, F, B)
    Kt, cambios = apoyos.lados(df[COLS].to_numpy().reshape(len(df), len(NAMES), 3)); df[COLS] = Kt.reshape(len(df), -1)
    fr = df.frame.astype(int).to_numpy(); t = fr/fps; idx = lambda f: int(np.argmin(np.abs(fr - f))); sc, dsc = escala(df, H)
    tres = lambda: (np.stack([df[[f'{n}_x', f'{n}_y']].to_numpy() for n in base.NAMES], 1), np.stack([df[f'{n}_c'].to_numpy() for n in base.NAMES], 1))

    # --- cámara
    rango = list(range(max(0, int(cen - .95*fps)), min(nfr - 1, int(cen + .75*fps)) + 1, max(1, round(fps/60))))
    T = base.movimiento_camara(a.video, sorted(set(fr.tolist()) | set(rango)), df, os.path.join(a.out, 'camara_espejo' if base.ESPEJO else 'camara')); T0 = T[min(T)]; mov = max(np.hypot(*(M[:2,2] - T0[:2,2])) for M in T.values())

    # --- sentido del lanzamiento
    Kf, Cf = tres(); cr = np.abs(fr - rel0) <= .3*fps; vf = velocidad_brazo(fr, Kf, Cf, fps)*cr; i0 = int(vf.argmax()) if vf.max() > 0 else idx(rel0)
    cx = ((df.lhip_x + df.rhip_x)/2).to_numpy(); cy = ((df.lhip_y + df.rhip_y)/2).to_numpy(); ce = np.array([a_referencia(x, y, T[f], T[int(fr[i0])])[0] for f, x, y in zip(fr, cx, cy)])
    av = ce[i0] - ce[idx(fr[i0] - .8*fps)]; mr = df.rwr_x.to_numpy() - cx; w_ = lambda x, y: float(np.median(mr[(fr >= fr[i0] + x*fps) & (fr <= fr[i0] + y*fps)]))      # mano respecto a la cadera, antes y después del tirón
    try: am = w_(.02, .10) - w_(-.22, -.10)
    except (ValueError, IndexError): am = 0.
    am = am if np.isfinite(am) else 0.
    sent = {'derecha': 1., 'izquierda': -1.}.get(a.sentido) or float(np.sign(av) if abs(av)/sc > 1.2 else np.sign(am if abs(am)/sc > .3 else av)) or 1.      # corriendo manda la cadera; parado, la mano
    log(f'Pasada fina: {len(df)} fotogramas, {cambios} cambios de lado, cámara {mov:.0f} px')

    # --- todo a coordenadas del fotograma de salida
    rel = a.suelta or (int(fr[i0]) if vf.max() > 0 else rel0); ref = int(fr[idx(rel)]); g_ref = ref
    def estabilizar():
        d = df.copy()
        for n in NAMES: q = np.array([a_referencia(x, y, T[f], T[ref]) for f, x, y in zip(fr, df[f'{n}_x'], df[f'{n}_y'])]); d[f'{n}_x'], d[f'{n}_y'] = q[:,0], q[:,1]
        return d
    dfe = estabilizar(); alt, pie, suelo = contactos(dfe, fps, sc); inc = pendiente(dfe, pie, t, sc) if a.horizonte is None and df.ltoe_c.max() > 0 else a.horizonte; corr = inc is not None and abs(inc) >= .5 and (a.horizonte is not None or abs(inc) <= 8)
    if corr:                                             # fotograma de referencia enderezado: todo lo que se mide después queda respecto a la horizontal real
        w = np.radians(-inc); R = np.array([[np.cos(w), -np.sin(w), 0], [np.sin(w), np.cos(w), 0], [0, 0, 1.]]); C_ = np.array([[1, 0, W_/2], [0, 1, H_/2], [0, 0, 1.]]); T = {**T, 'recta': C_ @ R @ np.linalg.inv(C_) @ T[ref]}; ref = 'recta'
        dfe = estabilizar(); alt, pie, suelo = contactos(dfe, fps, sc); log(f'Cámara inclinada {inc:.1f} grados: corregido')
    giro = lambda f: float(np.degrees(np.arctan2(*(T[ref] @ np.linalg.inv(T[f]))[[1, 0], [0, 0]])))*sent      # de la imagen del fotograma f a la de referencia
    J = {n: P(dfe, n) for n in NAMES}; hip, sh = (J['lhip'] + J['rhip'])/2, (J['lsh'] + J['rsh'])/2
    mano = J['rwr'] + (J['rwr'] - J['rel'])*.3           # agarre, algo más allá de la muñeca
    mimg = {int(f): a_referencia(*m, T[ref], T[int(f)]) for f, m in zip(fr, mano) if np.isfinite(m).all()}
    vh = vel(sent*hip[:,0]/sc, t, .06)[:,0]; c_ = (t > rel/fps - 1.2) & (t < rel/fps - .45); vc = float(np.nanmedian(vh[c_])) if c_.any() else 0.
    modo = a.modo or ('carrera' if vc > 3.2 else 'pasos' if vc > 1.2 else 'parado')

    # --- jabalina
    log('Buscando la jabalina')
    tr = [('lsh','lhip',.34,0), ('rsh','rhip',.34,0), ('lsh','rsh',.26,0), ('lhip','lkn',.20,0), ('rhip','rkn',.20,0), ('lkn','lheel',.15,0), ('rkn','rheel',.15,0), ('lheel','ltoe',.12,0), ('rheel','rtoe',.12,0),
          ('lsh','lel',.13,0), ('lel','lwr',.13,0), ('lear','rear',.26,0), ('rsh','rel',.13,1), ('rel','rwr',.13,1)]
    xy = {n: df[[f'{n}_x', f'{n}_y']].to_numpy() for n in NAMES}; mp = jb.Mapas(leer(a.video, [f for f in rango if f in T and rel - .85*fps <= f <= rel + .65*fps]), T, sc, fps, {int(f): [(xy[p][i], xy[q][i], w, b) for p, q, w, b in tr] for i, f in enumerate(fr)})
    en = jb.en_mano(mp, {f: m for f, m in mimg.items() if rel - .6*fps <= f <= rel and f in mp.im}, L, sent); ch = None; origen = 'movimiento'
    if a.jabalina_manual:
        with open(a.jabalina_manual, encoding='utf8') as h_: pts = json.load(h_)
        r_ = lambda x, y, f: list(a_referencia(x, y, T[f], T[ref])); origen = 'manual'
        ch = sorted((int(f), r_(xp, yp, int(f)), r_(xc, yc, int(f))) for f, xp, yp, xc, yc in pts if int(f) in T)   # en zurdos, leídos en las imágenes en espejo (rejilla.py)
    else:
        cm = {int(f): tuple(m) for f, m in zip(fr, mano) if abs(f - rel) <= .12*fps and np.isfinite(m).all()}
        if cm: ch = jb.vuelo(mp, [f for f in mp.fs if rel - .02*fps < f <= rel + .45*fps], T, ref, cm, rel, sc, fps, L, sent)
    sal = None
    if ch and len(ch) >= 3: rel, sal = medir_salida(ch, fr, sc, fps, sent, suelo, mano, H, L, a.suelta); sal['origen'] = origen
    log(f'Jabalina en vuelo: {len(ch) if ch else 0} posiciones'); ir = idx(rel)

    # --- apoyos
    parado = modo == 'parado'; usa = ('lon',) if parado else apoyos.EVS; fijos = {k: getattr(a, k) for k in apoyos.EVS if getattr(a, k) is not None}
    ev, conf, encaje = apoyos.secuencia(fr, pie['l'], pie['r'], rel, fps, fijos, parado); ev.update(fijos); ev['suelta'] = int(rel)
    dif = lambda p, q: None if ev[p] is None or ev[q] is None else round((ev[q] - ev[p])/fps, 3)
    fases = dict(impulso_s=dif('limp', 'ron'), vuelo_s=dif('loff', 'ron'), entrega_s=dif('ron', 'lon'), final_s=dif('lon', 'suelta'))
    lim = dict(final_s=(.07, .45)) if parado else dict(impulso_s=(.22, .65), entrega_s=(.08, .40), final_s=(.07, .28)); puesto = parado and ev['lon'] is None      # parado con el pie ya colocado
    raro = [] if puesto else [k for k, (lo, hi) in lim.items() if fases[k] is None or not lo <= fases[k] <= hi]; flojo = [] if puesto else [k for k in usa if conf[k] < .5]
    conf['suelta'] = 1. if a.suelta else .8 if sal else .4; dudoso = bool(raro or flojo or encaje < .6) and not all(k in fijos for k in usa)
    if conf['suelta'] < .5: flojo.append('suelta')       # sin jabalina en vuelo, la salida se estima por la mano
    ev.update(confianza=conf, encaje=encaje, fases_raras=raro, dudosos=flojo, dudoso=dudoso, sentido=int(sent), cambios_lado=cambios)

    # --- series y posiciones
    ja = np.full(len(fr), np.nan)
    for f, (x, c) in en.items():
        if c >= .4: ja[idx(f)] = x - giro(f)
    S = pd.DataFrame(dict(frame=fr, t=t, rodilla_der=ang(J['rhip'], J['rkn'], J['rank']), rodilla_izq=ang(J['lhip'], J['lkn'], J['lank']), codo_der=ang(J['rsh'], J['rel'], J['rwr']),
                          tronco_incl=np.degrees(np.arctan2(sent*(sh[:,0] - hip[:,0]), hip[:,1] - sh[:,1])), altura_cadera=(suelo - hip[:,1])/sc/H, altura_mano=(suelo - mano[:,1])/sc/H,
                          mano_hombro_m=(J['rsh'][:,1] - mano[:,1])/sc, codo_hombro_m=(J['rsh'][:,1] - J['rel'][:,1])/sc, recorrido_m=sent*(J['rhip'][:,0] - mano[:,0])/sc, v_cadera=vh, jabalina=ja,
                          pie_izq_m=alt['l'], pie_der_m=alt['r'], apoyo_izq=pie['l'], apoyo_der=pie['r'])); S.round(3).to_csv(os.path.join(a.out, 'series.csv'), index=False)
    def en_torno(x, i): q = np.asarray(x)[max(0, i-1):i+2]; return float(np.nanmedian(q)) if np.isfinite(q).any() else None
    cols = ('rodilla_der', 'rodilla_izq', 'codo_der', 'tronco_incl', 'altura_cadera', 'altura_mano', 'mano_hombro_m', 'recorrido_m', 'v_cadera', 'jabalina')
    pos = {k: {c: rd(en_torno(S[c], idx(ev[k]))) for c in cols} for k in EVS if ev[k] is not None}
    ba = {}; px = lambda s, k: float(np.nanmean([J[f'{s}toe'][idx(ev[k]),0], J[f'{s}heel'][idx(ev[k]),0]]))
    if ev['lon'] is not None:
        il = idx(ev['lon']); z = S.rodilla_izq.iloc[il:ir+1]; ba.update(rodilla_izq_min=rd(z.min(), 0), rodilla_izq_cede=rd(z.iloc[:2].max() - z.min(), 0), codo_min_final=rd(S.codo_der.iloc[il:ir+1].min(), 0), mano_atras_m=rd(en_torno(S.recorrido_m, il)), codo_hombro_tiron_m=rd(en_torno(S.codo_hombro_m, idx(rel - .04*fps))), pie_a_agarre_m=rd(sent*(px('l', 'lon') - mano[il,0])/sc))
        if ev['ron'] is not None: x = sent*(px('l', 'lon') - px('r', 'ron'))/sc; ba.update(base_m=rd(x), base_rel=rd(x/H), rodilla_der_min=rd(S.rodilla_der.iloc[idx(ev['ron']):il+1].rolling(3, center=True, min_periods=1).median().min(), 0))
    if ev['ron'] is not None:
        vr, vs = pos['ron']['v_cadera'], en_torno(vh, ir); ba.update(v_ron=rd(vr, 1), v_salida=rd(vs, 1), frenado_pct=rd(100*(1 - vs/vr), 0) if vr and vs is not None and vr > 1 else None)
        if ev['limp'] is not None:
            vl = pos['limp']['v_cadera']; x = sent*(px('r', 'ron') - px('l', 'limp'))/sc
            ba.update(impulso_m=rd(x), v_impulso=rd(vl, 1), perdida_impulso_pct=rd(100*(1 - vr/vl), 0) if vl and vr and vl > 1 else None, impulso_entre_base=rd(x/ba['base_m']) if (ba.get('base_m') or 0) > .3 else None)
    cad = None
    if fps >= 100 and ev['lon'] is not None:              # con menos imágenes por segundo no se distingue el orden
        g = (t >= ev['lon']/fps - .12) & (t <= rel/fps + .02); q = {}
        for nom, n in (('cadera', 'rhip'), ('hombro', 'rsh'), ('codo', 'rel'), ('mano', 'rwr')):
            v = np.where(g, np.linalg.norm(vel(J[n]/sc, t, .025), axis=1), np.nan)
            if np.isfinite(v).any(): i = int(np.nanargmax(v)); q[nom] = dict(pico_ms=rd(v[i], 1), antes_de_soltar_s=rd(rel/fps - t[i], 3))
        if len(q) == 4: o_ = sorted(q, key=lambda k: (-q[k]['antes_de_soltar_s'], list(q).index(k))); cad = dict(segmentos=q, orden=o_, correcto=o_ == ['cadera', 'hombro', 'codo', 'mano'])
    lr = sal['largo_visto_rel'] if sal else None; mot = ['la jabalina se ve acortada'] if lr is not None and lr < .85 else []
    if modo == 'carrera' and not dudoso and ba.get('base_rel') is not None and ba['base_rel'] < .5: mot.append('las zancadas salen muy cortas')
    if sal and a.marca:                                   # la marca delata una velocidad imposible (casi siempre, los fps)
        q = a.marca/mejoras.alcance(sal['v'], sal['angulo'], sal['altura'])
        if not .75 <= q <= 1.35: sal['avisos'].append(f"La velocidad no cuadra con la marca ({sal['v']} m/s y {a.marca} m): revisa --fps-real, la estatura y el seguimiento.")
    toma = dict(lateral=not mot if lr is not None or modo == 'carrera' else None, motivo=mot, camara_px=round(float(mov)), inclinacion=rd(inc, 1), inclinacion_corregida=bool(corr))
    if not a.fps_real and (fases['entrega_s'] or 0) + (fases['final_s'] or 0) > .7: toma['aviso_fps'] = 'Las fases duran demasiado: ¿es cámara lenta? Usa --fps-real.'

    # --- tipo, comparación y archivos
    nv, nvm = referencias.nivel(a.sexo, gr, a.marca, a.nivel)
    M = dict(prueba='jabalina', zurdo=bool(base.ESPEJO), video=os.path.abspath(a.video), motor=a.motor, fps_real=fps, fps_archivo=fa, fotogramas=nfr, ancho=W_, alto=H_, altura=H, sexo=a.sexo, jabalina_g=gr, jabalina_m=L, nivel=nv, nivel_motivo=nvm,
             modo=modo, modo_automatico=not a.modo, escala_px_m=round(sc, 1), escala_dispersion=round(dsc, 3), toma=toma, eventos=ev, fases=fases, posiciones=pos, base=ba, cadena=cad, salida=sal, marca_real=a.marca)
    tp = tipo.clasificar(M, a.alineacion); cmp_ = referencias.evaluar(M, tp); mj = mejoras.calcular(M, tp, a.linea)
    for o, n in ((M, 'medidas'), (tp, 'tipo'), (cmp_, 'comparativa'), (mj, 'mejoras')): guardar(o, os.path.join(a.out, n + '.json'))
    df.to_csv(os.path.join(a.out, 'kp.csv'), index=False); dibujar(a.out, df); hoja_eventos(a.out, ev, fps, df); hoja_jabalina(a.out, a.video, en, mimg, ch, T, ref, ev, L, sc, sent)
    if sal: dibujar_trayectoria(a.out, sal, g_ref, lambda p: a_referencia(*p, T[ref], T[g_ref]))
    p = max(1, round(fps/30)); g = lambda k, x: ev[k] if ev[k] is not None else x; lon = g('lon', rel - 4*p); ron = g('ron', lon - 6*p); loff = g('loff', ron - 5*p); limp = g('limp', loff - 5*p); im = []
    antes = [('Preparación', rel - 14*p, 'r')] if parado else [('Entrada al impulso', limp, 'l'), ('Cruce', (loff + ron)//2, 'r'), ('Último apoyo derecho', ron, 'r')]
    for tit, f, s in antes + [('Bloqueo (apoya el izquierdo)', lon, 'l'), ('Arco y tirón', (lon + rel)//2, 'l'), ('Salida de la jabalina', rel, 'l'), ('Recuperación', rel + 8*p, 'l')]:
        im.append(dict(frame=int(fr[idx(f)]), titulo=tit, estado='neutro', haces='', mejorar='', bien='', corto='',
                       marcas=[dict(tipo='angulo', puntos=[s + 'hip', s + 'kn', s + 'ank'], texto='rodilla ' + ('izq.' if s == 'l' else 'der.')), dict(tipo='angulo', puntos=['rsh', 'rel', 'rwr'], texto='codo')]))
    guardar(dict(dirs=[os.path.abspath(a.out)], fps=fps, imagenes=im, panel=[im[q]['frame'] for q in ((0, 1, 2, 3) if parado else (1, 2, 3, 5))]), os.path.join(a.out, 'spec_base.json'))
    log(f'Hecho en {time.time() - t0:.0f} s'); print(json.dumps(limpio(dict(medidas={**M, 'salida': sal and {k: x for k, x in sal.items() if k != 'trayectoria'}}, tipo=tp)), ensure_ascii=False)); print()
    for r in cmp_: print(f"{r['estado']:8} {r['medida']}: {r['valor']}  (ref. {r['referencia']})")
    print(); mejoras.imprimir(mj)

if __name__ == '__main__': main()
