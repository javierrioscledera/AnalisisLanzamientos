import aprendizaje
import especialidad
import fallos

EVENTOS = ('loff', 'ron', 'lon', 'suelta')


def rasgos(**k):
    return dict(dict(v=especialidad.VERSION, mano=.35, avance=-.3, giro=450, visto=1.), **k)


def test_reparte_por_especialidad():
    mejor = lambda r: max(p := especialidad.decidir(r), key=p.get)
    assert mejor(rasgos()) == 'peso'
    assert mejor(rasgos(mano=.7)) == 'disco'
    assert mejor(rasgos(mano=.5, avance=1.1, giro=80)) == 'jabalina'


def test_pregunta_si_no_se_ha_visto_bien():
    for r in (rasgos(visto=.2), rasgos(mano=.8, giro=20)):
        assert max(especialidad.decidir(r).values()) < especialidad.SEGURO


def test_sospecha_de_tiempos_imposibles():
    med = dict(info=dict(fps_real=30), fases=dict(t_Ron_Lon=.25, t_Lon_salida=.2))
    assert not fallos.sospechas('peso', dict(vuelo_s=.05), med)
    med['fases']['t_Ron_Lon'] = .9
    assert fallos.sospechas('peso', dict(vuelo_s=.05), med)
    assert not fallos.sospechas('peso', dict(vuelo_s=.05), med, 'usuario')      # manda lo que ha marcado el usuario


def test_corrige_solo_fallos_repetidos():
    bueno = dict(loff=95, ron=103, lon=110, suelta=116)
    casos = [(dict(bueno, ron=100), bueno, 30)] * 6
    c = aprendizaje.correccion(casos, EVENTOS)
    assert set(c) == {'ron'} and round(c['ron'] * 30) == 3
    assert not aprendizaje.correccion(casos[:2], EVENTOS)
