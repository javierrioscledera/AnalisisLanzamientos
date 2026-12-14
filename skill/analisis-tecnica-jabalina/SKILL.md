---
name: "analisis-tecnica-jabalina"
description: Analiza un vídeo lateral de lanzamiento de jabalina (diestro o zurdo), le asigna su tipo (látigo o palanca, apoyo corto o largo, lineal, envolvente o por encima) y adapta el análisis a ese tipo, a su sexo y a su nivel. Mide carrera, cruce, bloqueo, rodillas, codo, tronco, ángulo de salida y de ataque, calcula cuántos metros ganaría con cada ajuste y genera imágenes anotadas con qué hace y qué mejorar. Úsala siempre que el usuario mande un vídeo de jabalina o pregunte por su técnica, sus errores, qué tipo de lanzador es, cuánto podría mejorar o cómo compararse con otro lanzador de jabalina, aunque no pida "análisis". Para peso usa analisis-tecnica-peso y para disco analisis-tecnica-disco.
---

# Análisis de técnica de lanzamiento de jabalina (vista lateral, diestros y zurdos)

Analiza como un entrenador: **qué tipo de lanzador es**, qué está mal *para ese tipo y ese nivel*, por qué, cómo corregirlo y **cuántos metros
ganaría**. Responde en español. Lo que no importa aquí es predecir dónde cae la jabalina: no des una distancia estimada.

La primera vez en la conversación lee `references/tipos_lanzador.md` y `references/modelo_ideal.md`.
Trabaja en una carpeta propia (p. ej. `trabajo/j1`), nunca dentro de la skill.

## 1. Datos que necesitas

Estatura y sexo son obligatorios. Pide también, en un solo mensaje y sin insistir: marca del lanzamiento, peso de la jabalina si no es la absoluta
(800 g hombres, 600 g mujeres), y si es cámara lenta, a cuántos fps se grabó. La marca importa: de ella salen el nivel y los metros.

## 2. Un comando

```bash
pip install ultralytics onnxruntime pandas     # solo si faltan
python scripts/analizar.py VIDEO trabajo/j1 --altura 1.80 --sexo H [--marca 52.3] [--jabalina 700] [--nivel desarrollo] [--fps-real 240] [--linea 3.5]
```


RTMPose da el cuerpo con talón y punta del pie. La jabalina se busca por movimiento, en la mano y en vuelo. Tarda 2–4 min en CPU (cada fotograma se decodifica una sola vez; con poca o mucha luz corrige brillo y contraste, decidido una vez por vídeo); si el vídeo es
largo, acota con `--desde F --hasta F`. Los modelos se bajan la primera vez a `~/.cache/peso_modelos`. Sin RTMPose, `--motor yolo` (apoyos menos precisos).

- **Varios lanzamientos**: el comando los lista. Analiza cada uno con `--centro F` en carpeta nueva.
- **Cámara lenta**: da siempre `--fps-real`. Si sale `toma.aviso_fps`, pregunta.
- **Sentido**: lo detecta solo. Si el tronco o la mano salen con el signo cambiado y no hay vuelo, mira `eventos.sentido` (1 = derecha) y usa `--sentido`.
- **Modo**: detecta solo `carrera`, `pasos` (3–5 pasos) o `parado`. Si falla, `--modo`.
- **Nivel**: `iniciacion`, `desarrollo`, `nacional` o `elite`. Sale de la marca solo con la jabalina absoluta; en menores o veteranos, indícalo tú.
- **Cámara inclinada**: se corrige sola con los apoyos (`toma.inclinacion`). En parado no puede: si el suelo se ve torcido, mide los grados y pásalos con
  `--horizonte` (+ = el suelo baja hacia la derecha). Si la corrección es absurda (pista en cuesta, toma muy oblicua), `--horizonte 0`.
