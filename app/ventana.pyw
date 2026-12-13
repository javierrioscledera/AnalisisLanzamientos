# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Abre la app en su propia ventana. Al cerrarla se para todo."""
import os, sys, threading, time, urllib.request

if sys.stdout is None:                      # pythonw no tiene consola
    sys.stdout = sys.stderr = open(os.devnull, 'w')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webview
import servidor

URL = f'http://127.0.0.1:{servidor.PUERTO}/'


def viva():
    try:
        return urllib.request.urlopen(URL, timeout=1).status == 200
    except OSError:
        return False


if not viva():                              # si ya está abierta, esta ventana usa la misma
    threading.Thread(target=servidor.arrancar, daemon=True).start()
    for _ in range(60):
        if viva():
            break
        time.sleep(.25)
webview.create_window('Análisis de lanzamiento', URL, width=1280, height=860, min_size=(420, 600))
webview.start(private_mode=False, storage_path=os.path.join(os.path.expanduser('~'), 'AnalisisPeso', 'navegador'),
              icon=os.path.join(servidor.AQUI, 'web', 'icono.ico'))
servidor.parar()
os._exit(0)
