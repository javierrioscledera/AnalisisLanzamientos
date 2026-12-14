---
name: "analisis-tecnica-peso"
description: "Analiza un vídeo lateral de lanzamiento de peso (giro completo, medio giro o de parado; diestro): fases, salida, caída e imágenes anotadas con qué hace y qué mejorar."
---

# Análisis de técnica de lanzamiento de peso (rotatorio, vista lateral)

Para lanzadores **rotatorios y diestros**. Pide la estatura, que es la referencia de escala y, si se saben, el peso y la
envergadura (`--peso`, `--envergadura`). Hacen falta **tomas laterales**. Analiza como un entrenador: qué está mal,
por qué, cómo corregirlo. Responde en español.

**Objetivo de rapidez**: todo el análisis numérico sale de **un solo comando** (≈1,5 min con `--motor yolo`, ≈3 min con RTMPose en un vídeo de 30 fps; cada fotograma se decodifica una sola vez y el peso se busca en un recorte alrededor del atleta). Tu trabajo es revisar una hoja de eventos, escribir los textos de las fichas y el
informe. No repitas la pose, no hagas hojas de contactos extra ni lecturas de imágenes que no
cambien el diagnóstico.

Si es la primera vez en la conversación, **lee `references/modelo_ideal.md`** (posiciones correctas
fase a fase, cifras de referencia y ejercicios por error). Si ya lo leíste, no lo vuelvas a leer.

Scripts en `scripts/` (ruta relativa a este SKILL.md). Trabaja en una carpeta propia del
directorio de trabajo (p. ej. `trabajo/lanzamiento1`), nunca dentro de la carpeta del skill.

## 1. Un comando

```bash
pip install --break-system-packages ultralytics 2>/dev/null | tail -1   # solo si no está
python3 scripts/analizar.py VIDEO trabajo/l1 --altura 1.80 [--tipo giro|medio|parado] [--fps-real 240]
        [--marca M] [--calibracion "est:real,est:real"] [--circulo F:x1,y1,x2,y2] [--contenedor D]
        [--ron F --lon F --loff F --suelta F] [--centro F]
```

- `--tipo`: **giro** (por defecto, giro completo), **medio** (medio giro: el derecho ya está en el centro y
  pivota; no hay R-on ni vuelo) o **parado** (desde la posición de fuerza: no hay cambios de apoyo; "Fuerza"
  es el momento de cadera más baja antes de soltar). Si el usuario no lo dice, míralo en la hoja de eventos.
- `--calibracion`: pares *estimación:marca real* de otros lanzamientos **con esta versión** (ver Límites). Con
  2 o más, `medidas.json` añade `caida.calibrada`. Pide siempre la marca real y guárdala en la conversación.
- `--envergadura` y `--peso`: perfil del atleta (ajustan la altura de salida esperada y el tipo de lanzador).
  Compara siempre con atletas de su tipo de cuerpo, no con un modelo único: lee `references/tipos_lanzador.md`
  la primera vez (junto con `modelo_ideal.md`).
- `--circulo`: si el círculo se ve, marca los dos extremos de su **diámetro largo** (2,135 m) en un fotograma
  (léelos con `rejilla.py zoom`). Es la escala más fiable y pasa por delante de las demás.

Qué hace (todo queda en caché; repetir con otros eventos tarda segundos):
1. **Pasada rápida** (YOLO26s-pose, ~10 imágenes/s) con **todas las personas**, unidas en pistas por
   continuidad. El lanzador es la pista con más **movimiento de la pose respecto a su propia cadera**: no
   importa quién salga más grande (alguien en primer plano) ni que la cámara le siga. El lanzamiento es el
   segundo de más actividad.
2. **Pasada fina** (YOLO26l-pose sobre un recorte) siguiendo al lanzador **por continuidad, no por tamaño**:
   si le pierde no salta a otra persona. Marca `ocl` cuando alguien le tapa (está delante y su caja le cubre).
   Con **poca o mucha luz** corrige brillo y contraste (gamma + CLAHE) antes de los modelos, decidido una vez por vídeo (sin parpadeo entre fotogramas).
