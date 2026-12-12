#!/usr/bin/env python3
"""Medidas de un lanzamiento de peso grabado en LATERAL.

Uso: python3 medidas.py DIR [DIR2 ...] --altura 1.80 [--suelta F] [--balon-manual pts.json]
                        [--contenedor D] [--marca M] [--out DIR_SALIDA]

DIR = carpetas creadas por pose.py (se combinan por número de fotograma; la última manda).
--suelta F         fotograma de salida del peso, si la detección automática falla.
--balon-manual     JSON [[frame, x, y], ...] con el centro del peso marcado a mano (píxeles).
--contenedor D     distancia horizontal (m) del peso en la salida al borde interior del
                   contenedor, positiva si sale por delante. Por defecto 0 ± 0,15.
--marca M          marca real medida (m), para comparar.
--ron F --lon F    fotogramas de apoyo del pie derecho en el centro y del izquierdo en el
                   contenedor (mirándolos): añade tiempos de fase, recorrido de la mano, etc.

Escribe medidas.json, series.csv y trayectoria.jpg en --out (por defecto el primer DIR).
"""
import argparse, json, os, sys
import numpy as np, pandas as pd

G = 9.81
# Proporciones del cuerpo respecto a la estatura (Drillis y Contini, recogidas por Winter)
SEG = {('rhip','rkn'): .245, ('lhip','lkn'): .245, ('rkn','rank'): .246, ('lkn','lank'): .246,
       ('rsh','rel'): .186, ('lsh','lel'): .186, ('rel','rwr'): .146, ('lel','lwr'): .146}
OJO_TOBILLO = 0.936 - 0.039     # altura de los ojos menos altura del tobillo
TOBILLO = 0.039                 # altura del tobillo sobre el suelo
MANO = 0.06                     # el centro del peso queda ~6 cm más allá de la muñeca

def cargar(dirs):
    kps, balls, info = [], [], None
    for d in dirs:
        kps.append(pd.read_csv(os.path.join(d, 'kp.csv')))
        p = os.path.join(d, 'balones.csv')
        if os.path.exists(p): balls.append(pd.read_csv(p))
        info = json.load(open(os.path.join(d, 'info.json')))
    kp = pd.concat(kps).drop_duplicates('frame', keep='last').sort_values('frame').set_index('frame')
    b = pd.concat(balls) if balls else pd.DataFrame(columns=['frame','x','y','r','conf'])
    return kp, b.drop_duplicates(['frame','x','y']), info

def P(kp, n, minc=0.4):
    xy = kp[[f'{n}_x', f'{n}_y']].to_numpy(float).copy()
    xy[kp[f'{n}_c'].to_numpy() < minc] = np.nan
    s = pd.DataFrame(xy, index=kp.index).interpolate(limit=3, limit_area='inside')
    s = s.rolling(3, center=True, min_periods=1).median()
    return s.to_numpy()

def ang(a, b, c):
    v1, v2 = a - b, c - b
    cs = (v1*v2).sum(1) / (np.linalg.norm(v1, axis=1)*np.linalg.norm(v2, axis=1))
    return np.degrees(np.arccos(np.clip(cs, -1, 1)))

