import datetime
import io

import pytest
import servidor

LOCAL = f'http://127.0.0.1:{servidor.PUERTO}'
APP = {'X-App': '1'}


@pytest.fixture
def web():
    return servidor.app.test_client()


def subir(web, contenido=b'video', nombre='VID-20240518-WA0001.mp4', **campos):
    datos = dict(dict(altura='1,80', dia='2024-05-18'), **campos, video=(io.BytesIO(contenido), nombre))
    return web.post('/api/lanzamientos', data=datos, headers=APP, base_url=LOCAL)


@pytest.mark.parametrize('titulo, dia', [
    ('WhatsApp Video 2024-05-18 at 17.06.49(2)', '2024-05-18'), ('VID-20240518-WA0008', '2024-05-18'),
    ('VID_20230617_140203', '2023-06-17'), ('entreno 5-3-2024', '2024-03-05'),
    ('IMG_1234567890', None), ('video 20991231', None), ('2024-13-45', None), ('lanzamiento', None)])
def test_dia_del_titulo(titulo, dia):
    assert servidor.dia_del_titulo(titulo) == dia


def test_subir_y_detectar_repetido(web):
    a = subir(web, b'uno', marca='11,20')
    assert a.status_code == 200
    m = servidor.meta(a.json['id'])
    assert (m['altura'], m['marca'], m['dia'], m['estado']) == (1.8, 11.2, '2024-05-18', 'en cola')
    b = subir(web, b'uno', 'otro nombre.mp4')
    assert b.status_code == 409 and b.json['repetido'] == a.json['id']


@pytest.mark.parametrize('cambio', [dict(nombre='nota.txt'), dict(dia=''), dict(altura='abc'), dict(altura='5'), dict(marca='199'), dict(modalidad='martillo'), dict(persona='nadie'),
                                    dict(dia=(datetime.date.today() + datetime.timedelta(2)).isoformat())])
def test_rechaza_datos_malos(web, cambio):
    r = subir(web, b'malo', **cambio)
    assert r.status_code == 400 and r.json['error']


def test_protege_la_app_local(web):
    assert web.get('/api/lanzamientos', base_url=LOCAL).status_code == 200
    assert web.get('/api/lanzamientos', base_url=f'http://atacante.example:{servidor.PUERTO}').status_code == 403
    assert web.post('/api/lanzamientos', base_url=LOCAL).status_code == 403      # sin la cabecera X-App


def test_calibra_solo_con_lanzamientos_fiables_de_esta_version(web):
    ids = [subir(web, c, marca='10', modalidad='peso').json['id'] for c in (b'c1', b'c2', b'c3')]
    for i, valida, motor in zip(ids, (True, False, True), (servidor.version_motor(), servidor.version_motor(), 'otra')):
        d = servidor.os.path.join(servidor.DATOS, i)
        servidor.meta(i, motor=motor)
        servidor.guardar_json(d + '/eventos.json', {})
        servidor.guardar_json(d + '/medidas.json', dict(perfil={}, salida=dict(fuente='marcado a mano'), caida=dict(valida=valida, marca_estimada=10.8)))
    _, nuevos, fuera = servidor.marcas_aprendidas()
    assert [(x['id'], x['estimada'], x['real']) for x in nuevos] == [(ids[0], 10.8, 10.0)]
    assert {x['id'] for x in fuera} == set(ids[1:])
    assert not servidor.marcas_aprendidas(ids[0])[1]        # un lanzamiento no se calibra consigo mismo


@pytest.mark.parametrize('falla', [False, True])
def test_al_cambiar_de_motor_no_se_pierde_lo_anterior(web, monkeypatch, falla):
    i = subir(web, f'version {falla}'.encode()).json['id']
    d = servidor.os.path.join(servidor.DATOS, i)
    servidor.guardar_json(d + '/medidas.json', dict(de='antes'))

    def medir(_):
        assert not servidor.os.path.exists(d + '/medidas.json')     # nada calculado con otra versión
        servidor.guardar_json(d + '/medidas.json', dict(de='ahora'))
        if falla:
            raise servidor.ErrorAnalisis('No se ve')
    monkeypatch.setattr(servidor, 'medir', medir)
    if falla:
        with pytest.raises(servidor.ErrorAnalisis):
            servidor.analizar(i)
    else:
        servidor.analizar(i)
    assert servidor.leer_json(d + '/medidas.json') == dict(de='antes' if falla else 'ahora')
    assert not servidor.os.path.exists(d + '/_anterior') and servidor.os.path.exists(d + '/video.mp4')


def test_solo_sirve_archivos_permitidos(web):
    i = subir(web, b'archivos').json['id']
    assert web.get(f'/archivos/{i}/video.mp4', base_url=LOCAL).status_code == 200
    for p in ('meta.json', '../config.json', '..%2Fconfig.json', 'registro.txt'):
        assert web.get(f'/archivos/{i}/{p}', base_url=LOCAL).status_code == 404


def test_personas_y_especialidad(web):
    pon = lambda u, j: web.post(u, json=j, headers=APP, base_url=LOCAL)
    p = pon('/api/personas', dict(nombre='Ana', altura='1,70', sexo='M'))
    assert p.status_code == 200
    assert pon('/api/personas', dict(nombre='ana')).status_code == 400       # repetida
    i = subir(web, b'persona', persona=p.json['id']).json['id']
    m = servidor.meta(i)
    assert m['modalidad'] is None and m['persona_por'] == 'usuario' and servidor.perfil(m)['altura'] == 1.7
    servidor.meta(i, estado='pregunta')
    assert pon(f'/api/lanzamientos/{i}/especialidad', dict(modalidad='jabalina')).status_code == 200
    assert servidor.meta(i)['modalidad'] == 'jabalina' and servidor.eventos_de(servidor.meta(i))[0] == 'limp'
    assert web.delete('/api/personas/' + p.json['id'], headers=APP, base_url=LOCAL).status_code == 200
    assert servidor.meta(i)['persona'] is None


def test_orden_de_los_apoyos():
    assert servidor.orden_bueno(dict(loff=10, ron=14, lon=20, suelta=25))
    assert servidor.orden_bueno(dict(lon=20, suelta=25))                     # de parado no hay más
    assert not servidor.orden_bueno(dict(loff=10, ron=21, lon=20, suelta=25))
