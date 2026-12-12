import datetime
import io

import pytest
import servidor

LOCAL = f'http://127.0.0.1:{servidor.PUERTO}'
MOVIL = f'http://192.168.1.20:{servidor.PUERTO_MOVIL}'
APP = {'X-App': '1'}


@pytest.fixture
def web():
    servidor.movil['activo'] = False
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


@pytest.mark.parametrize('cambio', [dict(nombre='nota.txt'), dict(dia=''), dict(altura='abc'), dict(altura='5'), dict(marca='99'),
                                    dict(dia=(datetime.date.today() + datetime.timedelta(2)).isoformat())])
def test_rechaza_datos_malos(web, cambio):
    r = subir(web, b'malo', **cambio)
    assert r.status_code == 400 and r.json['error']


def test_protege_la_app_local(web):
    assert web.get('/api/lanzamientos', base_url=LOCAL).status_code == 200
    assert web.get('/api/lanzamientos', base_url=f'http://atacante.example:{servidor.PUERTO}').status_code == 403
    assert web.post('/api/movil', json={'activo': True}, base_url=LOCAL).status_code == 403      # sin la cabecera X-App


def test_el_movil_necesita_la_clave(web):
    assert web.get('/', base_url=MOVIL).status_code == 403                  # acceso cerrado
    servidor.movil['activo'] = True
    assert web.get('/', base_url=MOVIL).status_code == 403                  # abierto, pero sin clave
    assert web.get('/?k=mala', base_url=MOVIL).status_code == 403
    assert web.get('/?k=' + servidor.config()['clave'], base_url=MOVIL).status_code == 302
    assert web.get('/api/lanzamientos', base_url=MOVIL).status_code == 200  # con la cookie


def test_solo_sirve_archivos_permitidos(web):
    i = subir(web, b'archivos').json['id']
    assert web.get(f'/archivos/{i}/video.mp4', base_url=LOCAL).status_code == 200
    for p in ('meta.json', '../config.json', '..%2Fconfig.json', 'registro.txt'):
        assert web.get(f'/archivos/{i}/{p}', base_url=LOCAL).status_code == 404