- **Línea**: si se ve, estima en metros la distancia del pie de bloqueo a la línea y pásala con `--linea`: suelen ser los metros más fáciles.
- **Zurdos** (mecanismo de la skill de disco): se detectan solos (brazo izquierdo claramente más rápido) y se analizan en espejo,
  como si fueran diestros: "derecha" es siempre el brazo que lanza y **las imágenes salen en espejo** (dilo). Si falla, `--zurdo`
  o `--diestro`. Con `--jabalina-manual`, lee los puntos en las imágenes de la skill (ya en espejo). `medidas.zurdo` lo confirma.

## 3. Revisar antes de sacar conclusiones

Todo depende de los apoyos y de que la línea seguida sea la jabalina:

1. **`hoja_eventos.jpg`**. L-on impulso (último apoyo izquierdo antes del cruce), L-off, R-on (último apoyo derecho), L-on bloqueo y Salida (la jabalina
   acaba de dejar la mano). Corrige con `--limp --loff --ron --lon --suelta F`; repetir tarda menos, porque usa la caché.
   Empieza por `eventos.dudosos`. Con `eventos.dudoso: true`, corrígelos siempre. Una confianza alta no es garantía.
2. **`hoja_jabalina.jpg`**. La línea debe ir encima de la jabalina y el punto, en la punta. Magenta = en vuelo; amarilla = en la mano; gris = no se fía.
   Si la de vuelo está mal o falta: `python scripts/rejilla.py zoom trabajo/j1 zoom.jpg F1 F2 F3 --x0 X --y0 Y --ancho 300 --alto 300`, lee punta y cola en
   3 o más fotogramas, guarda `[[fotograma, x_punta, y_punta, x_cola, y_cola], ...]` y repite con `--jabalina-manual pts.json`.
3. **`medidas.json`**. Si un aviso dice que la velocidad no cuadra con la marca, casi siempre son los fps o la estatura: arréglalo antes
   de seguir. Si `toma.lateral` es falso o `salida` es nula o tiene `avisos`, **no des velocidad ni ángulos de la jabalina**. Los tiempos siguen valiendo; los ángulos del cuerpo son aproximados.

## 4. Tipo de lanzador

`tipo.json` da brazo, ritmo y trayectoria con su confianza. La **alineación no se puede medir de lado**: decídela mirando la imagen con
`tipos_lanzador.md`, repite con `--alineacion lineal|envolvente|por_encima` y di que es a ojo. Si no se distingue, déjala sin definir y pide un vídeo desde atrás.
- Confianza baja, nula o `indeterminado`: dilo, no lo rellenes. Con un solo lanzamiento, el tipo es provisional.
- `encogido` no es un tipo: es un fallo de formación.

## 5. Diagnóstico adaptado

`comparativa.json` compara cada medida con su referencia según sexo, nivel, modo y tipo. A los hombres que no son élite los compara con 113 lanzamientos del
Europeo sub-20 (67 m de media) y no con finalistas mundiales; en mujeres no hay datos intermedios: dilo si no es élite.
`revisar` = mirar ahí · `limite` = dentro del error de medida, no lo llames fallo · `estilo` = propio de su tipo, **no lo corrijas** · `dudoso` = falta confirmar un apoyo.

Confirma en la imagen cada `revisar` antes de darlo por error. Orden de importancia:
1. **Bloqueo**: pierna izquierda que llega estirada, cede poco y frena el cuerpo.
2. **Posición al bloquear**: tronco atrás, brazo atrás, base amplia, pie izquierdo que llega pronto.
3. **Orden**: cadera, hombro, codo, mano. El brazo, el último.
4. **Cruce y carrera**: sin perder velocidad ni saltar hacia arriba.
5. **Jabalina**: punta alineada con la trayectoria, ángulo de salida.

Cambia el foco según el nivel (`tipos_lanzador.md`, al final): a un principiante no le corrijas el ángulo de ataque si aún no bloquea.
Separación hombro-cadera, giro del pie derecho y caída lateral del tronco: a ojo, diciéndolo. No inventes errores.