def escala(kp, H):
    est = {}
    for (p, q), r in SEG.items():
        ok = (kp[f'{p}_c'] > .6) & (kp[f'{q}_c'] > .6)
        if ok.sum() < 5: continue
        L = np.hypot(kp[f'{p}_x'][ok]-kp[f'{q}_x'][ok], kp[f'{p}_y'][ok]-kp[f'{q}_y'][ok])
        est[f'{p}-{q}'] = float(np.percentile(L, 90) / (r*H))
    seg = float(np.median(list(est.values()))) if est else np.nan
    # de pie: rodillas casi rectas y tronco vertical
    sh, hp = (P(kp,'lsh')+P(kp,'rsh'))/2, (P(kp,'lhip')+P(kp,'rhip'))/2
    kr = ang(P(kp,'rhip'), P(kp,'rkn'), P(kp,'rank')); kl = ang(P(kp,'lhip'), P(kp,'lkn'), P(kp,'lank'))
    lean = np.degrees(np.abs(np.arctan2(sh[:,0]-hp[:,0], hp[:,1]-sh[:,1])))
    with np.errstate(all='ignore'):
        eye = np.nanmean(np.stack([P(kp,'leye'), P(kp,'reye'), P(kp,'lear'), P(kp,'rear')]), 0)
    ank = np.nanmean(np.stack([P(kp,'lank'), P(kp,'rank')]), 0)
    up = (kr > 165) & (kl > 165) & (lean < 10)
    dif = (ank[:,1]-eye[:,1])[up]; dif = dif[np.isfinite(dif)]
    pie = float(np.percentile(dif, 90) / (OJO_TOBILLO*H)) if len(dif) >= 3 else np.nan
    vals = [v for v in (seg, pie) if np.isfinite(v)]
    final = float(np.mean(vals)) if vals else np.nan
    spread = float(abs(seg-pie)/final) if len(vals) == 2 else None
    return final, dict(px_por_m=final, por_segmentos=seg, de_pie=pie, fotogramas_de_pie=int(up.sum()),
                       diferencia_relativa=spread, segmentos=est)

