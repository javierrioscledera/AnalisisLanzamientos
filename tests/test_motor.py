"""El motor tiene que recuperar los valores con los que se generó un lanzamiento sintético."""
import json

import numpy as np
import pytest
from lanzador import G, Lanzamiento
from peso_movimiento import vuelo_yolo


@pytest.fixture(scope='module', params=[
    dict(v=10.0, angulo=36, t_apoyos=.25, semilla=1),
    dict(v=9.2, angulo=31, t_apoyos=.33, semilla=2),
], ids=['10,0 m/s y 36°', '9,2 m/s y 31°'])
def analisis(request, tmp_path_factory):
    x, d = Lanzamiento(**request.param), tmp_path_factory.mktemp('lanzamiento')
    x.grabar(str(d / 'video.webm'))
    x.analizar(str(d / 'video.webm'), str(d))
    leer = lambda n: json.loads((d / n).read_text(encoding='utf8'))
    return x, leer('medidas.json'), leer('eventos.json'), d


def test_salida(analisis):
    x, m, _, _ = analisis
    assert m['salida']['v'] == pytest.approx(x.v, rel=.04)
    assert m['salida']['angulo'] == pytest.approx(x.angulo, abs=2)
    assert m['salida']['altura'] == pytest.approx(x.altura_salida, abs=.15)
    assert not m['salida']['avisos']


def test_caida(analisis):
    x, m, _, _ = analisis
    a, b = m['caida']['intervalo_90']
    assert a < x.marca < b
    assert m['caida']['marca_estimada'] == pytest.approx(x.marca, rel=.06)


def test_apoyos(analisis):
    x, _, ev, _ = analisis
    for k in ('ron', 'lon', 'suelta'):
        assert abs(ev[k] - x.fotograma(getattr(x, k))) <= 2, k
    assert 'dudoso' not in ev


def test_corrige_el_movimiento_de_la_camara(analisis):
    x, m, _, _ = analisis
    assert m['salida']['residuo_m'] < .03       # la trayectoria es una parábola limpia pese al vaivén


def test_imagenes(analisis):
    d = analisis[3]
    for n in ('hoja_eventos.jpg', 'trayectoria.jpg', 'spec_base.json'):
        assert (d / n).stat().st_size > 0


def _vuelo(n, fps=30, sc=150, v=10, ang=35):
    a, t = np.radians(ang), np.arange(1, n + 1) / fps
    x, y = v * np.cos(a) * t, v * np.sin(a) * t - G * t**2 / 2
    return [(int(round(q * fps)), 100 + p * sc, 300 - r * sc, .8) for q, p, r in zip(t, x, y)]


def test_vuelo_con_tres_detecciones_y_falsos_positivos():
    bueno = _vuelo(3)
    ruido = [(f, 400., 500., .9) for f in (1, 2, 3)]        # un cono quieto, detectado con más confianza
    r = vuelo_yolo(bueno + ruido, {0: (100, 300)}, 0, 150, 30, 1.)
    assert [p[0] for p in r] == [1, 2, 3]
    assert all(abs(p[1] - b[1]) < 1e-6 for p, b in zip(r, bueno))


def test_vuelo_descarta_lo_que_no_sale_de_la_mano():
    assert vuelo_yolo(_vuelo(5), {0: (600, 300)}, 0, 150, 30, 1.) is None
    assert vuelo_yolo(_vuelo(2), {0: (100, 300)}, 0, 150, 30, 1.) is None
