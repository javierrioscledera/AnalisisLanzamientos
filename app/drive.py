# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Carpeta de Google Drive de donde salen los vídeos nuevos.

Usa la unidad que crea «Google Drive para ordenador» (normalmente G:\\Mi unidad): la app no guarda contraseñas ni
habla con Google. Solo lee: nunca cambia ni borra nada de Drive.
"""
import glob, os

NOMBRES = ('Mi unidad', 'My Drive')


def raices():
    if os.environ.get('PESO_DRIVE'):            # para las pruebas
        return [os.path.normpath(os.environ['PESO_DRIVE'])]
    casa = os.path.expanduser('~')              # en modo «duplicar archivos» la carpeta está en el usuario
    sitios = [os.path.join(u, n) for u in os.listdrives() for n in NOMBRES]
    sitios += [p for n in NOMBRES for p in glob.glob(os.path.join(glob.escape(casa), n + '*'))]
    return [p for p in sitios if os.path.isdir(p)]


def dentro(ruta, base):
    r, b = (os.path.normcase(os.path.abspath(x)) for x in (ruta, base))
    return r == b or r.startswith(b.rstrip('\\/') + os.sep)


def carpetas(ruta):
    """Subcarpetas de una carpeta de Drive. Sin ruta, la unidad entera (o la lista, si hay varias cuentas)."""
    rs = raices()
    if not ruta:
        if len(rs) != 1:
            return dict(ruta='', nombre='Google Drive', sube=None, carpetas=[dict(nombre=r, ruta=r) for r in rs])
        ruta = rs[0]
    raiz = next((r for r in rs if dentro(ruta, r)), None)
    if not raiz:
        raise ValueError('Esa carpeta no está en Google Drive.')
    with os.scandir(ruta) as it:
        sub = sorted((x.name for x in it if x.is_dir() and not x.name.startswith(('.', '$'))), key=str.casefold)
    arriba = None if os.path.normcase(ruta) == os.path.normcase(raiz) else os.path.dirname(ruta)
    return dict(ruta=ruta, nombre=os.path.basename(ruta), sube=arriba, carpetas=[dict(nombre=n, ruta=os.path.join(ruta, n)) for n in sub])


def videos(base, tipos, tamanos, ocultos, tope=200):
    """Vídeos de la carpeta y sus subcarpetas que no están ya en la app (mismo tamaño exacto), el más reciente primero."""
    r = []
    for d, sub, fs in os.walk(base):
        sub[:] = [x for x in sub if not x.startswith(('.', '$'))]
        for f in fs:
            if os.path.splitext(f)[1].lower() not in tipos or f.startswith('.'):
                continue
            try:
                s = os.stat(os.path.join(d, f))
            except OSError:
                continue
            rel = os.path.relpath(os.path.join(d, f), base)
            if s.st_size and s.st_size not in tamanos and f'{rel}|{s.st_size}' not in ocultos:
                r.append(dict(ruta=rel, nombre=f, bytes=s.st_size, t=s.st_mtime))
    unicos = {}                             # el mismo vídeo subido dos veces («… (1).mp4») sale una sola vez
    for x in sorted(r, key=lambda x: (len(x['nombre']), x['ruta'])):
        unicos.setdefault(x['bytes'], x)
    return sorted(unicos.values(), key=lambda x: -x['t'])[:tope]
