#!/usr/bin/env python3
# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hoja de contactos y recortes con rejilla de píxeles, para localizar fases o marcar la jabalina a mano.

Uso:
  python3 rejilla.py hoja   DIR_POSE SALIDA.jpg [--desde F] [--hasta F] [--cada N]
      Hoja de contactos de los fotogramas con esqueleto, con su número encima.
  python3 rejilla.py zoom   DIR_POSE SALIDA.jpg F1 F2 ... --x0 X --y0 Y --ancho W --alto H
      Recorta la misma zona en varios fotogramas, la amplía y dibuja una rejilla con las
      coordenadas en píxeles del vídeo original (para leer dónde están la punta y la cola de la jabalina).
"""
import argparse, glob, os, re
from PIL import Image, ImageDraw, ImageFont

FB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fuentes', 'DejaVuSans-Bold.ttf')

def frames(d):
    fs = {}
    for p in glob.glob(os.path.join(d, 'esqueleto', 'p_*.jpg')):
        fs[int(re.findall(r'p_(\d+)', p)[0])] = p
    return fs

def hoja(a):
    fs = frames(a.dir); sel = [f for f in sorted(fs) if a.desde <= f <= a.hasta][::a.cada]
    th = []
    for f in sel:
        im = Image.open(fs[f]).convert('RGB'); k = 320 / im.height
        im = im.resize((int(im.width*k), 320)); d = ImageDraw.Draw(im)
        d.text((4, 2), str(f), font=ImageFont.truetype(FB, 22), fill=(255, 255, 0), stroke_width=3, stroke_fill=(0, 0, 0))
        th.append(im)
    cols = 10; w, h = th[0].size; rows = (len(th)+cols-1)//cols
    S = Image.new('RGB', (cols*w, rows*h), 'black')
    for i, im in enumerate(th): S.paste(im, ((i % cols)*w, (i//cols)*h))
    S.save(a.salida, quality=88); print(a.salida, len(th), 'fotogramas')

def zoom(a):
    fs = frames(a.dir); tiles = []; k = max(1, 420 // max(a.ancho, a.alto) + 1)
    fnt = ImageFont.truetype(FB, 14)
    for f in a.frames:
        im = Image.open(fs[f]).convert('RGB').crop((a.x0, a.y0, a.x0+a.ancho, a.y0+a.alto))
        im = im.resize((a.ancho*k, a.alto*k), Image.NEAREST); d = ImageDraw.Draw(im)
        step = 10 if a.ancho <= 150 else 20
        for x in range((a.x0//step+1)*step, a.x0+a.ancho, step):
            X = (x-a.x0)*k; d.line([(X, 0), (X, im.height)], fill=(0, 255, 0) if x % (5*step) else (255, 0, 0), width=1)
            if x % (5*step) == 0: d.text((X+2, 2), str(x), font=fnt, fill=(255, 0, 0))
        for y in range((a.y0//step+1)*step, a.y0+a.alto, step):
            Y = (y-a.y0)*k; d.line([(0, Y), (im.width, Y)], fill=(0, 255, 0) if y % (5*step) else (255, 0, 0), width=1)
            if y % (5*step) == 0: d.text((2, Y+2), str(y), font=fnt, fill=(255, 0, 0))
        d.text((im.width-60, 4), f'#{f}', font=ImageFont.truetype(FB, 20), fill=(255, 255, 0), stroke_width=3, stroke_fill=(0, 0, 0))
        tiles.append(im)
    cols = min(4, len(tiles)); w, h = tiles[0].size; rows = (len(tiles)+cols-1)//cols
    S = Image.new('RGB', (cols*w, rows*h), 'black')
    for i, im in enumerate(tiles): S.paste(im, ((i % cols)*w, (i//cols)*h))
    S.save(a.salida, quality=92); print(a.salida)

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('modo', choices=['hoja', 'zoom'])
    ap.add_argument('dir'); ap.add_argument('salida'); ap.add_argument('frames', nargs='*', type=int)
    ap.add_argument('--desde', type=int, default=0); ap.add_argument('--hasta', type=int, default=10**9)
    ap.add_argument('--cada', type=int, default=1)
    ap.add_argument('--x0', type=int, default=0); ap.add_argument('--y0', type=int, default=0)
    ap.add_argument('--ancho', type=int, default=120); ap.add_argument('--alto', type=int, default=120)
    a = ap.parse_args(); hoja(a) if a.modo == 'hoja' else zoom(a)