def track_balon(b, kp, sc, fps):
    if b.empty: return None
    b = b[b.conf >= 0.15].copy()
    # quitar objetos quietos (conos, balones en el suelo...)
    b['k'] = (b.x//6).astype(int).astype(str) + '_' + (b.y//6).astype(int).astype(str)
    cnt = b.groupby('k').frame.nunique()
    b = b[~b.k.isin(cnt[cnt >= 8].index)]
    if b.empty: return None
    frames = sorted(b.frame.unique()); maxstep = 25*sc/fps   # px por fotograma (peso a menos de 25 m/s)
    chains = []
    for f in frames:
        for _, r in b[b.frame == f].iterrows():
            best = None
            for ch in chains:
                lf, lx, ly = ch[-1]
                if 0 < f-lf <= 3 and np.hypot(r.x-lx, r.y-ly) <= maxstep*(f-lf):
                    if len(ch) >= 2:   # predicción con la velocidad anterior
                        (pf, px, py) = ch[-2]; vx, vy = (lx-px)/(lf-pf), (ly-py)/(lf-pf)
                        err = np.hypot(r.x-(lx+vx*(f-lf)), r.y-(ly+vy*(f-lf)))
                    else: err = np.hypot(r.x-lx, r.y-ly)
                    if best is None or err < best[0]: best = (err, ch)
            if best and best[0] < maxstep: best[1].append((f, r.x, r.y))
            else: chains.append([(f, r.x, r.y)])
    chains = [c for c in chains if len(c) >= 4 and np.sum(np.hypot(np.diff([p[1] for p in c]), np.diff([p[2] for p in c]))) > 0.3*sc]
    if not chains: return None
    return np.array(max(chains, key=len), float)   # la trayectoria más larga

def alcance(v, th, h):
    return v*np.cos(th)/G*(v*np.sin(th) + np.sqrt((v*np.sin(th))**2 + 2*G*h))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dirs', nargs='+'); ap.add_argument('--altura', type=float, required=True)
    ap.add_argument('--suelta', type=int); ap.add_argument('--balon-manual')
    ap.add_argument('--contenedor', type=float); ap.add_argument('--marca', type=float)
    ap.add_argument('--ron', type=int, help='fotograma en que apoya el pie derecho en el centro')
    ap.add_argument('--lon', type=int, help='fotograma en que apoya el pie izquierdo en el contenedor')
    ap.add_argument('--solo-json', action='store_true', help='solo medidas.json, sin imagen ni salida por pantalla')
    ap.add_argument('--out')
    a = ap.parse_args(); H = a.altura; out = a.out or a.dirs[0]; os.makedirs(out, exist_ok=True)
    kp, balls, info = cargar(a.dirs); fps = info['fps_real']
    fr = kp.index.to_numpy(); t = fr / fps
    sc, esc = escala(kp, H)
    if not np.isfinite(sc): sys.exit('No se pudo calcular la escala (pocos puntos fiables).')
    J = {n: P(kp, n) for n in ['nose','lear','rear','leye','reye','lsh','rsh','lel','rel','lwr','rwr','lhip','rhip','lkn','rkn','lank','rank']}
    hip = (J['lhip']+J['rhip'])/2; sh = (J['lsh']+J['rsh'])/2
    ground = float(np.nanpercentile(np.fmax(J['rank'][:,1], J['lank'][:,1]), 95) + TOBILLO*H*sc)
    # sentido del lanzamiento: hacia donde avanza la cadera
    dirx = 1.0 if np.nanmean(hip[-max(3,len(hip)//5):,0]) >= np.nanmean(hip[:max(3,len(hip)//5),0]) else -1.0
    if a.balon_manual:
        ch = np.array(json.load(open(a.balon_manual)), float); fuente = 'marcado a mano'
    else:
        ch = track_balon(balls, kp, sc, fps); fuente = 'detección automática (YOLO)'
    if ch is not None and len(ch) >= 2 and abs(ch[-1,1]-ch[0,1]) > 0.3*sc:
        dirx = float(np.sign(ch[-1,1]-ch[0,1]))   # el peso manda: hacia donde vuela
    S = pd.DataFrame({'frame': fr, 't': t})
    S['rodilla_der'] = ang(J['rhip'], J['rkn'], J['rank']); S['rodilla_izq'] = ang(J['lhip'], J['lkn'], J['lank'])
    S['cadera_der'] = ang(J['rsh'], J['rhip'], J['rkn']); S['cadera_izq'] = ang(J['lsh'], J['lhip'], J['lkn'])
    S['codo_der'] = ang(J['rsh'], J['rel'], J['rwr'])
    S['tronco_incl'] = np.degrees(np.arctan2(dirx*(sh[:,0]-hip[:,0]), hip[:,1]-sh[:,1]))  # + = hacia delante
    S['altura_cadera_m'] = (ground - hip[:,1]) / sc
    S['avance_cadera_m'] = dirx*hip[:,0]/sc - np.nanmin(dirx*hip[:,0]/sc)
    fe = J['rwr'] - J['rel']; fe = fe/np.linalg.norm(fe, axis=1, keepdims=True)
    hand = J['rwr'] + fe*MANO*sc
    S['mano_x_m'] = dirx*hand[:,0]/sc; S['mano_y_m'] = (ground - hand[:,1])/sc
    dt = np.gradient(t)
    S['vel_mano_ms'] = np.hypot(np.gradient(hand[:,0])/dt, np.gradient(hand[:,1])/dt) / sc
    for side in ('r','l'):
        an = J[f'{side}ank']; v = np.hypot(np.gradient(an[:,0])/dt, np.gradient(an[:,1])/dt)/sc
        S[f'apoyo_{"der" if side=="r" else "izq"}'] = (v < 0.8) & (an[:,1] > ground - (TOBILLO*H + 0.12)*sc)
    # apoyos: intervalos
    def tramos(col):
        m = S[col].to_numpy(); res = []; st = None
        for i, x in enumerate(m):
            if x and st is None: st = i
            if (not x or i == len(m)-1) and st is not None:
                en = i if x else i-1
                if en - st >= 1: res.append([int(fr[st]), int(fr[en]), round(float(t[st]),3), round(float(t[en]),3)])
                st = None
        return res
    R = dict(info=info, escala=esc, sentido='izquierda→derecha' if dirx > 0 else 'derecha→izquierda',
             suelo_px=ground, apoyos_der=tramos('apoyo_der'), apoyos_izq=tramos('apoyo_izq'))
    # ---- peso en vuelo
    rel = None
    if ch is not None and len(ch) >= 3:
        n = min(len(ch), max(6, int(0.35*fps)))
        c = ch[:n]; tc = c[:,0]/fps
        X = dirx*c[:,1]/sc; Y = (ground - c[:,2])/sc
        px = np.polyfit(tc, X, 1); py = np.polyfit(tc, Y, 2)
        g_est = -2*py[0]
        # ajuste con g fija (más robusto con pocos puntos)
        A = np.vstack([np.ones_like(tc), tc]).T; yy = Y + 0.5*G*tc**2
        cy, *_ = np.linalg.lstsq(A, yy, rcond=None)
        resid = float(np.sqrt(np.mean((A@cy - 0.5*G*tc**2 - Y)**2)))
        # salida: momento en que la trayectoria del peso coincide con la mano
        f0 = int(ch[0,0])
        R_dist = {}
        if a.suelta is not None: fs = a.suelta
        else:
            cand = [f for f in fr if f0-int(0.4*fps) <= f <= f0]
            dd = []
            for f in cand:
                i = int(np.where(fr == f)[0][0]); tt = f/fps
                bx = np.polyval(px, tt); by = cy[0] + cy[1]*tt - 0.5*G*tt**2
                dd.append(np.hypot(bx - S.mano_x_m[i], by - S.mano_y_m[i]))
            dd = np.array(dd)
            # salida = último fotograma en que el peso (según su trayectoria) aún está en la mano
            # (centro del peso a menos de ~0,30 m de la muñeca + mano); si no, el más cercano
            cerca = [f for f, x in zip(cand, dd) if x <= 0.30]
            fs = int(cerca[-1]) if cerca else (int(cand[int(np.nanargmin(dd))]) if cand else f0)
            R_dist = {int(f): round(float(x), 3) for f, x in zip(cand, dd)}
        ts = fs/fps
        vx = px[0]; vy = cy[1] - G*ts
        v = float(np.hypot(vx, vy)); th = float(np.degrees(np.arctan2(vy, vx)))
        i_s = int(np.argmin(np.abs(fr - fs)))
        # suelo en el momento de la salida (más fiable que el global si hay perspectiva)
        w = slice(max(0, i_s-3), i_s+4)
        g_loc = np.nanmax(np.fmax(J['rank'][w,1], J['lank'][w,1])) + TOBILLO*H*sc
        corr = (g_loc - ground)/sc if np.isfinite(g_loc) else 0.0
        h = float(cy[0] + cy[1]*ts - 0.5*G*ts**2 + corr)
        sig_v = max(0.03 if n >= 6 else 0.045, 2*resid/ max(0.2, (tc[-1]-tc[0])) / max(v, 1e-6))
        rel = dict(fuente=fuente, puntos_usados=int(n), fotograma_salida=fs, t_salida=round(ts,3),
                   v=round(v,2), angulo=round(th,1), altura=round(h,2),
                   altura_mano=round(float(S.mano_y_m[i_s] + corr),2), suelo_salida_px=round(float(g_loc),1), vel_mano_al_soltar=round(float(S.vel_mano_ms[i_s]),2),
                   g_estimada=round(float(g_est),2), residuo_m=round(resid,3), incert_v_rel=round(sig_v,3))
        k = G / g_est if g_est > 0 else np.nan
        if n < 8: rel['g_estimada'] = None      # con pocos puntos no dice nada
        elif np.isfinite(k) and abs(np.sqrt(k)-1) > 0.25:
            rel['aviso_fps'] = (f'La gravedad sale {g_est:.2f} m/s² en vez de 9,81: el tiempo o la escala están mal. '
                                f'Si es cámara lenta, los fps reales serían unas {np.sqrt(k):.1f} veces los usados.')
        if a.suelta is None: rel['dist_mano_peso_m'] = R_dist
        R['trayectoria_px'] = ch[:n].tolist(); R['ajuste'] = dict(px=list(map(float,px)), cy=list(map(float,cy)), dirx=dirx, sc=sc, ground=ground, fps=fps)
    else:
        # sin peso detectado: usar la mano en los 3 fotogramas antes del máximo de velocidad
        i_s = int(a.suelta and np.argmin(np.abs(fr-a.suelta)) or np.nanargmax(S.vel_mano_ms.to_numpy()))
        sl = slice(max(0, i_s-3), i_s+1)
        vx = np.polyfit(t[sl], S.mano_x_m.to_numpy()[sl], 1)[0]; vy = np.polyfit(t[sl], S.mano_y_m.to_numpy()[sl], 1)[0]
        v = float(np.hypot(vx, vy)); th = float(np.degrees(np.arctan2(vy, vx))); h = float(S.mano_y_m[i_s])
        rel = dict(fuente='solo la mano (no se detectó el peso en vuelo): poco fiable', fotograma_salida=int(fr[i_s]),
                   t_salida=round(float(t[i_s]),3), v=round(v,2), angulo=round(th,1), altura=round(h,2), incert_v_rel=0.08)
    avisos = []
    if not (15 <= rel['angulo'] <= 50): avisos.append('Ángulo de salida fuera de lo normal (15–50°): revisa que la toma sea lateral y la salida esté bien localizada.')
    if rel['v'] < 6 or rel['v'] > 16: avisos.append('Velocidad fuera de lo normal (6–16 m/s): revisa los fps reales y la escala.')
    if not (1.6 <= rel['altura'] <= 2.6): avisos.append('Altura de salida fuera de lo normal (1,6–2,6 m): revisa la escala y el suelo.')
    if esc.get('diferencia_relativa') and esc['diferencia_relativa'] > 0.08: avisos.append('Las dos escalas (segmentos y de pie) difieren más de un 8 %.')
    rel['avisos'] = avisos
    R['salida'] = rel
    # ---- datos de fase (si se dan R-on / L-on)
    fz = {}
    idx = lambda f: int(np.argmin(np.abs(fr - f)))
    i_rel = idx(rel['fotograma_salida'])
    if a.ron is not None and a.lon is not None:
        fz['t_Ron_Lon'] = round((a.lon - a.ron)/fps, 3)
    if a.lon is not None:
        il = idx(a.lon)
        fz['t_Lon_salida'] = round((rel['fotograma_salida'] - a.lon)/fps, 3)
        hx, hy = S.mano_x_m.to_numpy()[il:i_rel+1], S.mano_y_m.to_numpy()[il:i_rel+1]
        ok = np.isfinite(hx) & np.isfinite(hy)
        fz['recorrido_mano_m'] = round(float(np.sum(np.hypot(np.diff(hx[ok]), np.diff(hy[ok])))), 2)
        for c in ('rodilla_der', 'rodilla_izq', 'tronco_incl', 'altura_cadera_m', 'codo_der'):
            fz[f'{c}_en_Lon'] = round(float(S[c].iloc[il]), 2)
            fz[f'{c}_en_salida'] = round(float(S[c].iloc[i_rel]), 2)
        fz['rodilla_izq_min_Lon_a_salida'] = round(float(np.nanmin(S.rodilla_izq.iloc[il:i_rel+1])), 1)
    if a.ron is not None:
        ir = idx(a.ron); hasta = idx(a.lon) if a.lon is not None else i_rel
        fz['rodilla_der_en_Ron'] = round(float(S.rodilla_der.iloc[ir]), 1)
        hc = S.altura_cadera_m.to_numpy()[ir:hasta+1]
        fz['subida_cadera_antes_de_Lon_m'] = round(float(hc[-1] - np.nanmin(hc)), 3)
    R['fases'] = fz
    # ---- caída estimada
    v, th, h = rel['v'], np.radians(rel['angulo']), rel['altura']
    d0 = a.contenedor if a.contenedor is not None else 0.0; sd = 0.05 if a.contenedor is not None else 0.15
    rng = np.random.default_rng(1); N = 20000
    vv = rng.normal(v, v*rel['incert_v_rel'], N); tt = np.radians(rng.normal(rel['angulo'], 2.5, N))
    hh = rng.normal(h, 0.05, N); dd = rng.normal(d0, sd, N)
    M = alcance(vv, tt, hh) + dd
    base = alcance(v, th, h) + d0
    R['caida'] = dict(marca_estimada=round(float(base),2), mediana=round(float(np.median(M)),2),
                      intervalo_90=[round(float(np.percentile(M,5)),2), round(float(np.percentile(M,95)),2)],
                      contenedor_supuesto=d0, marca_real=a.marca,
                      diferencia_con_real=None if a.marca is None else round(float(base-a.marca),2))
    th_opt = float(np.degrees(np.arcsin(1/np.sqrt(2 + 2*G*h/max(v,1e-6)**2))))
    R['y_si'] = {'+0,5 m/s': round(float(alcance(v+.5,th,h)-alcance(v,th,h)),2),
                 '+1 m/s': round(float(alcance(v+1,th,h)-alcance(v,th,h)),2),
                 '-3°': round(float(alcance(v,th-np.radians(3),h)-alcance(v,th,h)),2),
                 '+3°': round(float(alcance(v,th+np.radians(3),h)-alcance(v,th,h)),2),
                 '+10 cm altura': round(float(alcance(v,th,h+.1)-alcance(v,th,h)),2),
                 'angulo_optimo_teorico': round(th_opt,1)}
    R['referencia_altura_salida'] = [round(1.15*H,2), round(1.22*H,2)]
    S.round(3).to_csv(os.path.join(out, 'series.csv'), index=False)
    json.dump(R, open(os.path.join(out, 'medidas.json'), 'w'), indent=1, ensure_ascii=False, default=float)
    if a.solo_json: return
    dibujar(out, a.dirs, R, rel, sc, ground, dirx, fps)
    print(json.dumps({k: R[k] for k in ('escala','sentido','apoyos_der','apoyos_izq','salida','fases','caida','y_si')}, indent=1, ensure_ascii=False, default=float))

def dibujar(out, dirs, R, rel, sc, ground, dirx, fps):
    from PIL import Image, ImageDraw, ImageFont
    fs = rel['fotograma_salida']
    path = None
    for d in [out] + dirs[::-1]:
        for p in (os.path.join(d, 'esqueleto', f'p_{fs:04d}.jpg'), os.path.join(d, 'esqueleto', f'p_{fs:03d}.jpg')):
            if os.path.exists(p): path = p; break
        if path: break
    if not path: return
    im = Image.open(path).convert('RGB'); W, Hh = im.size; dr = ImageDraw.Draw(im)
    fnt = ImageFont.truetype(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fuentes', 'DejaVuSans-Bold.ttf'), max(14, W//34))
    if 'ajuste' in R:
        A = R['ajuste']; px, cy = A['px'], A['cy']
        for f, x, y in R['trayectoria_px']: dr.ellipse([x-5, y-5, x+5, y+5], outline=(255,0,255), width=2)
        pts = []
        for tt in np.linspace(fs/fps, fs/fps + 1.2, 80):
            X = np.polyval(px, tt); Y = cy[0] + cy[1]*tt - 0.5*G*tt**2
            if Y < 0: break
            pts.append((dirx*X*sc, ground - Y*sc))
        if len(pts) > 1: dr.line(pts, fill=(255,0,255), width=3)
    if 'ajuste' in R:
        tt = fs/fps; x0 = dirx*np.polyval(R['ajuste']['px'], tt)*sc
        ground = rel.get('suelo_salida_px', ground); y0 = ground - rel['altura']*sc
        dr.line([(x0, ground), (x0, y0)], fill=(0,255,0), width=3)
        dr.line([(x0-15, ground), (x0+15, ground)], fill=(0,255,0), width=3)
        L = 0.8*sc; th = np.radians(rel['angulo'])
        dr.line([(x0, y0), (x0 + dirx*L, y0)], fill=(255,255,255), width=2)
        dr.line([(x0, y0), (x0 + dirx*L*np.cos(th), y0 - L*np.sin(th))], fill=(255,0,255), width=3)
        dr.text((x0 + dirx*12 - (0 if dirx > 0 else 160), y0 - 0.25*sc), f"{rel['angulo']:.0f}°", font=fnt, fill=(255,0,255), stroke_width=2, stroke_fill=(0,0,0))
        dr.text((x0 - dirx*10 - (170 if dirx > 0 else 0), (y0+ground)/2), f"h = {rel['altura']:.2f} m", font=fnt, fill=(0,255,0), stroke_width=2, stroke_fill=(0,0,0))
    c = R['caida']
    txt = f"v = {rel['v']:.1f} m/s   ángulo = {rel['angulo']:.0f}°   h = {rel['altura']:.2f} m\nCaída estimada: {c['marca_estimada']:.2f} m  ({c['intervalo_90'][0]:.1f}–{c['intervalo_90'][1]:.1f})"
    dr.rectangle([0, Hh - 2.6*fnt.size - 10, W, Hh], fill=(0,0,0))
    dr.multiline_text((8, Hh - 2.6*fnt.size - 4), txt, font=fnt, fill=(255,255,255), spacing=6)
    im.save(os.path.join(out, 'trayectoria.jpg'), quality=92)

if __name__ == '__main__':
    main()
