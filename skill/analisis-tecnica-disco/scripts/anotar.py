#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Imágenes anotadas: cada fotograma con el esqueleto, qué está haciendo el lanzador y qué mejorar.

Uso: python3 anotar.py spec.json SALIDA_DIR

spec.json:
{
 "dirs": ["carpeta_pose", ...],          # carpetas de pose.py (para kp.csv y esqueleto/)
 "fps": 240,                              # fps reales (para el tiempo que se muestra)
 "imagenes": [
  {"frame": 412, "titulo": "Apoyo del pie derecho en el centro",
   "estado": "mejorar",                   # "mejorar" (rojo), "bien" (verde) o "neutro" (gris)
   "haces": "Qué está haciendo, en 1-3 frases.",
   "mejorar": "Qué debería hacer y una idea para pensar al lanzar.",   # o "bien": "Lo que está bien"
   "corto": "Texto muy corto para el panel de 4 fases (opcional)",
   "marcas": [
     {"tipo": "angulo", "puntos": ["rhip","rkn","rank"], "texto": "rodilla"},   # calcula y dibuja el ángulo
     {"tipo": "circulo", "en": "rank", "texto": "pie derecho"},
     {"tipo": "flecha", "de": "lhip", "a": [x, y], "texto": "cadera adelante"},  # a: punto o nombre
     {"tipo": "linea", "de": "lsh", "a": "rsh", "texto": "hombros"},
     {"tipo": "vertical", "en": "rhip"}                                          # línea vertical de referencia
   ]}
 ],
 "panel": [412, 430, 455, 470]            # fotogramas del panel resumen de 4 fases (opcional)
}
Puntos: nose, leye, reye, lear, rear, lsh, rsh, lel, rel, lwr, rwr, lhip, rhip, lkn, rkn, lank, rank.
"""
import json, os, re, sys
import numpy as np, pandas as pd
from PIL import Image, ImageDraw, ImageFont

FB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fuentes', 'DejaVuSans-Bold.ttf')
FR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fuentes', 'DejaVuSans.ttf')
COL = {'mejorar': (200, 30, 30), 'bien': (20, 140, 60), 'neutro': (90, 90, 90)}

def fuente(p, s): return ImageFont.truetype(p, s)

def wrap(dr, txt, f, w):
    out = []
    for par in txt.split('\n'):
        line = ''
        for word in par.split():
            t = (line + ' ' + word).strip()
            if dr.textlength(t, font=f) <= w: line = t
            else: out.append(line); line = word
        out.append(line)
    return out

def cargar(dirs):
    kp = pd.concat([pd.read_csv(os.path.join(d, 'kp.csv')) for d in dirs]).drop_duplicates('frame', keep='last').set_index('frame')
    return kp

def punto(kp, f, p):
    if isinstance(p, (list, tuple)): return np.array(p, float)
    return np.array([kp.loc[f, f'{p}_x'], kp.loc[f, f'{p}_y']], float)

def frame_img(dirs, f):
    for d in dirs[::-1]:
        for p in (os.path.join(d, 'esqueleto', f'p_{f:04d}.jpg'), os.path.join(d, 'esqueleto', f'p_{f:03d}.jpg')):
            if os.path.exists(p): return Image.open(p).convert('RGB')
    raise FileNotFoundError(f'No hay imagen de esqueleto para el fotograma {f}')

def recorte(kp, frames, W, H):
    xs, ys = [], []
    for f in frames:
        for n in ['nose','lsh','rsh','lwr','rwr','lhip','rhip','lank','rank','lkn','rkn']:
            if kp.loc[f, f'{n}_c'] > .3: xs.append(kp.loc[f, f'{n}_x']); ys.append(kp.loc[f, f'{n}_y'])
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    bh = y1 - y0; m = 0.35*bh
    x0, x1, y0, y1 = x0-m, x1+m, y0-0.45*bh, y1+0.25*bh
    # proporción vertical 3:4 como mínimo
    if (x1-x0) < 0.75*(y1-y0):
        c = (x0+x1)/2; w = 0.75*(y1-y0); x0, x1 = c-w/2, c+w/2
    return [int(max(0, x0)), int(max(0, y0)), int(min(W, x1)), int(min(H, y1))]

def marcas(dr, kp, f, ms, k, ox, oy, fs):
    fnt = fuente(FB, fs)
    T = lambda p: tuple(((p - [ox, oy]) * k).tolist())
    def etiqueta(xy, txt, col):
        x, y = xy
        dr.text((x+8, y-fs-4), txt, font=fnt, fill=col, stroke_width=3, stroke_fill=(0, 0, 0))
    for m in ms or []:
        t = m['tipo']; col = tuple(m.get('color', (255, 60, 200)))
        if t == 'angulo':
            a, b, c = (punto(kp, f, p) for p in m['puntos'])
            v1, v2 = a-b, c-b
            angd = np.degrees(np.arccos(np.clip(v1@v2/np.linalg.norm(v1)/np.linalg.norm(v2), -1, 1)))
            r = 0.35*min(np.linalg.norm(v1), np.linalg.norm(v2))*k
            a1, a2 = np.degrees(np.arctan2(v1[1], v1[0])), np.degrees(np.arctan2(v2[1], v2[0]))
            sw = (a2 - a1 + 180) % 360 - 180          # barrido corto (ángulo interior)
            lo, hi = (a1, a1 + sw) if sw >= 0 else (a2, a2 - sw)
            B = T(b); dr.arc([B[0]-r, B[1]-r, B[0]+r, B[1]+r], lo, hi, fill=col, width=4)
            etiqueta(B, f"{m.get('texto','')} {angd:.0f}°".strip(), col)
        elif t == 'circulo':
            p = T(punto(kp, f, m['en'])); r = m.get('r', 28)
            dr.ellipse([p[0]-r, p[1]-r, p[0]+r, p[1]+r], outline=col, width=4)
            if m.get('texto'): etiqueta((p[0]+r, p[1]), m['texto'], col)
        elif t in ('flecha', 'linea'):
            p, q = T(punto(kp, f, m['de'])), T(punto(kp, f, m['a']))
            dr.line([p, q], fill=col, width=5)
            if t == 'flecha':
                d = np.array(q) - np.array(p); d = d/ (np.linalg.norm(d)+1e-9); n = np.array([-d[1], d[0]])
                tip = np.array(q); s = 20
                dr.polygon([tuple(tip), tuple(tip - s*d + 0.6*s*n), tuple(tip - s*d - 0.6*s*n)], fill=col)
            if m.get('texto'): etiqueta(q, m['texto'], col)
        elif t == 'vertical':
            p = T(punto(kp, f, m['en']))
            dr.line([(p[0], p[1]-300), (p[0], p[1]+300)], fill=(255, 255, 255), width=2)

def ficha(spec, kp, it, idx, box, out, fps):
    f = it['frame']; im = frame_img(spec['dirs'], f).crop(box)
    k = 900 / im.height; im = im.resize((int(im.width*k), 900), Image.LANCZOS)
    dr = ImageDraw.Draw(im); marcas(dr, kp, f, it.get('marcas'), k, box[0], box[1], 26)
    PW = 560; C = Image.new('RGB', (im.width + PW, 900), 'white'); C.paste(im, (0, 0))
    d = ImageDraw.Draw(C); x = im.width + 24; w = PW - 44; y = 22
    est = it.get('estado', 'neutro'); col = COL.get(est, COL['neutro'])
    d.rectangle([im.width, 0, C.width, 10], fill=col)
    ft, fh, fb = fuente(FB, 30), fuente(FB, 23), fuente(FR, 22)
    d.text((x, y), f'{idx}.', font=ft, fill=col); y0 = y
    for l in wrap(d, it['titulo'], ft, w - 40): d.text((x + 40, y), l, font=ft, fill='black'); y += 38
    d.text((x, y + 2), f'Fotograma {f}  ·  {f/fps:.2f} s'.replace('.', ','), font=fb, fill=(110, 110, 110)); y += 46
    def bloque(tit, txt, c):
        nonlocal y
        d.text((x, y), tit, font=fh, fill=c); y += 32
        for l in wrap(d, txt, fb, w): d.text((x, y), l, font=fb, fill=(30, 30, 30)); y += 29
        y += 18
    if it.get('haces'): bloque('Qué estás haciendo', it['haces'], (40, 40, 40))
    if it.get('mejorar'): bloque('Qué mejorar', it['mejorar'], COL['mejorar'])
    if it.get('bien'): bloque('Bien', it['bien'], COL['bien'])
    d.text((x, 900 - 36), 'Amarillo = lado derecho · Azul = lado izquierdo', font=fuente(FR, 18), fill=(130, 130, 130))
    slug = re.sub(r'[^a-z0-9]+', '_', it['titulo'].lower().translate(str.maketrans('áéíóúñü', 'aeiounu'))).strip('_')[:40]
    p = os.path.join(out, f'{idx:02d}_{slug}.jpg'); C.save(p, quality=90); return p

def panel(spec, kp, box, out, fps):
    items = {it['frame']: it for it in spec['imagenes']}
    tiles = []
    for n, f in enumerate(spec['panel'], 1):
        it = items.get(f, {'titulo': f'Fotograma {f}', 'estado': 'neutro'})
        im = frame_img(spec['dirs'], f).crop(box); k = 640 / im.height
        im = im.resize((int(im.width*k), 640), Image.LANCZOS)
        dr = ImageDraw.Draw(im); marcas(dr, kp, f, it.get('marcas'), k, box[0], box[1], 20)
        T = Image.new('RGB', (im.width, 640 + 150), 'white'); T.paste(im, (0, 150)); d = ImageDraw.Draw(T)
        col = COL.get(it.get('estado', 'neutro')); d.rectangle([0, 0, T.width, 8], fill=col)
        ft, fs = fuente(FB, 22), fuente(FR, 19); y = 14
        for l in wrap(d, f"{n}. {it['titulo']}  [" + f"{f/fps:.2f}".replace('.', ',') + " s]", ft, T.width - 16)[:2]: d.text((8, y), l, font=ft, fill='black'); y += 28
        for l in wrap(d, it.get('corto', ''), fs, T.width - 16)[:3]: d.text((8, y), l, font=fs, fill=col); y += 24
        tiles.append(T)
    Wt = sum(t.width for t in tiles); P = Image.new('RGB', (Wt, tiles[0].height), 'white'); x = 0
    for t in tiles: P.paste(t, (x, 0)); x += t.width
    p = os.path.join(out, '00_resumen_4_fases.jpg'); P.save(p, quality=90); return p

def main():
    spec = json.load(open(sys.argv[1], encoding='utf8')); out = sys.argv[2]; os.makedirs(out, exist_ok=True)
    kp = cargar(spec['dirs']); fps = spec.get('fps', 30)
    im0 = frame_img(spec['dirs'], spec['imagenes'][0]['frame'])
    frames = [it['frame'] for it in spec['imagenes']] + spec.get('panel', [])
    box = recorte(kp, frames, *im0.size)
    paths = [ficha(spec, kp, it, i, box, out, fps) for i, it in enumerate(spec['imagenes'], 1)]
    if spec.get('panel'): paths.insert(0, panel(spec, kp, box, out, fps))
    print('\n'.join(paths))

if __name__ == '__main__':
    main()
