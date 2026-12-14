---
name: "analisis-tecnica-disco"
description: Analiza un vídeo lateral de lanzamiento de disco y asigna a cada lanzador su tipo (pies fijos o con salto, ritmo de velocidad o de fuerza, salida horizontal o vertical). Mide fases, apoyos, ángulos, órbita del disco, velocidad y ángulo de salida, y genera imágenes anotadas con qué hace y qué mejorar. Úsala siempre que el usuario mande un vídeo de disco o pregunte por su técnica, sus errores, qué tipo de lanzador es o cómo compararse con otro lanzador de disco, aunque no pida "análisis". Para peso usa analisis-tecnica-peso.
---

# Análisis de técnica de lanzamiento de disco (vista lateral)

Analiza como un entrenador: **qué tipo de lanzador es**, qué está mal *para ese tipo*, por qué y cómo corregirlo. Responde en español.
Sirve para cualquier lanzador, diestro o zurdo. Pide la estatura si no la dan.

La primera vez en la conversación lee `references/tipos_lanzador.md`, `references/fotogramas_clave.md` y `references/modelo_ideal.md`.
Trabaja en una carpeta propia (p. ej. `trabajo/d1`), nunca dentro de la skill.

## 1. Un comando

```bash
pip install ultralytics onnxruntime pandas     # solo si faltan
python scripts/analizar.py VIDEO trabajo/d1 --altura 1.80 [--fps-real 240] [--marca M] [--centro F]
```


Motor: YOLO26s localiza al lanzador (quien más rápido mueve el brazo, no la persona más grande), **RTMPose-x Halpe26** da el cuerpo
con talón y punta del pie, y YOLO26m busca el disco. Tarda 2–3 min en CPU (cada fotograma se decodifica una sola vez; con poca o mucha luz corrige brillo y contraste, decidido una vez por vídeo); si el vídeo es largo, acota con `--desde F --hasta F`.
Los modelos se bajan la primera vez a `~/.cache/peso_modelos`. Si RTMPose no se puede descargar, usa `--motor yolo`: entonces los apoyos
salen del tobillo y el tipo de final hay que verlo a ojo.

- **Varios lanzamientos o lanzadores**: el comando lista los candidatos. Analiza cada uno con `--centro F` en carpeta nueva.
- **Cámara lenta**: da siempre `--fps-real`. Si no lo sabes, pregunta; de R-off a la salida deberían pasar 0,8–1,0 s.
- **Zurdos**: se detectan por el giro y el brazo, y se analizan en espejo. Mira `eventos.lado_confianza`: con `media` o `baja` confírmalo en la
  hoja (`lado_motivo` dice qué ha visto cada pista); si falla, `--zurdo` o `--diestro`.

## 2. Revisar antes de sacar conclusiones

Los apoyos automáticos fallan a veces, y de ellos dependen los tiempos y el tipo. Por eso:

1. Lee `hoja_eventos.jpg`: R-off y L-off (último contacto), R-on y L-on (primer contacto), Salida (el disco acaba de dejar la mano).
   Corrige con `--roff --loff --ron --lon --suelta F` (reutiliza la caché); al fijar uno se recolocan los demás.
   Empieza por los de `eventos.dudosos` (confianza < 0,5). Con `eventos.dudoso: true`, corrígelos siempre. Una confianza alta no es garantía:
   mide lo claro que lo ve el programa, no si acierta. `suelta` es dudosa cuando no se vio el disco en vuelo (sale de la mano).
2. **En la fila Salida decide el final**: ¿tocan el suelo dos pies, uno o ninguno? Repite con `--apoyo-salida dos|uno|ninguno`.
   No lo confundas con el cambio de pies posterior.
3. Lee `medidas.json`. Si `eventos.lateral` es falso o `salida` es nula o tiene `avisos`, **no des velocidad, ángulo ni distancia**.
   Los tiempos siguen valiendo; los ángulos articulares son aproximados.
4. Si el disco se ve pero no se detectó: `python scripts/rejilla.py zoom trabajo/d1 zoom.jpg F1 F2 ... --x0 X --y0 Y`, guarda
   `[[fotograma, x, y], ...]` y repite con `--disco-manual pts.json`.

## 3. Tipo de lanzador

`tipo.json` da los tres ejes con su confianza. Usa `tipos_lanzador.md` para explicarlo y para saber qué es estilo y qué es error.
- Confianza baja, nula o `indeterminado`: dilo, no lo rellenes.
- Con un solo lanzamiento, el tipo es provisional.

## 4. Diagnóstico

