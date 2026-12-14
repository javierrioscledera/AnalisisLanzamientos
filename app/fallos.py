# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cuándo no hay que fiarse de lo que ha detectado la skill, y la hoja de fotogramas para buscar el lanzamiento.

No cambia ninguna medida: solo mira las señales que da la propia skill (`dudoso`, confianza) y tiempos que ningún lanzamiento puede tener.
"""
import functools

import cv2
import numpy as np

# segundos entre los que tiene que estar cada fase, con margen amplio: fuera de aquí es que se ha mirado otro momento u otro pie
LIMITES = {
    'peso': {'t_Ron_Lon': (.08, .5, 'del pie derecho al izquierdo'), 't_Lon_salida': (.06, .42, 'del izquierdo a la salida'), 'vuelo_s': (-.2, .35, 'de vuelo al centro')},
    'disco': {'entrada_s': (.15, .9, 'de entrada'), 'vuelo_s': (-.04, .22, 'de vuelo al centro'), 'transicion_s': (.07, .42, 'del pie derecho al izquierdo'), 'final_s': (.08, .42, 'del izquierdo a la salida')},
    'jabalina': {'impulso_s': (.15, .8, 'de impulso'), 'entrega_s': (.05, .5, 'del pie derecho al izquierdo'), 'final_s': (.05, .4, 'del izquierdo a la salida')}}


def sospechas(modalidad, ev, med, por=None, umbrales=None):
    """Motivos para pensar que el lanzamiento o los apoyos están mal (lista vacía = bien). `por`: quién ha fijado los apoyos."""
    if por == 'usuario':
        return []
    r, f = [], dict(med.get('fases') or {})
    if modalidad == 'peso':
        f['vuelo_s'] = ev.get('vuelo_s')
    if por != 'claude':
        if ev.get('dudoso'):
            r.append('No se distinguen bien los apoyos de los pies.')
        else:                                   # lo aprendido: confianzas con las que la app ya se ha equivocado
            c = ev.get('confianza') or {}
            if any(c.get(k, 1) < u for k, u in (umbrales or {}).items()):
                r.append('Los apoyos se parecen a otros en los que la app se equivocó.')
    elif ev.get('fases_raras'):                 # con los apoyos que ha puesto Claude, a la propia skill le sale una fase rara
        r.append('Aun con los apoyos corregidos, los tiempos no son los de un lanzamiento normal.')
    fps = med.get('fps_real') or (med.get('info') or {}).get('fps_real') or 30
    for k, (a, b, que) in LIMITES[modalidad].items():
        x = f.get(k)
        if x is not None and x == x and not a - .5 / fps <= x <= b + .5 / fps:
            r.append(f'Salen {x:.2f} s {que}, que no es posible en un lanzamiento normal.'.replace('.', ',', 1))
    return r


def fotograma(video, n, ancho=None):
    cap = cv2.VideoCapture(video)
    cap.set(cv2.CAP_PROP_POS_FRAMES, n)
    ok, im = cap.read()
    cap.release()
    if not ok:
        return None
    if ancho and im.shape[1] > ancho:
        im = cv2.resize(im, (ancho, round(im.shape[0] * ancho / im.shape[1])), interpolation=cv2.INTER_AREA)
    return im


@functools.lru_cache(40)
def tramo(video, a, n=12, ancho=800):
    """{número: JPEG} de n fotogramas seguidos: saltar dentro del vídeo es lo lento, y al marcar a mano se miran vecinos."""
    cap, r = cv2.VideoCapture(video), {}
    cap.set(cv2.CAP_PROP_POS_FRAMES, a)
    for f in range(a, a + n):
        ok, im = cap.read()
        if not ok:
            break
        if im.shape[1] > ancho:
            im = cv2.resize(im, (ancho, round(im.shape[0] * ancho / im.shape[1])), interpolation=cv2.INTER_AREA)
        r[f] = cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
    cap.release()
    return r


def hoja(video, salida, a=0, b=None, n=40, columnas=8, alto=250):
    """Cuadrícula de fotogramas con su número, para ver de un vistazo dónde está el lanzamiento. Devuelve los números."""
    cap = cv2.VideoCapture(video)
    total = int(cap.get(7))
    a, b = max(0, int(a)), min(total - 1, int(b if b is not None else total - 1))
    cual = sorted({int(x) for x in np.linspace(a, b, min(n, b - a + 1))})
    quiero, im, f = set(cual), [], 0
    while f <= b and cap.grab():
        if f in quiero:
            ok, x = cap.retrieve()
            if ok:
                x = cv2.resize(x, (max(1, round(x.shape[1] * alto / x.shape[0])), alto), interpolation=cv2.INTER_AREA)
                cv2.rectangle(x, (0, 0), (14 * len(str(f)) + 8, 26), (0, 0, 0), -1)
                cv2.putText(x, str(f), (4, 20), cv2.FONT_HERSHEY_SIMPLEX, .7, (0, 255, 255), 2)
                im.append(x)
        f += 1
    cap.release()
    if not im:
        return []
    while len(im) % columnas:
        im.append(np.zeros_like(im[0]))
    cv2.imencode('.jpg', np.vstack([np.hstack(im[i:i + columnas]) for i in range(0, len(im), columnas)]), [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tofile(salida)
    return cual
