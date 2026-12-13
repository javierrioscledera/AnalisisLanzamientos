# Fotogramas y parámetros clave

Compara estos 5 instantes con `posiciones`, `fases` y `recorrido` de `medidas.json`. Mira solo lo que toca en cada uno.

| Instante | Qué se ve bien hecho | Parámetro clave | Referencia |
|---|---|---|---|
| **R-off** (despega el derecho) | Peso ya sobre la izquierda flexionada, disco atrás a la altura del hombro, tronco girado | rodilla izq. | ~120–125° (Alekna) |
| **L-off** (despega el izquierdo) | Izquierda empuja hasta casi estirarse, derecha ya va hacia el centro, disco detrás | rodilla izq.; vuelo después | ~175° (Alekna); vuelo 0,06–0,10 s |
| **R-on** (derecho en el centro) | Apoya de punta, disco aún detrás y subiendo, izquierda recogida | tronco; transición después | tronco ~19° adelante (nacionales); 0,17–0,22 s hasta L-on |
| **L-on** (posición de fuerza) | Derecha muy flexionada y girando, hombros detrás de la cadera, disco atrás | rodilla der.; tronco | ~120–130° (Alekna); tronco ~4° (casi vertical) |
| **Salida** | Izquierda estirada, brazo a la altura del hombro, pecho al frente | rodilla izq.; altura de la mano; tronco | ~170–175° (Alekna); ~0,8–1,0 de la estatura; ~23° hacia atrás |

Entre instantes:
- **Disco** (`recorrido`): máximo en la transición ~0,80 de la estatura y mínimo en el final ~0,42 (júnior 0,76 y 0,48).
- **Rodilla izquierda de L-on a la salida**: no debe bajar; bajar > 10° es que el bloqueo cede.
- **Cadera antes de L-on** (`subida_cadera_antes_de_Lon_rel`): > 0,03 es levantarse antes de tiempo.

## Cómo leerlo

- Los ángulos de Alekna (67,63 m) se midieron con el motor de esta skill sobre la secuencia publicada en Panoutsakopoulos y
  Kollias (2012): **un solo lanzador, vista trasera derecha y en 2D**. Margen de unos ±15°; valen para ver si algo está lejos, no para afinar.
- Los de tronco son la media de 8 lanzadores nacionales en 3D (Chen et al., 2021), todos con salto.
- El signo de `tronco_incl` es + hacia la zona de lanzamiento.
- **No midas la separación hombro-cadera en 2D**: valórala a ojo. Referencia 3D: 68° en el balanceo, 22° en R-on, 44° en L-on.
