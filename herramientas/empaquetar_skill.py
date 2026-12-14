"""Crea dist/*.skill: las skills de peso, disco y jabalina, listas para guardarlas en Claude."""
import pathlib
import zipfile

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def main():
    (RAIZ / 'dist').mkdir(exist_ok=True)
    for skill in sorted(p.parent for p in (RAIZ / 'skill').glob('*/SKILL.md')):
        destino = RAIZ / 'dist' / f'{skill.name}.skill'
        with zipfile.ZipFile(destino, 'w', zipfile.ZIP_DEFLATED) as z:
            for p in sorted(skill.rglob('*')):
                if p.is_file() and '__pycache__' not in p.parts:
                    z.write(p, p.relative_to(skill.parent).as_posix())
        print(destino)


if __name__ == '__main__':
    main()
