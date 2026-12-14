# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RTMPose-x Halpe26 (ONNX): 17 puntos COCO + punta, lateral y talón de cada pie. Pose por recorte del atleta."""
import os
import cv2, numpy as np
MEDIA = np.array([123.675, 116.28, 103.53], np.float32); DESV = np.array([58.395, 57.12, 57.375], np.float32)
W, H = 288, 384
URL = ('https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/'
       'rtmpose-x_simcc-body7_pt-body7-halpe26_700e-384x288-7fb6e239_20230606.zip')
# 17 COCO + pies (índices de Halpe26)
INDICES = list(range(17)) + [20, 21, 24, 25]


class RTM:
    def __init__(self, cache):
        import onnxruntime as ort
        p = os.path.join(cache, 'rtmpose-x-halpe26.onnx')
        if not os.path.exists(p):
            import io, urllib.request, zipfile
            print('Descargando RTMPose-x Halpe26 (186 MB)', flush=True)
            z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(URL).read()))
            n = next(x for x in z.namelist() if x.endswith('end2end.onnx'))
            with open(p + '.parte', 'wb') as f: f.write(z.read(n))
            os.replace(p + '.parte', p)
        self.s = ort.InferenceSession(p, providers=['CPUExecutionProvider']); self.e = self.s.get_inputs()[0].name

    def __call__(self, img, caja):
        """img BGR, caja (x0, y0, x1, y1). Devuelve (xy [21,2], conf [21])."""
        x0, y0, x1, y1 = caja; c = np.array([(x0+x1)/2, (y0+y1)/2]); w, h = (x1-x0)*1.25, (y1-y0)*1.25
        if w/h > W/H: h = w*H/W
        k = H/h; M = np.array([[k, 0, W/2 - k*c[0]], [0, k, H/2 - k*c[1]]])
        r = cv2.cvtColor(cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR), cv2.COLOR_BGR2RGB)
        t = ((r.astype(np.float32) - MEDIA)/DESV).transpose(2, 0, 1)[None]
        sx, sy = (o[0] for o in self.s.run(None, {self.e: t}))
        xy = np.stack([sx.argmax(1), sy.argmax(1)], 1)/2.0
        conf = np.clip(np.minimum(sx.max(1), sy.max(1)), 0, 1)
        xy = (xy - [W/2, H/2])/k + c
        return xy[INDICES], conf[INDICES]
