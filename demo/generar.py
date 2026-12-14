"""Crea datos de demostración con un lanzador sintético, para ver la app sin grabar ni descargar nada.

  python demo/generar.py            # crea demo/datos (tarda unos minutos)
  python demo/generar.py --abrir    # además arranca la app con esos datos en http://127.0.0.1:8765

Todo es inventado: ni los lanzamientos, ni las marcas, ni las fechas son de una persona real.
"""
import argparse
import contextlib
import io
import os
import shutil
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
DATOS = os.path.join(AQUI, 'datos', 'lanzamientos')

GENTE = {'demo0001': dict(nombre='Lanzador A', altura=1.8, sexo='H', lado='diestro'), 'demo0002': dict(nombre='Lanzador B', altura=1.8, sexo='H', lado='diestro')}

# día, v, ángulo, derecho→izquierdo, con marca real (los dos últimos del 20 de abril son del segundo lanzador)
SERIE = [
    ('2024-03-02', 9.2, 31, .33, False), ('2024-03-16', 9.5, 33, .30, True), ('2024-03-16', 9.3, 32, .32, True),
    ('2024-04-06', 9.8, 35, .27, True), ('2024-04-20', 10.1, 34, .23, False), ('2024-05-11', 10.5, 36, .20, True),
    ('2024-05-11', 10.2, 38, .22, True), ('2024-04-20', 8.9, 33, .31, True), ('2024-04-20', 9.1, 35, .29, True),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--abrir', action='store_true', help='arranca la app al terminar')
    a = ap.parse_args()
    os.environ['PESO_DATOS'] = DATOS
    os.environ['PESO_DRIVE'] = os.path.join(AQUI, 'sin_drive')      # la demo no mira el Drive de nadie
    sys.path[:0] = [AQUI, os.path.join(AQUI, '..', 'app')]
    if not os.path.isdir(DATOS):
        os.makedirs(DATOS)
        import servidor
        from lanzador import Lanzamiento
        servidor.guardar_json(servidor.PERSONAS, GENTE)
        for n, (dia, v, ang, t, con_marca) in enumerate(SERIE, 1):
            print(f'Lanzamiento {n} de {len(SERIE)}…', flush=True)
            i = f'{dia.replace("-", "")}-1200{n:02d}-{n:04x}'
            d = os.path.join(DATOS, i)
            os.makedirs(d)
            x = Lanzamiento(v=v, angulo=ang, t_apoyos=t, semilla=n)
            video = os.path.join(d, 'video.webm')
            x.grabar(video)
            with contextlib.redirect_stdout(io.StringIO()):
                x.analizar(video, d)
            servidor.meta(i, nombre=f'Demo {n}', dia=dia, fecha=dia + 'T12:00', video='video.webm', altura=x.estatura, fps_real=None,
                          marca=round(x.marca, 2) if con_marca else None, huella=f'demo-{n}', modalidad='peso', modalidad_por='usuario',
                          persona='demo0002' if n > 7 else 'demo0001', persona_por='usuario', motor=servidor.version_motor())
            servidor.informe_automatico(i)
            servidor.meta(i, estado='listo', progreso=1, paso='', version=n)
            shutil.rmtree(os.path.join(d, '_tmp'), ignore_errors=True)
    print('Datos de demostración en', DATOS)
    if a.abrir:
        import servidor
        print(f'App en http://127.0.0.1:{servidor.PUERTO}  (Ctrl+C para salir)')
        servidor.arrancar()


if __name__ == '__main__':
    main()
