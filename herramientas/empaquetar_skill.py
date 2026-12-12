"""Crea dist/analisis-tecnica-peso.skill: el motor de análisis empaquetado como skill de Claude."""
import os
import zipfile

RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
MOTOR, SKILL = os.path.join(RAIZ, 'app', 'motor'), os.path.join(RAIZ, 'skill')
NOMBRE = 'analisis-tecnica-peso'


def main():
    archivos = {'SKILL.md': os.path.join(SKILL, 'SKILL.md'), 'scripts/rejilla.py': os.path.join(SKILL, 'rejilla.py'),
                'references/modelo_ideal.md': os.path.join(MOTOR, 'modelo_ideal.md')}
    for n in ('analizar.py', 'anotar.py', 'medidas.py', 'peso_movimiento.py'):
        archivos['scripts/' + n] = os.path.join(MOTOR, n)
    for n in sorted(os.listdir(os.path.join(MOTOR, 'fuentes'))):
        archivos['scripts/fuentes/' + n] = os.path.join(MOTOR, 'fuentes', n)
    os.makedirs(os.path.join(RAIZ, 'dist'), exist_ok=True)
    destino = os.path.join(RAIZ, 'dist', NOMBRE + '.skill')
    with zipfile.ZipFile(destino, 'w', zipfile.ZIP_DEFLATED) as z:
        for dentro, fuera in archivos.items():
            z.write(fuera, f'{NOMBRE}/{dentro}')
    print(os.path.normpath(destino))


if __name__ == '__main__':
    main()
