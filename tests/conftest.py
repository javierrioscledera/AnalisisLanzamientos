import os
import tempfile

# la app guarda los datos donde diga PESO_DATOS: hay que fijarlo antes de importarla
os.environ['PESO_DATOS'] = tempfile.mkdtemp(prefix='peso-pruebas-')
os.environ['PESO_PUERTO'] = '8765'
os.environ['PESO_PUERTO_MOVIL'] = '8766'