3. Corrige cambios izquierda/derecha y detecta **qué mano lanza** con la trayectoria del peso (si el vídeo
   está en espejo, intercambia los lados). **Estabiliza la cámara** (flujo óptico del fondo, sin el atleta).
   Si después de soltar el atleta sale del encuadre o se cruza alguien, corta el seguimiento ahí.
4. **Limpia los puntos**: quita los de poca confianza, los tapados, los saltos imposibles respecto a la
   mediana local y los huesos más largos de lo posible; rellena huecos de hasta ~0,13 s.
5. **Salida**: brazo derecho estirado por encima de la cabeza, anclado al primer fotograma en que el peso se
   ve volando (busca el peso en todo el tramo). En la medida fina, la salida es el último fotograma en que la
   mano va a la velocidad del peso.
6. **Escala** (px/m en el fotograma de salida), de más a menos fiable: círculo > **de pie fuera del
   lanzamiento** (ojos–tobillos con el atleta quieto y erguido hasta 3 s antes o después, pasado al fotograma
   de salida aunque la cámara haga zoom) > pierna estirada (cadera–tobillo = 0,491·H) > muslo y pierna. Solo
   con fotogramas sin nadie delante. Después se combina con la **escala del propio peso por la gravedad**
   (con ≥ 6 puntos limpios la parábola dice a qué escala está el peso).
7. **Perspectiva del peso**: si el radio aparente del peso cambia (se acerca o se aleja de la cámara), los
   puntos se pasan a la profundidad de la salida antes del ajuste (`salida.peso_se_acerca_pct`).
8. Eventos, medidas, `trayectoria.jpg`, `hoja_eventos.jpg`, `spec_base.json` (fases según `--tipo`) y **`tipo.json`**:
   tipo de lanzador en cuatro ejes (cuerpo, final con pies fijos o con cambio de pies, empuje rápido o largo,
   salida horizontal o vertical), con su confianza. Explícalo con `references/tipos_lanzador.md`; con confianza
   baja o nula, dilo y no lo rellenes. Con un solo lanzamiento el tipo es provisional.
9. **`comparativa.json`** (referencias por nivel y tipo) y **`mejoras.json`** (metros que ganaría), en la sección 3 y el informe.

**Motor de pose** (`--motor`, por defecto `rtm`): **RTMPose-x Halpe26** sobre la caja del atleta (YOLO26m la sigue),
con **talón y punta de cada pie**. En vídeos reales tiembla ~35 % menos que YOLO26l y permite apoyos con el
punto del pie que toca el suelo y una estimación del giro del pie derecho (`fases.pie_der_orientacion_grados`:
0° = punta hacia donde vuela el peso; experimental en lateral). Tarda unas 2 veces más que YOLO (≈3 min a 30 fps).
El modelo (`rtmpose-x-halpe26.onnx`, 200 MB) se descarga de download.openmmlab.com a `~/.cache/peso_modelos`.
Si no hay forma, el análisis pasa solo a `--motor yolo` (sin puntos del pie) y lo dice en el registro.
`pip install onnxruntime` si falta. Los YOLO26 se bajan de GitHub (Ultralytics v8.4.0). **No uses MediaPipe.**

Tiempos en CPU: vídeo de 30 fps ≈ 1–2 min; cámara lenta a 240 fps ≈ 4–6 min (en segundo plano si pasa de 5).

**fps reales**: si el vídeo es a cámara lenta, el archivo suele decir 30 fps aunque se grabara a 120 o 240.
Si no está claro, pregúntalo; si no responde, mira `g_estimada` y repite con `--fps-real`.

## 2. Revisar (una sola imagen y un JSON)

1. **Lee `hoja_eventos.jpg`** y comprueba cada evento (R-on: derecho apoyado en el centro; L-on: izquierdo
   apoyado en el contenedor; salida: el peso acaba de dejar los dedos; L-off: puede adelantarse si el pie
   pivota sobre la punta). Si alguno está mal: `--ron/--lon/--loff/--suelta` (segundos). Si ha analizado
   otro momento del vídeo: `--centro F` en una carpeta nueva. `eventos.json` avisa con `dudoso` (corrígelo
   siempre) y `cambios_lado` ≥ 8 (o ≥ 10 % de los fotogramas a 60 fps o más). Los apoyos dudosos no anulan la caída: la salida sale del vuelo del peso.
