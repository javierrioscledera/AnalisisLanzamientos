#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compara lanzamientos ya analizados con analizar.py.

  python comparar.py par A B OUT [--sinc inicio|apoyos|salida] [--lento 4] [--limpio]
      A y B son carpetas de analizar.py. Deja en OUT comparacion.mp4 (uno al lado del otro), momentos.jpg y comparacion.json.
      inicio: empiezan (0,7 s antes de soltar) y terminan (salida) a la vez. apoyos: además coinciden L-off, R-on y L-on, para ver posiciones.
      salida: los dos a su velocidad real, alineados en la salida, para ver quién va más lento en cada fase.
  python comparar.py historial CARPETA
      Reúne todos los análisis que haya dentro, en historial.csv, y enseña la tabla.
"""
import argparse, csv, glob, json, os
import cv2, numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

AQUI = os.path.dirname(os.path.abspath(__file__))
EV = [('inicio', 'Entrada'), ('loff', 'Despega el izquierdo'), ('ron', 'Apoyo derecho en el centro'), ('lon', 'Apoyo izquierdo: posición de fuerza'), ('suelta', 'Salida')]
# medida, ruta, unidad, decimales y margen por debajo del cual no hay diferencia clara
MED = [('R-on → L-on', ('fases', 't_Ron_Lon'), 's', 2, .03), ('L-on → salida', ('fases', 't_Lon_salida'), 's', 2, .03), ('Vuelo', ('eventos', 'vuelo_s'), 's', 2, .03),
       ('Rodilla derecha en L-on', ('fases', 'rodilla_der_en_Lon'), '°', 0, 8), ('Rodilla izquierda en L-on', ('fases', 'rodilla_izq_en_Lon'), '°', 0, 8),
       ('Rodilla izquierda en la salida', ('fases', 'rodilla_izq_en_salida'), '°', 0, 8), ('Tronco en L-on', ('fases', 'tronco_incl_en_Lon'), '°', 0, 6),
       ('Subida de cadera antes de L-on', ('fases', 'subida_cadera_antes_de_Lon_m'), ' m', 2, .03), ('Recorrido de la mano', ('fases', 'recorrido_mano_m'), ' m', 2, .1),
       ('Velocidad de salida', ('salida', 'v'), ' m/s', 1, .4), ('Ángulo de salida', ('salida', 'angulo'), '°', 1, 2.5), ('Altura de salida', ('salida', 'altura'), ' m', 2, .08),
       ('Marca real', ('marca_real',), ' m', 2, .05)]

def leer(p, d=None):
    try: return json.load(open(p, encoding='utf8'))
    except OSError: return d

def medidas(d):
    """medidas.json de peso con lo que necesita esta comparación (eventos, fps, toma, marca)."""
    M = leer(os.path.join(d, 'medidas.json')); E = leer(os.path.join(d, 'eventos.json'), {})
    if not M: return None
    c = M.get('caida') or {}; M['eventos'] = E; M['fps_real'] = (M.get('info') or {}).get('fps_real') or 30
    M['toma'] = dict(lateral=c.get('valida', True) is not False and not (M.get('salida') or {}).get('no_fiable'))
    M['marca_real'] = c.get('marca_real'); M['video'] = (M.get('info') or {}).get('video', d); return M

def dato(M, ruta):
    for k in ruta: M = M.get(k) if isinstance(M, dict) else None
    return None if M is None or M != M else M

def fiable(M, ruta):
    """Velocidad y ángulo solo valen en lateral y sin avisos; con menos de un fotograma de margen no hay diferencia."""
    return ruta[0] != 'salida' or bool(M['toma'].get('lateral') and M.get('salida') and not M['salida'].get('avisos'))

def nudos(Ms, sinc):
    """Fotogramas que se hacen coincidir. Un apoyo que falte, o que en uno de los dos vaya en otro orden (sin vuelo, L-off puede ser posterior a R-on), no se usa."""
    N = [[int(M['eventos']['suelta'] - .7*M['fps_real'])] for M in Ms]; fin = [M['eventos']['suelta'] for M in Ms]
    for k in ('ron', 'lon', 'loff') if sinc == 'apoyos' else ():
        v = [M['eventos'].get(k) for M in Ms]
        if None in v: continue
        P = [sorted(n + [x]) for n, x in zip(N, v)]
        if all(n[0] < x < f for n, x, f in zip(N, v, fin)) and len({p.index(x) for p, x in zip(P, v)}) == 1 and all(len(set(p)) == len(p) for p in P): N = P
    return [n + [f] for n, f in zip(N, fin)]

class Tiro:
    def __init__(s, d, limpio):
        s.d, s.M = d, medidas(d); s.kp = pd.read_csv(os.path.join(d, 'kp.csv')); s.f = s.kp.frame.to_numpy(int); s.limpio = limpio
        xs, ys = s.kp.filter(regex='_x$').to_numpy(), s.kp.filter(regex='_y$').to_numpy(); q = max(3, len(s.f)//15)
        liso = lambda x: pd.Series(x).rolling(q, center=True, min_periods=1).mean().to_numpy()
        s.cx, s.pies, s.alto = liso(np.median(xs, 1)), liso(ys.max(1)), float(np.percentile(np.ptp(ys, axis=1), 80))
    def vista(s, f, W, H):
        j = int(np.argmin(np.abs(s.f - f))); im = cv2.imread(os.path.join(s.d, 'esqueleto', f'{"f" if s.limpio else "p"}_{s.f[j]:04d}.jpg'))
        z = H*.62/s.alto; A = np.float32([[z, 0, W/2 - s.cx[j]*z], [0, z, H*.9 - s.pies[j]*z]]); return cv2.warpAffine(im, A, (W, H), flags=cv2.INTER_AREA if z < 1 else cv2.INTER_LINEAR), int(s.f[j])

def tipo_txt(T):
    """Resumen del tipo de lanzador de peso (tipo.json) en una línea."""
    if not T: return None
    return ', '.join(f"{k} {T[k]['valor']}" for k in ('final', 'empuje', 'direccion') if T.get(k) and 'indeterm' not in T[k]['valor']) or None

def rotulo(im, lineas, color=(255, 255, 255)):
    P = Image.fromarray(im[..., ::-1]); d = ImageDraw.Draw(P); f = ImageFont.truetype(os.path.join(AQUI, 'fuentes', 'DejaVuSans-Bold.ttf'), 19)
    for i, t in enumerate(lineas): d.text((10, 8 + 26*i), t, font=f, fill=color, stroke_width=3, stroke_fill=(0, 0, 0))
    return np.array(P)[..., ::-1].copy()

def par(a):
    os.makedirs(a.out, exist_ok=True); T = [Tiro(a.a, a.limpio), Tiro(a.b, a.limpio)]; nom = [os.path.basename(os.path.normpath(x)) for x in (a.a, a.b)]; n = lambda x, d: f'{x:.{d}f}'.replace('.', ',')
    N = nudos([t.M for t in T], a.sinc)
    fps = [t.M['fps_real'] for t in T]; dur = [(k[-1] - k[0])/f for k, f in zip(N, fps)]; W, H = 480, 640
    # tiempo común: el de la media de los dos (o el real si solo se alinea la salida)
    if a.sinc == 'salida': tc = np.arange(-max(dur) - .2, .4, 1/(30*a.lento)); F = [k[-1] + tc*f for k, f in zip(N, fps)]
    else:
        K = [(np.array(k) - k[0])/f for k, f in zip(N, fps)]; C = (K[0] + K[1])/2; tc = np.arange(-.2, C[-1] + .4, 1/(30*a.lento))
        F = [np.interp(tc, C, k) + np.where(tc < 0, tc, 0)*f + np.where(tc > C[-1], tc - C[-1], 0)*f for k, f in zip(N, fps)]
    v = cv2.VideoWriter(os.path.join(a.out, 'comparacion.mp4'), cv2.VideoWriter_fourcc(*'mp4v'), 30, (2*W, H))
    def fase(t, f): e = t.M['eventos']; return next((x for k, x in reversed(EV) if e.get(k) is not None and f >= e[k]), 'Entrada')
    for x in zip(*F):
        c = []
        for t, f, q, k, nm in zip(T, x, fps, N, nom): im, fr = t.vista(f, W, H); c.append(rotulo(im, [nm, f'{n((fr - k[-1])/q, 2)} s', fase(t, fr)]))
        v.write(np.hstack(c))
    v.release(); filas = []
    for k, tit in EV:
        fr = [int(t.M['eventos']['suelta'] - .7*t.M['fps_real']) if k == 'inicio' else t.M['eventos'].get(k) for t in T]
        if None in fr: continue
        filas.append(np.hstack([rotulo(t.vista(x, W, H)[0], [nm, tit]) for t, x, nm in zip(T, fr, nom)]))
    cv2.imwrite(os.path.join(a.out, 'momentos.jpg'), cv2.resize(np.hstack([np.vstack(np.split(x, 2, axis=1)) for x in filas]), None, fx=.7, fy=.7, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 88])
    R = []
    for t, r, u, d, mg in MED:
        p, q = (dato(x.M, r) if fiable(x.M, r) else None for x in T)
        if p is None and q is None: continue
        mg = max(mg, 1/min(fps)) if u == 's' else mg; dif = None if None in (p, q) else round(q - p, 3)
        R.append(dict(medida=t, a=p, b=q, diferencia=dif, clara=dif is not None and abs(dif) >= mg))
        s = lambda x: '–' if x is None else n(x, d) + (' s' if u == 's' else u)
        print(f'{t:42}{s(p):>16}{s(q):>16}   ' + ('' if dif is None else ('+' if dif > 0 else '') + n(dif, d) if R[-1]['clara'] else 'sin diferencia clara'))
    tp = [tipo_txt(leer(os.path.join(x, 'tipo.json'))) for x in (a.a, a.b)]; print('Tipo:', ' / '.join(map(str, tp)))
    json.dump(dict(a=nom[0], b=nom[1], sincronizado=a.sinc, dudosos=[bool(x.M['eventos'].get('dudoso')) for x in T], tipos=tp, medidas=R), open(os.path.join(a.out, 'comparacion.json'), 'w', encoding='utf8'), ensure_ascii=False, indent=1)

def historial(a):
    L = []
    for p in glob.glob(os.path.join(a.carpeta, '**', 'medidas.json'), recursive=True):
        d = os.path.dirname(p)
        if not os.path.exists(os.path.join(d, 'eventos.json')) or 'fases' not in (leer(p) or {}): continue
        M = medidas(d)
        f = dict(lanzamiento=os.path.relpath(d, a.carpeta), analizado=pd.Timestamp(os.path.getmtime(p), unit='s').strftime('%Y-%m-%d'), video=os.path.basename(str(M['video'])),
                 lanzamiento_tipo=M['eventos'].get('tipo'), tipo=tipo_txt(leer(os.path.join(d, 'tipo.json'))), dudoso='sí' if M['eventos'].get('dudoso') else 'no')
        f.update({t: dato(M, r) if fiable(M, r) else None for t, r, *_ in MED}); L.append(f)
    if not L: raise SystemExit('No hay análisis de peso en esa carpeta.')
    df = pd.DataFrame(L).sort_values(['analizado', 'lanzamiento']); p = os.path.join(a.carpeta, 'historial.csv'); df.to_csv(p, index=False, sep=';', decimal=',', encoding='utf-8-sig', quoting=csv.QUOTE_MINIMAL)
    print(df.dropna(axis=1, how='all').to_string(index=False)); print('Guardado en', p)
    print('Tipos:', ', '.join(f'{k} ({v})' for k, v in df.tipo.value_counts().items()))

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); s = ap.add_subparsers(dest='que', required=True); p = s.add_parser('par')
    for k in ('a', 'b', 'out'): p.add_argument(k)
    p.add_argument('--sinc', choices=['inicio', 'apoyos', 'salida'], default='inicio'); p.add_argument('--lento', type=float, default=4); p.add_argument('--limpio', action='store_true')
    h = s.add_parser('historial'); h.add_argument('carpeta'); a = ap.parse_args(); (par if a.que == 'par' else historial)(a)
