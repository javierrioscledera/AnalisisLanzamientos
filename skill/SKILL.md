---
name: "analisis-tecnica-peso"
description: "Analiza un vídeo lateral de lanzamiento de peso (rotatorio, diestro): fases, ángulo y altura de salida, velocidad y caída, e imágenes anotadas con qué hace y qué mejorar."
---

# Análisis de técnica de lanzamiento de peso (rotatorio, vista lateral)

Para lanzadores **rotatorios y diestros**, con **tomas laterales**. La **estatura** es la referencia de
escala: pregúntala si el usuario no la ha dicho. Analiza como un entrenador: qué está mal,
por qué, cómo corregirlo. Responde en español.

**Objetivo de rapidez**: todo el análisis numérico sale de **un solo comando** (≈1 min con un vídeo
de 30 fps). Tu trabajo es revisar una hoja de eventos, escribir los textos de las fichas y el
informe. No repitas la pose, no hagas hojas de contactos extra ni lecturas de imágenes que no
cambien el diagnóstico.

Si es la primera vez en la conversación, **lee `references/modelo_ideal.md`** (posiciones correctas
fase a fase, cifras de referencia y ejercicios por error). Si ya lo leíste, no lo vuelvas a leer.

Scripts en `scripts/` (ruta relativa a este SKILL.md). Trabaja en una carpeta propia del
directorio de trabajo (p. ej. `trabajo/lanzamiento1`), nunca dentro de la carpeta del skill.

## 1. Un comando

```bash
pip install --break-system-packages ultralytics 2>/dev/null | tail -1   # solo si no está
python3 scripts/analizar.py VIDEO trabajo/l1 --altura 1.80 [--fps-real 240] [--marca M] [--contenedor D]
                            [--ron F --lon F --loff F --suelta F] [--centro F]
```

Qué hace, por orden (todo se guarda en caché; repetir con otros eventos tarda segundos):
1. **Pasada rápida** con YOLO26s-pose a ~10 imágenes/s de vídeo para encontrar el lanzamiento
   (la salida aproximada es la mayor velocidad de la muñeca derecha por encima del hombro).
2. **Pasada fina** solo en la ventana del lanzamiento (−2,3 s / +0,6 s alrededor de la salida) con
   **YOLO26l-pose sobre un recorte que sigue al atleta** (más preciso y ~3 veces más rápido que el
   modelo anterior a imagen completa). Con cámara lenta procesa como mucho 120 imágenes/s reales
   (`--fps-analisis`). `--rapido` usa YOLO26m (algo menos preciso).
3. **Corrige cambios izquierda/derecha** de piernas y brazos entre fotogramas.
4. **Estabiliza la cámara**: si quien graba la mueve, calcula su movimiento con el fondo (flujo
   óptico sin el atleta) y pasa todo a las coordenadas del fotograma de salida.
5. **Detecta el peso en vuelo** con YOLO26m y se queda con las detecciones que siguen una parábola con
   g real saliendo de la mano (bastan 3 fotogramas: con el móvil en vertical el peso sale pronto del
   encuadre). Si YOLO no lo ve, lo busca por movimiento (`peso_movimiento.py`).
6. **Eventos automáticos**: L-off, R-on, L-on, salida y tiempo de vuelo, con la altura del tobillo sobre
   su posición de apoyo. Ajustados con 5 lanzamientos a 30 fps: ±1 fotograma respecto a la imagen.
7. **Medidas** (`medidas.py`): escala con la estatura (segmentos + distancia ojo–tobillo), salida
   (velocidad, ángulo, altura), caída con Monte Carlo, "¿y si…?", datos de fase y `trayectoria.jpg`.
8. **`spec_base.json`** con un fotograma por fase para las fichas.

Modelos: se bajan de GitHub (releases de Ultralytics v8.4.0) a `~/.cache/peso_modelos` la primera
vez. **No uses MediaPipe ni modelos de OpenMMLab/Hugging Face**: sus dominios están bloqueados.

