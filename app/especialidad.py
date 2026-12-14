# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reconoce de qué es un vídeo (peso, disco o jabalina) por cómo se mueve el lanzador. Todo se calcula en este PC.

  python especialidad.py VIDEO CARPETA      # mira el vídeo por encima y deja CARPETA/rasgos.json

Para encontrar a quien lanza, su postura y cuánto gira usa, sin cambiarlas, las funciones de la skill de disco. Rasgos:
  mano:   distancia de la mano que más tiempo va recogida al cuello, en troncos (en peso va pegada; en disco, lejos)
  avance: lo que recorre en 1,5 s respecto al fondo, en estaturas (en jabalina hay carrera; en el círculo, no)
  giro:   grados que gira el cuerpo antes de soltar
  visto:  parte del tiempo que se ha podido seguir al lanzador
Parte de unos valores de referencia para cada especialidad y los corrige con los vídeos que confirma el usuario.
"""
import json, math, os, sys
import numpy as np

# punto de partida: (media, desviación) de cada rasgo; los de avance van en logaritmo
BASE = {'peso': dict(mano=(.34, .1), avance=(math.log(.7), .35)),
        'disco': dict(mano=(.68, .13), avance=(math.log(.6), .45)),
        'jabalina': dict(mano=(.5, .25), avance=(math.log(3), .4))}
PESO_BASE = 6                   # la referencia de partida vale como 6 vídeos: con más confirmados mandan los suyos
SEGURO = .85                    # por debajo de esto se pregunta
SIN_GIRO, VISTO = 100, .5       # en el círculo, sin giro o con poco visto puede que se haya seguido a otra persona: se pregunta
VERSION = 2


def rasgos(F, K, C, A, f_a, fps, rel, giro, visto):
    """Postura precisa en los fotogramas F (K, C) y avance entre fotogramas A en f_a, alrededor de la salida rel."""
    P = np.where(C[..., None] >= .3, K, np.nan)
    hom = (P[:, 5] + P[:, 6]) / 2
    with np.errstate(all='ignore'):
        tronco = np.nanpercentile(np.linalg.norm(hom - (P[:, 11] + P[:, 12]) / 2, axis=1), 80)
        cuello = (np.nanmean(P[:, :5], 1) + hom) / 2
        mano = []
        for m in (9, 10):
            d = np.linalg.norm(P[:, m] - cuello, axis=1) / tronco
            for t in np.arange(-4, -.55, .1):               # el mejor tramo de 1,2 s
                w = (F >= rel + t * fps) & (F < rel + (t + 1.2) * fps)
                if w.sum() >= 6 and np.isfinite(d[w]).mean() > .6:
                    mano.append(float(np.nanmedian(d[w])))
    avance = [abs(float(A[w].sum())) for t in np.arange(-3, -1.15, .1) if (w := (f_a > rel + t * fps) & (f_a <= rel + (t + 1.5) * fps)).sum() > 4]
    if not mano or not avance:
        return None
    return dict(v=VERSION, mano=round(min(mano), 3), avance=round(math.log(max(.1, *avance)), 3), giro=round(abs(float(giro))), visto=round(float(visto), 2), salida=int(rel))


def decidir(r, vistos=()):
    """Probabilidad de cada especialidad. vistos: [(especialidad, rasgos)] de los vídeos confirmados."""
    p, vistos = {}, [(k, v) for k, v in vistos if v.get('v') == VERSION]
    for e, base in BASE.items():
        # de los que se siguió mal o a otra persona no se aprende: solo ensuciarían la referencia
        mios, s = [v for k, v in vistos if k == e and v['visto'] >= VISTO and (e == 'jabalina' or v['giro'] >= SIN_GIRO)], 0
        for k, (m, d) in base.items():
            x = np.array([v[k] for v in mios], float)
            x = np.clip(x, m - 2 * d, m + 2 * d)
            if len(x):
                media = (PESO_BASE * m + x.sum()) / (PESO_BASE + len(x))
                d = math.sqrt((PESO_BASE * (d * d + (m - media) ** 2) + ((x - media) ** 2).sum()) / (PESO_BASE + len(x)))
                m = media
            s += -.5 * min(16, ((r[k] - m) / d) ** 2) - math.log(d)
        p[e] = s
    z = max(p.values())
    q = {e: math.exp(v - z) for e, v in p.items()}
    q = {e: v / sum(q.values()) for e, v in q.items()}
    e = max(q, key=q.get)
    parados = sum(k == e and v['giro'] < SIN_GIRO for k, v in vistos)       # si ha confirmado varios así (de parado), ya no hace falta preguntar
    if e != 'jabalina' and q[e] > .8 and (r['visto'] < VISTO or r['giro'] < SIN_GIRO and parados < 3):
        q = {k: .8 if k == e else .2 * v / (1 - q[e] + 1e-12) if q[e] < 1 - 1e-9 else .1 for k, v in q.items()}
    return {e: round(v, 3) for e, v in q.items()}


def avance_entre(ant, g, b):
    """Cuánto se ha movido a lo ancho el lanzador respecto al fondo desde la imagen anterior, en estaturas."""
    import cv2
    g0, q = ant
    m, w = np.full(g0.shape, 255, np.uint8), .3 * (q[2] - q[0])
    m[max(0, int(q[1] - w)):max(0, int(q[3] + w)), max(0, int(q[0] - w)):max(0, int(q[2] + w))] = 0
    T, p = None, cv2.goodFeaturesToTrack(g0, 300, .01, 7, mask=m)
    if p is not None and len(p) > 10:
        p2, s, _ = cv2.calcOpticalFlowPyrLK(g0, g, p, None, winSize=(31, 31), maxLevel=4)
        s = s.ravel() == 1
        if s.sum() > 10:
            T = cv2.estimateAffinePartial2D(p2[s], p[s], ransacReprojThreshold=2)[0]
    T = np.eye(2, 3) if T is None else T
    return ((T @ [(b[0] + b[2]) / 2, b[3], 1])[0] - (q[0] + q[2]) / 2) / ((q[3] - q[1] + b[3] - b[1]) / 2)


def mirar(video, carpeta):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'skill', 'analisis-tecnica-disco', 'scripts'))
    import cv2
    import analizar, apoyos, base
    from rtm import RTM
    cap = cv2.VideoCapture(video)
    fps, n = cap.get(5) or 30., int(cap.get(7))
    cap.release()
    os.makedirs(carpeta, exist_ok=True)
    r = None
    try:
        F, K, C, B = analizar.pasada_rapida(video, fps, carpeta, 0, n)
        rel = analizar.elegir(F, K, C, fps, ('der', 'izq'), np.ones(len(F), bool))[0][0]
        giro = apoyos.sentido(F, np.concatenate([K, C[..., None]], 2), fps, rel, False)[1]
        cerca = {int(f): b for f, b in zip(F, B) if rel - 4 * fps <= f <= rel + .6 * fps}
        pose, ant, k, c, a = RTM(base.CACHE), None, [], [], []
        cap = cv2.VideoCapture(video)
        for i in range(max(cerca) + 1):
            if not cap.grab():
                break
            if i not in cerca:
                continue
            im = cap.retrieve()[1]
            x, y = pose(im, cerca[i])
            k.append(x), c.append(y)
            e = 480 / max(im.shape[:2])
            g, b = cv2.cvtColor(cv2.resize(im, None, fx=e, fy=e), cv2.COLOR_BGR2GRAY), cerca[i] * e
            a.append(avance_entre(ant, g, b) if ant else 0)
            ant = g, b
            analizar.prog('fina', len(k), len(cerca))
        f = np.array(sorted(cerca))[:len(k)]
        paso, desde = max(1, round(fps / 15)), max(0, rel - 2 * fps)
        visto = ((f >= desde) & (f <= rel + .3 * fps)).sum() / max(1, (rel + .3 * fps - desde) / paso)
        r = rasgos(f, np.array(k), np.array(c), np.array(a), f, fps, rel, giro, min(1, visto))
    except (SystemExit, IndexError, ValueError) as e:       # no se ve a nadie lanzando
        print(e)
    with open(os.path.join(carpeta, 'rasgos.json'), 'w', encoding='utf8') as h:
        json.dump(r, h)


if __name__ == '__main__':
    mirar(*sys.argv[1:3])