2. **¿Es lateral?** Giro completo: `eventos.avance_izq_m` ≥ 1,1 m (lo normal 1,6–1,9); medio giro: ≥ 0,7 m.
   Si no, **no des velocidad, ángulo ni caída** (el script ya la anula: `caida.valida = false`); los tiempos sí valen. En parado, fíate de la trayectoria
   solo si `g_estimada` sale entre 8 y 12.
3. **Lee `medidas.json`**: `salida.avisos`, `escala.metodo` y `escala.fuentes` (diferencia < 8 %),
   `salida.puntos_usados`, `g_estimada`, `peso_se_acerca_pct`, `info.limpieza` (puntos corregidos y
   fotogramas tapados) y `fases`.
4. **Sin peso en vuelo** o trayectoria mala: márcalo a mano. Recorte con rejilla:
   `python3 scripts/rejilla.py zoom trabajo/l1 trabajo/zoom.jpg F1 F2 ... --x0 X --y0 Y --ancho 120 --alto 120`,
   lee el centro del peso, guarda `[[frame, x, y], ...]` (píxeles de cada imagen) y repite con
   `--balon-manual pts.json`. El movimiento de cámara se corrige solo.
5. Solo si algo del diagnóstico no se ve en la hoja, amplía ese fotograma (`esqueleto/p_NNNN.jpg`).

## 3. Qué revisar (vista lateral)

**`comparativa.json`** (también sale al final del comando) compara cada medida con su referencia según el **nivel**
(sale de la marca real: iniciación < 10 m, desarrollo < 14, nacional < 18, élite; con `--sexo M`, 9/13/17; o `--nivel`)
y el tipo de lanzamiento. Estados: `revisar` = mirar ahí · `limite` = fuera, pero dentro del error de medida (no lo
llames fallo) · `estilo` = propio de su tipo, no lo corrijas · `dudoso` = depende de un apoyo sin confirmar. Los
umbrales por nivel son de esta skill; las cifras de referencia, de élite. Confirma en la imagen cada `revisar`.

Por orden de importancia, con `modelo_ideal.md` como referencia:
1. **R-on → L-on** (`fases.t_Ron_Lon`; élite 0,22–0,24 s) y **L-on → salida** (`fases.t_Lon_salida`; élite
   0,10–0,12 s; si sale el doble, es lo que más velocidad cuesta), y cómo entra al centro (vuelo bajo y
   corto frente a zancada larga con el izquierdo aún en el suelo, `eventos.vuelo_s`).
2. **Se levanta antes de L-on** (`fases.subida_cadera_antes_de_Lon_m` > ~0,03 m).
3. **Bloqueo izquierdo** (`rodilla_izq_en_Lon` → `en_salida`, `rodilla_izq_min_Lon_a_salida`): no
   debe doblarse.
4. **Posición de fuerza**: `rodilla_der_en_Lon` (bien cargada ≈110–130°), `tronco_incl_en_Lon`
   (negativo = hacia atrás, bien).
5. **Recorrido de la mano** de L-on a la salida (élite 1,41–1,69 m; dato aproximado en 2D).
6. **Salida**: ángulo (34–39°, o su óptimo individual si ya se calculó), altura frente a
   `referencia_altura_salida` (1,09–1,17 × estatura, ajustada por envergadura), velocidad, extensión final.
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
3. **Metros que ganarías** (`mejoras.json`): tabla con ajuste, ahora, objetivo y metros, partiendo de la marca real.
   En peso son física pura: velocidad, ángulo hasta su óptimo propio (descontando la velocidad que se pierde) y altura.
   Los fallos técnicos no tienen metros publicados: di que su efecto es la velocidad. **No sumes los ajustes.**
4. **Tipo de lanzador** (`tipo.json`): en qué se nota y qué implica; provisional con un solo vídeo.
5. **Lo que está bien** (una o dos cosas).
6. **Datos medidos** (tabla, con la referencia y el estado de `comparativa.json`): R-on → L-on, vuelo, L-on → salida, rodilla derecha en R-on y en L-on,
   rodilla izquierda de L-on a la salida, tronco en L-on, recorrido de la mano; nota de fiabilidad.