**`comparativa.json`** (de la skill de jabalina) compara cada medida con su referencia según el **nivel** (sale de la marca
real: iniciación < 35 m, desarrollo < 50, nacional < 60, élite; mujeres 30/45/55; o `--nivel`, `--sexo M`) y el **tipo**:
`revisar` = mirar ahí · `limite` = dentro del error de medida (no es fallo) · `estilo` = propio de su tipo (p. ej. final
largo en un lanzador de fuerza, o sin apoyo al soltar en uno con salto): **no lo corrijas** · `dudoso` = falta confirmar un apoyo.
Confirma en la imagen cada `revisar`.

Compara los cinco instantes con `fotogramas_clave.md`. Orden de importancia:
1. Transición R-on → L-on y pie derecho que sigue girando.
2. Bloqueo izquierdo de L-on a la salida.
3. Posición de fuerza: derecha flexionada, hombros y disco detrás, sin levantarse antes.
4. Entrada: peso a la izquierda, barrido amplio, vuelo bajo.
5. Órbita del disco (alto-bajo-alto) y altura de salida.

Separación hombro-cadera y giro del pie: a ojo, diciendo que es estimación. No inventes errores.

## 5. Imágenes

Copia `spec_base.json` a `spec.json`. En cada fase rellena `estado` (mejorar, bien, neutro), `haces`, `mejorar` o `bien` y `corto`; formato en la
cabecera de `scripts/anotar.py`. Luego:

```bash
python scripts/anotar.py trabajo/d1/spec.json trabajo/d1/anotadas
```

Revisa el panel `00_resumen_4_fases.jpg` y entrega panel, fichas y `trayectoria.jpg` (si existe) en un solo envío.

## 6. Informe

1. **Resumen en una frase.**
2. **Tipo de lanzador**: los tres ejes, en qué se nota y qué implica para entrenar.
3. **Los 2–3 errores principales**: segundo del vídeo, por qué importa, una idea para pensar al lanzar y 2–3 ejercicios.
4. **Lo que está bien.**
5. **Datos** en tabla: fases, rodillas, tronco, órbita, frente a la referencia.
6. **Metros que ganarías** (`mejoras.json`), partiendo de la marca real: +1 m/s de salida y ángulo óptimo, por física sin
   aire (orientativo: el aire cambia varios metros). Los fallos técnicos no tienen metros propios: su efecto es la velocidad. No los sumes.
7. **Salida**, solo si es fiable. La distancia es sin aire y el viento la cambia varios metros: pide la marca real.
   Controles (de la skill de peso): con `eventos.lateral` falso, `salida.valida = false` y no se da distancia; con el lanzador
   pequeño en la imagen, `salida.orientativa`. Con 2 o más pares `alcance_sin_aire:marca` en `references/casos_prueba.json`
   sale `salida.calibrada`: añade un par cada vez que el usuario dé la marca de una toma lateral válida.

## 7. Comparar lanzamientos

Con dos análisis hechos (el mismo lanzador en dos días, o dos lanzadores):

```bash
python scripts/comparar.py par trabajo/d1 trabajo/d2 trabajo/d1_d2 [--sinc inicio|apoyos|salida] [--lento 4]
python scripts/comparar.py historial trabajo
```

- `par` da `comparacion.mp4` (uno al lado del otro y al mismo tamaño), `momentos.jpg` con los cinco instantes y la tabla de diferencias.
  `inicio` hace coincidir el R-off y la salida; `apoyos`, también cada apoyo (para comparar posiciones); `salida` deja los dos a su
  velocidad real (para comparar ritmo).
- Revisa antes los apoyos de ambos: si están mal, la sincronización también. Comenta solo lo que sale como diferencia clara.
- Entre tipos distintos, una diferencia puede ser estilo: míralo en `tipos_lanzador.md`.
- `historial` reúne todo en `historial.csv`. Sirve para ver la evolución y si el tipo se repite: con 3 o más lanzamientos iguales deja de ser provisional.

## Grabar bien (dilo solo si el vídeo limita)

Lateral, trípode a 10–12 m y altura de cadera, círculo completo y 3–4 m de vuelo en el plano, 120–240 fps. Con red delante, la
cámara pegada a ella. A 30 fps no se distingue bien el final con salto del de pies fijos.

## Límites

Apoyos, lados y diestro/zurdo: comprobados con un solo lanzamiento real (y su copia en espejo) y con simulaciones. Cuerpo en 2D y tiempos con ±1 fotograma. La velocidad de salida **no se ha contrastado aún con lanzamientos reales medidos**: trátala
como orientativa hasta comparar con marcas. Esto no sustituye a un entrenador.
