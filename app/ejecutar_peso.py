# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ejecuta skill/analisis-tecnica-peso/scripts/analizar.py tal cual. Solo añade el aviso de progreso para la pantalla."""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'skill', 'analisis-tecnica-peso', 'scripts'))
import analizar

FASES = {'pasada_rapida': 'rapida', 'pasada_fina': 'fina', 'movimiento_camara': 'camara', 'detectar_peso': 'peso'}
_leer = analizar.leer


def leer(video, idxs):
    fase, idxs = FASES.get(sys._getframe(1).f_code.co_name), list(idxs)

    def seguir():
        for k, x in enumerate(_leer(video, idxs)):
            if fase:
                print(f'@@ {fase} {min(1, k / max(1, len(idxs))):.3f}', flush=True)
            yield x
    return seguir()


analizar.leer = leer
analizar.main()
