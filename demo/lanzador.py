"""Lanzador sintético: un muñeco articulado que lanza un peso con velocidad, ángulo y tiempos conocidos.

Sustituye a los detectores (YOLO y RTMPose) para poder ejecutar el resto del motor sin vídeos de nadie:
sirve de demostración y de prueba de extremo a extremo, porque el resultado correcto se conoce de antemano.
"""
import os
import sys
from dataclasses import dataclass

import cv2
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'skill', 'analisis-tecnica-peso', 'scripts'))
import analizar  # noqa: E402

G = 9.81
ANCHO, ALTO, PX_M, SUELO = 1120, 640, 150, 560     # imagen (px), escala (px/m) y altura del suelo (px)
ORIGEN = 190                                       # píxel donde está x = 0


@dataclass
class Lanzamiento:
    v: float = 10.0             # velocidad de salida (m/s)
    angulo: float = 36.0        # ángulo de salida (grados)
    t_apoyos: float = 0.25      # del apoyo derecho al izquierdo (s)
    estatura: float = 1.80
    fps: int = 60
    ruido_px: float = 0.6       # error de los detectores simulados
    camara_px: float = 5.0      # vaivén de la cámara
    semilla: int = 1

    def __post_init__(self):
        self.loff = 1.30
        self.ron = self.loff + 0.05
        self.lon = self.ron + self.t_apoyos
        self.suelta = self.lon + 0.25
        self.n = int((self.suelta + 0.75) * self.fps)
        self.azar = np.random.default_rng(self.semilla)

    def fotograma(self, t):
        return round(t * self.fps)

    # ---------- movimiento
    def _curva(self, t, puntos):
        """Interpolación suave entre (tiempo, valor...)."""
        p = np.array(puntos, float)
        i = int(np.clip(np.searchsorted(p[:, 0], t) - 1, 0, len(p) - 2))
        u = np.clip((t - p[i, 0]) / (p[i + 1, 0] - p[i, 0]), 0, 1)
        u = u * u * (3 - 2 * u)
        return p[i, 1:] + (p[i + 1, 1:] - p[i, 1:]) * u

    def _pie(self, t, tramos, base):
        """Pie apoyado salvo en cada tramo (inicio, fin, x inicial, x final, altura del arco)."""
        x = tramos[0][2]
        for a, b, x0, x1, alto in tramos:
            if t >= b:
                x = x1
            elif t > a:
                u = (t - a) / (b - a)
                return np.array([x0 + (x1 - x0) * u, base + alto * np.sin(np.pi * u)])
        return np.array([x, base])

    @staticmethod
    def _articular(a, b, l1, l2, lado):
        """Punto intermedio (rodilla o codo) de una extremidad de dos segmentos entre a y b."""
        d = b - a
        r = min(np.linalg.norm(d), (l1 + l2) * .9995)
        d = d / max(np.linalg.norm(d), 1e-6)
        x = (l1**2 - l2**2 + r**2) / (2 * r)
        return a + d * x + lado * np.array([-d[1], d[0]]) * np.sqrt(max(l1**2 - x**2, 0)), a + d * r

    def pose(self, t):
        """Los 17 puntos de COCO en metros (x hacia el lanzamiento, y hacia arriba) y el centro de la mano."""
        H, s = self.estatura, self
        base = .039 * H
        izq = self._pie(t, [(s.loff, s.lon, 0, 1.30, .22)], base)
        der = self._pie(t, [(.75, s.ron, -.3, .70, .32), (s.suelta + .05, s.suelta + .4, .70, 1.15, .12)], base)
        cx, cy, incl = self._curva(t, [
            (0, -.15, .525, 0), (.45, -.15, .525, 0), (.75, -.08, .47, 12), (s.loff, .12, .475, 8), (s.ron, .50, .455, -2),
            (s.lon, .86, .457, -12), (s.suelta, 1.06, .508, 9), (s.suelta + .5, 1.12, .50, 14)])
        cad = np.array([cx, cy * H])
        eje = np.array([np.sin(np.radians(incl)), np.cos(np.radians(incl))])
        hom = cad + eje * .288 * H
        sep = np.array([.025, 0])
        # brazo derecho: en el cuello hasta que apoya el izquierdo; luego se extiende cada vez más rápido
        u = np.clip((t - s.lon - .06) / (s.suelta - s.lon - .06), 0, 1)**2.2
        baja = np.clip((t - s.suelta - .06) / .45, 0, 1)
        cuello = np.array([.07, .10])
        fin = .327 * H * np.array([np.cos(np.radians(52)), np.sin(np.radians(52))])
        abajo = .25 * H * np.array([.75, -.66])
        mano = hom + sep + (cuello + (fin - cuello) * u) * (1 - baja) + abajo * baja
        codo_d, mun_d = self._articular(hom + sep, mano, .186 * H, .146 * H, -1)
        codo_i, mun_i = self._articular(hom - sep, hom + np.array([.35, .02 - .3 * u]), .186 * H, .146 * H, -1)
        rod_d, tob_d = self._articular(cad + sep, der, .245 * H, .246 * H, 1)
        rod_i, tob_i = self._articular(cad - sep, izq, .245 * H, .246 * H, 1)
        ojo = hom + eje * (.936 - .818) * H
        cara = [ojo + (.06, -.03), ojo + (.03, 0), ojo + (.04, 0), ojo + (-.05, 0), ojo + (-.03, 0)]
        k = np.array([*cara, hom - sep, hom + sep, codo_i, codo_d, mun_i, mun_d, cad - sep, cad + sep, rod_i, rod_d, tob_i, tob_d])
        ante = (mun_d - codo_d) / np.linalg.norm(mun_d - codo_d)
        return k, mun_d + ante * .06

    def peso(self, t):
        """Centro del peso: en la mano hasta la salida y después en caída libre."""
        if t <= self.suelta:
            return self.pose(t)[1]
        p0, dt, a = self.pose(self.suelta)[1], t - self.suelta, np.radians(self.angulo)
        return p0 + np.array([self.v * np.cos(a) * dt, self.v * np.sin(a) * dt - G * dt**2 / 2])

    @property
    def altura_salida(self):
        return float(self.pose(self.suelta)[1][1])

    @property
    def marca(self):
        a, h = np.radians(self.angulo), self.altura_salida
        return float(self.v * np.cos(a) / G * (self.v * np.sin(a) + np.sqrt((self.v * np.sin(a))**2 + 2 * G * h)))

    # ---------- imagen
    def camara(self, f):
        """Desplazamiento de la imagen en el fotograma f (cámara en mano)."""
        t = f / self.fps
        return self.camara_px * np.array([np.sin(2.1 * t), .6 * np.sin(3.3 * t + 1)])

    def a_pixeles(self, p, f):
        p = np.atleast_2d(p)
        return np.c_[ORIGEN + p[:, 0] * PX_M, SUELO - p[:, 1] * PX_M] + self.camara(f)

    def _fondo(self):
        M = 40
        im = np.zeros((ALTO + 2 * M, ANCHO + 2 * M, 3), np.uint8)
        hor = SUELO - 150 + M
        im[:hor] = np.linspace((214, 186, 150), (236, 224, 208), hor)[:, None]
        im[hor:] = (96, 142, 104)
        azar = np.random.default_rng(7)
        for x in range(0, ANCHO + 2 * M, 70):           # gradas y vallas: textura para seguir el fondo
            h = int(azar.integers(40, 110))
            cv2.rectangle(im, (x, hor - h), (x + 58, hor), tuple(int(c) for c in azar.integers(110, 190, 3)), -1)
        for _ in range(500):
            c = (int(azar.integers(0, ANCHO + 2 * M)), int(azar.integers(hor, ALTO + 2 * M)))
            cv2.circle(im, c, int(azar.integers(1, 4)), (78, 122 + int(azar.integers(0, 50)), 84), -1)
        x0 = ORIGEN + M
        cv2.ellipse(im, (x0 + int(.5 * PX_M), SUELO + M + 4), (int(1.07 * PX_M), 20), 0, 0, 360, (196, 200, 204), -1)
        cv2.rectangle(im, (x0 + int(1.45 * PX_M), SUELO + M - 10), (x0 + int(1.62 * PX_M), SUELO + M + 8), (240, 240, 240), -1)
        return im, M

    def fotogramas(self):
        fondo, M = self._fondo()
        for f in range(self.n):
            d = self.camara(f)
            im = cv2.warpAffine(fondo, np.float32([[1, 0, d[0] - M], [0, 1, d[1] - M]]), (ANCHO, ALTO))
            k = self.a_pixeles(self.pose(f / self.fps)[0], f)
            linea = lambda a, b, g, c: cv2.line(im, tuple(map(int, k[a])), tuple(map(int, k[b])), c, g, cv2.LINE_AA)
            piel, ropa, pant = (150, 178, 214), (92, 74, 48), (62, 52, 46)
            linea(5, 7, 11, piel), linea(7, 9, 10, piel), linea(11, 13, 20, pant), linea(13, 15, 14, piel)
            linea(5, 11, 34, ropa), linea(6, 12, 34, ropa), linea(12, 14, 20, pant), linea(14, 16, 14, piel)
            linea(6, 8, 12, piel), linea(8, 10, 10, piel)
            cv2.circle(im, tuple(map(int, k[1:5].mean(0))), 17, piel, -1, cv2.LINE_AA)
            for j in (15, 16):
                x, y = map(int, k[j])
                cv2.ellipse(im, (x + 6, y + 8), (15, 6), 0, 0, 360, (40, 40, 200), -1, cv2.LINE_AA)
            b = self.a_pixeles(self.peso(f / self.fps), f)[0]
            cv2.circle(im, tuple(map(int, b)), 9, (45, 45, 45), -1, cv2.LINE_AA)
            yield f, im

    def grabar(self, destino):
        w = cv2.VideoWriter(destino, cv2.VideoWriter_fourcc(*'VP80'), self.fps, (ANCHO, ALTO))
        if not w.isOpened():
            raise RuntimeError('OpenCV no puede escribir vídeo en ' + destino)
        for _, im in self.fotogramas():
            w.write(im)
        w.release()

    # ---------- detectores simulados
    def detectar_pose(self, f):
        k = self.a_pixeles(self.pose(f / self.fps)[0], f)
        return k + self.azar.normal(0, self.ruido_px, k.shape), np.full(17, .9)

    def analizar(self, video, carpeta, *opciones):
        """Ejecuta el motor real (cámara, apoyos, trayectoria, medidas y hoja de eventos) sobre el vídeo sintético."""
        def rapida(_video, n, fps, _out):
            pista = {}
            for f in range(0, n, max(1, round(fps / 10))):
                k, c = self.detectar_pose(f)
                pista[f] = np.r_[k.min(0) - 8, k.max(0) + 8], k, c
            return pista, 1

        def fina(_video, a, b, out, _rapido, paso=1, _lan=None, _motor='yolo'):
            os.makedirs(os.path.join(out, 'esqueleto'), exist_ok=True)
            filas = []
            for f, im in analizar.leer(_video, range(a, b + 1, paso)):
                xy, c = self.detectar_pose(f)
                pies = analizar.NK - len(xy)                # sin puntos del pie, como con YOLO
                xy, c = np.vstack([xy, np.full((pies, 2), np.nan)]), np.r_[c, np.zeros(pies)]
                filas.append([f, *np.c_[xy, c].ravel(), 0.])
                cv2.imwrite(os.path.join(out, 'esqueleto', f'f_{f:04d}.jpg'), im)
            df = pd.DataFrame(filas, columns=['frame'] + [f'{n}_{c}' for n in analizar.NAMES for c in 'xyc'] + ['ocl'])
            return df

        def balones(_video, a, b, _out, paso=1, _cajas=None):
            filas = []
            for f in range(a, b + 1, paso):
                x, y = self.a_pixeles(self.peso(f / self.fps), f)[0] + self.azar.normal(0, self.ruido_px, 2)
                if f > self.fotograma(self.suelta) and 0 < x < ANCHO and 0 < y < ALTO:
                    filas.append([f, x, y, 9, .8])
            return pd.DataFrame(filas, columns=['frame', 'x', 'y', 'r', 'conf'])

        simulados = dict(pasada_rapida=rapida, pasada_fina=fina, detectar_peso=balones, escala_de_pie=lambda *_: None)
        reales, argv = {n: getattr(analizar, n) for n in simulados}, sys.argv
        for n, f in simulados.items():
            setattr(analizar, n, f)
        sys.argv = ['analizar.py', video, carpeta, '--altura', str(self.estatura), '--motor', 'yolo', *opciones]
        try:
            analizar.main()
        finally:
            sys.argv = argv
            for n, f in reales.items():
                setattr(analizar, n, f)