7. **Salida y caída**: velocidad, ángulo, altura frente a lo esperable, caída estimada con su
   intervalo, comparación con la marca real si la dio (si no, pregúntala), "¿y si…?". Una línea
   con la escala, si se corrigió movimiento de cámara y la fiabilidad de la trayectoria.
8. Si hay otros vídeos analizados, **compara** con `comparar.py` (abajo).

## 5b. Comparar lanzamientos (de la skill de jabalina)

```bash
python3 scripts/comparar.py par trabajo/l1 trabajo/l2 trabajo/l1_l2 [--sinc inicio|apoyos|salida] [--lento 4]
python3 scripts/comparar.py historial trabajo
```
- `par` da `comparacion.mp4` (los dos lado a lado, al mismo tamaño), `momentos.jpg` (los cinco instantes) y la tabla de
  diferencias: `apoyos` hace coincidir L-off, R-on y L-on (posiciones); `salida` deja a cada uno a su velocidad (ritmo).
- Revisa antes los apoyos de los dos. Comenta solo lo que sale como «diferencia clara». Entrega el vídeo y `momentos.jpg`.
- `historial` reúne todos los análisis de una carpeta en `historial.csv` (evolución y si el tipo se repite: con 3 o más
  iguales deja de ser provisional). Útil cuando el usuario mande varios entrenamientos.

## 6. Cómo grabar (dilo solo si el vídeo limita el análisis)

- Lateral, lo más perpendicular posible a la dirección del lanzamiento, **trípode fijo** a 8–10 m
  y a la altura de la cadera (si se mueve la cámara se corrige, pero se pierde precisión).
- En el plano: lanzador entero, círculo completo y los primeros 2–3 m del vuelo del peso.
- Cámara lenta (120–240 fps), decir a cuántos fps se grabó y mandarlo como documento.

## Límites

**Precisión de la caída**: con pocos lanzamientos reales medidos, sin ajustar se pasa entre un 1 y un 13 %. Con 2 o más pares
`estimada:real` (en `--calibracion` o en la lista `calibracion_actual.pares` de `references/casos_prueba.json`, que cada uno crea con
sus marcas) sale `caida.calibrada`. Da la **marca ajustada como principal**, la sin ajustar al lado y el intervalo. Cada vez que el
usuario dé la marca real de una toma lateral válida, **añade el par** a esa lista. Un lanzamiento con más velocidad estimada no tiene
por qué ser el más largo.
Casos en que la skill **no da distancia** (`caida.valida = false`, sin `trayectoria.jpg`): toma de espaldas o en
diagonal, o salida imposible (ángulo fuera de 15–50°, altura fuera de 1,4–2,7 m, velocidad fuera de 6–16 m/s).
Con el atleta a menos de ~180 px de alto (`caida.orientativa`, p. ej. los vídeos de WhatsApp de 60 fps grabados
desde lejos) la escala falla un 10–15 % y la caída un 20–30 %: dalo como orientativo y pide grabar más cerca.

**Ángulo óptimo propio**: con 3 o más lanzamientos laterales fiables de ángulos distintos,
`python3 scripts/optimo_individual.py trabajo/*/medidas.json` calcula su ángulo óptimo individual (Linthorne).
Úsalo en lugar del rango general cuando exista.

**Casos de prueba**: `references/casos_prueba.json` guarda los eventos comprobados a ojo y las marcas reales.
Si cambias los scripts, comprueba que esos casos siguen saliendo igual (±1 fotograma).

Pose 2D con 17 puntos (sin talón ni punta del pie): el giro del pie derecho se valora a ojo. Un
modelo con puntos en los pies (RTMPose Halpe26 vía `rtmlib`) lo mediría, pero sus modelos se
descargan de download.openmmlab.com, bloqueado aquí. Con 30 fps cada imagen son 0,033 s: los
tiempos de fase tienen ese margen y la altura de salida ±0,1–0,2 m. Esto no sustituye a un
entrenador en directo.