**Salud**: si `Codo respecto al hombro en el tirón` sale en `revisar` y la imagen lo confirma, o ves un brazo muy lateral, ponlo el primero: carga la cara interna
del codo. Con un látigo, recuerda que llegar al bloqueo con el codo más doblado se asocia a más carga en el codo: es estilo, pero pide preparación física.
Si el lanzador cuenta dolor de codo, hombro o espalda, recomienda que lo vea un profesional antes de cambiar la técnica.

## 6. Metros que ganaría

`mejoras.json` (y el final de la salida del comando) da cada ajuste con su intervalo de metros, en qué se basa y su confianza. Al contarlo:
- Da siempre el **intervalo**, no un número suelto, y **no sumes los ajustes**: se solapan.
- Los porcentajes salen de lanzadores de élite y juniors internacionales: en otros niveles son orientativos. «Cada 1 m/s más» es una equivalencia, no un ajuste.
- Si un error no tiene metros, di que no hay datos para calcularlos. No te los inventes.
- Si cambias el diagnóstico tras mirar la imagen, quita el ajuste que no corresponda.

## 7. Imágenes

Copia `spec_base.json` a `spec.json`. En cada fase rellena `estado` (mejorar, bien, neutro), `haces`, `mejorar` o `bien` y `corto`; formato en la cabecera de
`scripts/anotar.py`. Pon los metros en la ficha del error que los tenga. Luego:

```bash
python scripts/anotar.py trabajo/j1/spec.json trabajo/j1/anotadas
```

Revisa el panel `00_resumen_4_fases.jpg` y entrega panel, fichas y `trayectoria.jpg` (si existe) en un solo envío.

## 8. Informe

1. **Resumen en una frase.**
2. **Tipo de lanzador**: en qué se nota, qué conservar y qué implica para entrenar.
3. **Los 2–3 errores principales**: segundo del vídeo, por qué importa, una idea para pensar al lanzar y 2–3 ejercicios.
4. **Metros que ganarías**: tabla con ajuste, ahora, objetivo, metros y confianza.
5. **Lo que está bien.**
6. **Datos** en tabla, frente a la referencia de su sexo y nivel.

## 9. Comparar lanzamientos

```bash
python scripts/comparar.py par trabajo/j1 trabajo/j2 trabajo/j1_j2 [--sinc inicio|apoyos|salida] [--lento 4]
python scripts/comparar.py historial trabajo
```

- `par` da `comparacion.mp4`, `momentos.jpg` y la tabla de diferencias. `apoyos` compara posiciones; `salida` deja cada uno a su velocidad, para el ritmo.
- Revisa antes los apoyos de ambos. Comenta solo lo que sale como diferencia clara. Entre tipos distintos, una diferencia puede ser estilo.
- `historial` reúne todo en `historial.csv`: con 3 o más lanzamientos del mismo tipo, deja de ser provisional.

## Grabar bien (dilo solo si el vídeo limita)

Lateral, a 12–15 m y a la altura de la cadera, 120–240 fps. En el plano, los últimos cinco pasos y 4–5 m de vuelo de la jabalina: si sale enseguida no hay
ángulos. Mejor cámara fija; si sigue al lanzador, despacio y en horizontal. Para la alineación, otro vídeo desde atrás.

## Límites

**Probada solo con simulaciones**, no con lanzamientos reales: revisa siempre las dos hojas. En ellas, también con gente detrás, pulso
tembloroso, cámara inclinada, imagen movida o poco contraste, los ángulos de la jabalina salieron a ±2°, los apoyos a ±0,03 s (la entrada al impulso, hasta 0,07 s
pronto) y la velocidad de salida entre un 0 y un 5 % baja. En un vídeo real será peor. Cuerpo en 2D: el codo y las rodillas pueden fallar ±10° y más si el cuerpo está girado. A 30 fps, el ritmo no distingue bien
entre corto y largo. Esto no sustituye a un entrenador.
