import entrenador


def medidas(**fases):
    return dict(
        info=dict(fps_real=60, camara_px=0), escala=dict(diferencia_relativa=.02),
        salida=dict(v=10., angulo=36., altura=2.1, fuente='marcado a mano', puntos_usados=12, avisos=[]),
        fases=dict(dict(t_Ron_Lon=.23, t_Lon_salida=.13, recorrido_mano_m=1.5, rodilla_der_en_Lon=120., rodilla_izq_en_Lon=160.,
                        rodilla_izq_min_Lon_a_salida=158., rodilla_izq_en_salida=175., tronco_incl_en_Lon=-10., rodilla_der_en_Ron=125.,
                        subida_cadera_antes_de_Lon_m=.01), **fases))


EV = dict(loff=70, ron=75, lon=86, suelta=99, vuelo_s=.05, avance_izq_m=1.6, cambios_lado=0)


def titulos(m, ev=EV):
    return [e['titulo'] for e in entrenador.informe(m, ev, 1.8)['errores']]


def test_lanzamiento_bueno_no_inventa_errores():
    r = entrenador.informe(medidas(), EV, 1.8)
    assert r['errores'] == [] and len(r['bien']) >= 3 and len(r['fichas']) == 8


def test_prioriza_el_pie_izquierdo_tarde():
    assert titulos(medidas(t_Ron_Lon=.33, recorrido_mano_m=1.1))[0] == 'El pie izquierdo tarda en llegar'


def test_bloqueo_que_cede():
    assert 'El bloqueo izquierdo cede' in titulos(medidas(rodilla_izq_min_Lon_a_salida=135.))


def test_toma_en_diagonal_no_da_datos_de_salida():
    m, ev = medidas(), dict(EV, avance_izq_m=.5)
    m['salida']['angulo'] = 20.
    assert not entrenador.salida_fiable(m, ev)
    assert 'Salida plana' not in titulos(m, ev)
    assert any('lateral' in d for d in entrenador.dudas(m, ev))


def test_empuje_final_lento():
    assert 'El empuje final es lento' in titulos(medidas(t_Lon_salida=.24))


def test_manda_la_distancia_de_la_skill():
    m = dict(medidas(), perfil={}, caida=dict(marca_estimada=11., intervalo_90=[10., 12.], calibrada=dict(marca=10.2, intervalo_90=[9.5, 11.], pares=3)))
    assert entrenador.salida_fiable(m, EV)
    assert entrenador.caida(m)['marca_estimada'] == 10.2 and entrenador.caida(m)['marcas_usadas'] == 3
    m['caida'] = dict(valida=False, motivo='salida fuera de lo normal')
    assert not entrenador.salida_fiable(m, EV)
    assert any('Distancia no calculada' in d for d in entrenador.dudas(m, EV))


def test_tiempo_dudoso_solo_vale_si_se_revisa_a_mano():
    assert not entrenador.tiempo_fiable(.13, dict(EV, cambios_lado=20))
    assert entrenador.tiempo_fiable(.13, dict(EV, cambios_lado=20, manual=True))
    assert not entrenador.tiempo_fiable(.9, EV)