Tiempos orientativos en CPU: vídeo de 30 fps ≈ 1 min; cámara lenta a 240 fps ≈ 3–5 min. Si va a
pasar de ~5 min, ejecútalo en segundo plano con un tiempo de espera largo.

**fps reales**: si el vídeo es a cámara lenta, el archivo suele decir 30 fps aunque se grabara a
120 o 240. Si el usuario no lo dice y el vídeo se ve lento, pregúntalo; si no responde, mira el
aviso de gravedad en `medidas.json` y repite con `--fps-real`.

## 2. Revisar (una sola imagen y un JSON)

1. **Lee `hoja_eventos.jpg`** (L-off, R-on, L-on y salida, con 2 imágenes antes y después de cada
   uno, recortadas al atleta). Comprueba cada evento:
   - R-on: primer fotograma con el pie derecho apoyado en el centro.
   - L-on: primer fotograma con el pie izquierdo apoyado en el contenedor.
   - Salida: el peso acaba de dejar los dedos.
   - L-off: el tobillo puede adelantarlo si el pie pivota sobre la punta; si en la hoja el pie
     izquierdo sigue tocando, el vuelo real es más corto (o ninguno).
   Si alguno está mal, repite con `--ron F --lon F --suelta F` (segundos, usa la caché).
   `eventos.json` avisa de los casos malos: `dudoso` (apoyos inventados: corrígelos siempre) y
   `cambios_lado` ≥ 8 (se confundían las piernas: revísalos con más cuidado).
   Si ha analizado otro momento del vídeo, da el fotograma aproximado de la salida con `--centro F`
   en una carpeta nueva.
2. **Comprueba que la toma es lateral**: `eventos.avance_izq_m` ≥ 1,1 m (lo normal, 1,6–1,9). Si es menor,
   la cámara está en diagonal: **no des velocidad, ángulo ni caída** (salen muy bajas) y di que los
   ángulos articulares son aproximados. Los tiempos sí valen.
3. **Lee `medidas.json`**: `salida.avisos`, `salida.g_estimada` (cerca de 9,81; solo aparece con
   ≥8 puntos, con menos se usa g fija), `escala.diferencia_relativa` (<8 %),
   `salida.puntos_usados` y `fases`.
4. **Si no hay peso en vuelo** o la trayectoria está mal: márcalo a mano. Recorte con rejilla:
   `python3 scripts/rejilla.py zoom trabajo/l1 trabajo/zoom.jpg F1 F2 ... --x0 X --y0 Y --ancho 120 --alto 120`,
   lee el centro del peso, guarda `[[frame, x, y], ...]` (píxeles de cada imagen) y repite con
   `--balon-manual pts.json`. El movimiento de cámara se corrige solo.
5. Solo si un punto del diagnóstico no se ve en la hoja, amplía ese fotograma concreto
   (`trabajo/l1/esqueleto/p_NNNN.jpg`).

## 3. Qué revisar (vista lateral)

Por orden de importancia, con `modelo_ideal.md` como referencia:
1. **R-on → L-on** (`fases.t_Ron_Lon`; orientativo 0,1–0,2 s) y cómo entra al centro (vuelo bajo y
   corto frente a zancada larga con el izquierdo aún en el suelo, `eventos.vuelo_s`).
2. **Se levanta antes de L-on** (`fases.subida_cadera_antes_de_Lon_m` > ~0,03 m).
3. **Bloqueo izquierdo** (`rodilla_izq_en_Lon` → `en_salida`, `rodilla_izq_min_Lon_a_salida`): no
   debe doblarse.
4. **Posición de fuerza**: `rodilla_der_en_Lon` (bien cargada ≈110–130°), `tronco_incl_en_Lon`
   (negativo = hacia atrás, bien).
