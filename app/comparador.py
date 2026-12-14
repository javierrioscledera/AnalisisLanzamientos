# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Datos e imágenes para poner dos lanzamientos uno al lado del otro."""
import csv, functools, os
import cv2
import numpy as np

ANCHO, ALTO = 480, 640


@functools.lru_cache(maxsize=12)
def _cuerpo(p, _fecha):
    """Centro, pies y tamaño del atleta en cada fotograma, suavizados para que la imagen no tiemble."""
    with open(p, encoding='utf8') as a:
        L = list(csv.DictReader(a))
    col = lambda fin: np.array([[float(v or 'nan') for k, v in x.items() if k.endswith(fin)] for x in L])
    f, xs, ys = np.array([int(float(x['frame'])) for x in L]), col('_x'), col('_y')
    q = max(1, len(f) // 30)

    def lleno(x):                           # la skill deja vacíos los puntos que no se ven
        v = np.isfinite(x)
        return np.interp(f, f[v], x[v]) if v.any() else np.zeros(len(x))

    def liso(x):
        x = lleno(x)
        y = np.pad(x, q, mode='edge')
        return np.convolve(y, np.ones(2 * q + 1) / (2 * q + 1), 'valid')
    dif = lleno(np.array([float(x['lank_y'] or 'nan') - float(x['rank_y'] or 'nan') for x in L]))
    return f, liso(np.nanmedian(xs, 1)), liso(np.nanmax(ys, 1)), float(np.nanpercentile(np.nanmax(ys, 1) - np.nanmin(ys, 1), 80)), dif


def cuerpo(d):
    p = os.path.join(d, 'kp.csv')
    return _cuerpo(p, os.path.getmtime(p))


def inicio(d, disco, ev, fps):
    """Fotograma en que empieza el giro: cuando despega el pie derecho. En peso se busca en la altura de los tobillos."""
    f, _, _, alto, dif = cuerpo(d)
    if ev.get('roff') or ev.get('limp'):    # disco y jabalina ya lo dicen: despega el derecho o empieza el impulso
        return int(ev.get('roff') or ev['limp'])
    ron = ev.get('ron') or ev['suelta'] - .4 * fps
    alza = np.convolve(np.pad(dif / alto, 1, mode='edge'), np.ones(3) / 3, 'valid')     # + = derecho más alto que el izquierdo
    w = np.where((f >= ron - 1.1 * fps) & (f < ron))[0]
    if len(w) > 3:
        j = w[int(np.argmax(alza[w]))]
        if alza[j] > .08:                   # barrido de la derecha: se retrocede hasta que el pie estaba en el suelo
            while j > 0 and alza[j] > .04:
                j -= 1
            return int(f[j])
    return int(max(f[0], ev['suelta'] - fps))


def recorte(d, tipo, n, espejo):
    """Fotograma centrado en el atleta y siempre al mismo tamaño. `p` lleva el esqueleto; `f` es la imagen limpia."""
    f, cx, pies, alto, _ = cuerpo(d)
    im = cv2.imdecode(np.fromfile(os.path.join(d, 'esqueleto', f'{tipo}_{n:04d}.jpg'), np.uint8), cv2.IMREAD_COLOR)
    if espejo and tipo == 'f':              # a los zurdos se les analiza en espejo: así las dos imágenes coinciden
        im = cv2.flip(im, 1)
    j, z = int(np.argmin(np.abs(f - n))), ALTO * .62 / alto
    A = np.float32([[z, 0, ANCHO / 2 - cx[j] * z], [0, z, ALTO * .9 - pies[j] * z]])
    im = cv2.warpAffine(im, A, (ANCHO, ALTO), flags=cv2.INTER_AREA if z < 1 else cv2.INTER_LINEAR)
    return cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
