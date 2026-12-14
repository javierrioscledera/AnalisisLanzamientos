import os
import tempfile

# la app guarda los datos donde diga PESO_DATOS: hay que fijarlo antes de importarla
os.environ['PESO_DATOS'] = os.path.join(tempfile.mkdtemp(prefix='peso-pruebas-'), 'lanzamientos')
os.environ['PESO_PUERTO'] = '8765'