5. **Recorrido de la mano** de L-on a la salida (élite 1,41–1,69 m; dato aproximado en 2D).
6. **Salida**: ángulo (34–39°), altura (≈1,15–1,22 veces la estatura), velocidad, extensión final.
7. Fases previas (barrido amplio de la derecha, pierna izquierda activa).

El giro del pie derecho y la separación cadera-hombro se ven mal en lateral: valóralos a ojo y di
que son estimaciones. No inventes errores; si algo está bien, dilo.

## 4. Imágenes anotadas (obligatorio)

Copia `spec_base.json` a `spec.json` y rellena para cada fase: `estado` ("mejorar" rojo, "bien"
verde, "neutro"), `haces`, `mejorar` y/o `bien` (1–3 frases cada uno, con una idea para pensar al
lanzar) y `corto` (para el panel). Ajusta `marcas` a lo que comentes (ángulos de rodilla/codo,
`circulo` en un pie, `flecha` hacia donde debería ir la pierna con `a: [x, y]` en píxeles,
`linea` de hombros). Formato completo en la cabecera de `scripts/anotar.py`. Evita poner dos
textos de marca en el mismo punto (se solapan). Añade una ficha extra por cada error principal
si el fotograma de la fase no lo muestra bien.

```bash
python3 scripts/anotar.py trabajo/l1/spec.json trabajo/l1/anotadas
```

Revisa con Read **solo el panel** `00_resumen_4_fases.jpg` (y una ficha si cambiaste marcas).
Entrega en **una sola llamada** a `SendUserFile`, en orden: panel, fichas y `trayectoria.jpg`.

## 5. Informe

Formato fijo, corto, para el próximo entrenamiento:
1. **Resumen en una frase.**
2. **Los 2–3 errores principales**: qué pasa (segundo del vídeo y nombre de la ficha), por qué
   importa, causa probable, **una corrección** para pensar al lanzar y **2–3 ejercicios**
   (tabla de `modelo_ideal.md`).
3. **Lo que está bien** (una o dos cosas).
4. **Datos medidos** (tabla): R-on → L-on, vuelo, L-on → salida, rodilla derecha en R-on y en L-on,
   rodilla izquierda de L-on a la salida, tronco en L-on, recorrido de la mano; nota de fiabilidad.
5. **Salida y caída**: velocidad, ángulo, altura frente a lo esperable, caída estimada con su
   intervalo, comparación con la marca real si la dio (si no, pregúntala), "¿y si…?". Una línea
   con la escala, si se corrigió movimiento de cámara y la fiabilidad de la trayectoria.
6. Si hay otros vídeos en la conversación, **compara** (¿baja R-on → L-on? ¿sube la velocidad?).

## 6. Cómo grabar (dilo solo si el vídeo limita el análisis)

- Lateral, lo más perpendicular posible a la dirección del lanzamiento, **trípode fijo** a 8–10 m
  y a la altura de la cadera (si se mueve la cámara se corrige, pero se pierde precisión).
- En el plano: lanzador entero, círculo completo y los primeros 2–3 m del vuelo del peso.
- Cámara lenta (120–240 fps), decir a cuántos fps se grabó y mandarlo como documento.

## Límites

**Precisión de la caída**: la escala varía un ±3 % entre vídeos, que son unos ±0,7 m. En los dos
lanzamientos comprobados con cinta a 30 fps se pasó entre un 3 y un 10 %. Dilo, no presumas de decimales y pide siempre la marca real. Un lanzamiento con más velocidad
estimada no tiene por qué ser el más largo: manda la marca real.

Pose 2D con 17 puntos (sin talón ni punta del pie): el giro del pie derecho se valora a ojo. Un
modelo con puntos en los pies (RTMPose Halpe26 vía `rtmlib`) lo mediría, pero sus modelos se
descargan de download.openmmlab.com, bloqueado aquí. Con 30 fps cada imagen son 0,033 s: los
tiempos de fase tienen ese margen y la altura de salida ±0,1–0,2 m. Esto no sustituye a un
entrenador en directo.
