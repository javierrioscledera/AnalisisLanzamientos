# Análisis de lanzamiento de peso, disco y jabalina por vídeo

[![Pruebas](https://github.com/javierrioscledera/AnalisisLanzamientos/actions/workflows/ci.yml/badge.svg)](https://github.com/javierrioscledera/AnalisisLanzamientos/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/Python-3.13-blue)
[![Licencia AGPL-3.0](https://img.shields.io/badge/licencia-AGPL--3.0-green)](LICENSE)

Aplicación de escritorio que convierte un vídeo lateral de un lanzamiento de peso, disco o jabalina en medidas
biomecánicas, un informe de entrenador y un seguimiento entre entrenamientos. Todo se calcula en el propio PC, sin GPU
y sin subir el vídeo a ningún sitio.

**Autor:** Javier Ríos Cledera ([@javierrioscledera](https://github.com/javierrioscledera))

> **In short:** a local desktop app that turns a side-view shot put, discus or javelin video into biomechanical measurements (release
> speed, angle, height, foot-contact timing), coaching feedback and progress tracking. It combines YOLO and RTMPose
> pose estimation, optical-flow camera stabilisation and projectile physics, and is tested end to end against a synthetic
> thrower with known ground truth.

![Evolución entre entrenamientos](docs/img/evolucion.png)

| Informe de un lanzamiento | Comparar dos lanzamientos |
|---|---|
| ![Informe](docs/img/informe.png) | ![Comparar](docs/img/comparar.png) |

*Las imágenes y los datos de este repositorio son sintéticos: no aparece ninguna persona real.*

## Qué hace

- **Mide la salida**: velocidad, ángulo y altura. En peso estima además la caída con un intervalo del 90 % (Monte Carlo).
- **Detecta los apoyos**: cuándo despega y pisa cada pie, y cuánto tarda el izquierdo en llegar tras el derecho.
- **Explica qué corregir**: errores ordenados por importancia, con causa probable, corrección y ejercicios.
- **Sigue la evolución**: compara el mejor lanzamiento de cada día y solo llama mejora a lo que supera el error de medida.
- **Avisa cuando no se puede fiar**: toma en diagonal, piernas confundidas, pocos puntos del peso o fps incorrectos.
- **Compara dos lanzamientos** lado a lado, sincronizados por el inicio, los apoyos o la salida.
- **Disco y jabalina**: diestros y zurdos, con el tipo de lanzador y la comparación con su nivel.
- **Reparte los vídeos solo**: reconoce la especialidad por cómo se mueve el lanzador y, si no está claro, pregunta. Puede leer una carpeta de Google Drive.
- **Separa por personas**: con tres vídeos confirmados empieza a reconocer a cada una por ropa, silueta y proporciones, sin usar la cara.
- **Sabe cuándo ha fallado**: si los apoyos son dudosos o los tiempos imposibles, puede recurrir a Claude; si tampoco lo ve, dice por qué y deja marcarlo a mano.
- **Aprende de las correcciones**: ajusta distancias, apoyos y reparto, y solo aplica una corrección si mejora al probarla con los demás vídeos. Los modelos no se reentrenan.

## Probarlo sin vídeos

La demo genera un lanzador sintético, así que no hace falta grabar nada ni descargar modelos. Tarda unos minutos:

```bash
git clone https://github.com/javierrioscledera/AnalisisLanzamientos.git
cd AnalisisLanzamientos
pip install -r requirements-dev.txt
python demo/generar.py --abrir      # y abre http://127.0.0.1:8765
```

Con vídeos propios, en Windows 10/11 con Python 3.13:

```powershell
powershell -ExecutionPolicy Bypass -File instalar.ps1
```

Crea un entorno con PyTorch para CPU y un acceso directo en el escritorio. La primera vez se descargan los modelos YOLO y RTMPose.
Un vídeo de 30 fps tarda unos tres minutos.

## Cómo funciona

```mermaid
flowchart LR
    V[Vídeo] --> A[Pasada rápida<br>localiza el lanzamiento]
    A --> B[Pasada fina<br>RTMPose con puntos del pie]
    B --> C[Estabilización<br>flujo óptico + RANSAC]
    C --> D[Apoyos<br>altura y velocidad del pie]
    C --> E[Peso en vuelo<br>YOLO o movimiento + parábola]
    D --> F[Medidas]
    E --> F
    F --> G[Informe por reglas]
    G --> H[App: informe, días y evolución]
```

| Problema | Solución |
|---|---|
| Pasar de píxeles a metros sin calibrar la cámara | La estatura da la escala (de pie, pierna estirada y segmentos) y la gravedad del peso en vuelo la afina. Si las fuentes no coinciden, avisa |
| Hay más gente en el plano | El lanzador se elige por su movimiento, no por su tamaño, y se sigue por continuidad |
| La cámara se mueve | Flujo óptico del fondo con el atleta enmascarado; todo se pasa a las coordenadas del fotograma de salida |
| El peso es pequeño y sale de plano en 3–5 fotogramas | Solo se aceptan detecciones que sigan una parábola con *g* real y que nazca en la mano |
| El modelo confunde la pierna izquierda y la derecha | Se corrige por continuidad entre fotogramas y se cuentan los cambios como señal de fiabilidad |
| Cámara lenta con fps mal etiquetados | La gravedad estimada en la trayectoria delata un tiempo mal escalado |
| La estimación tiene un sesgo propio de cada lanzador y cámara | Con dos o más marcas reales se corrige con la mediana de real/estimada |

| Apoyos detectados | Trayectoria ajustada |
|---|---|
| ![Hoja de apoyos](docs/img/apoyos.jpg) | ![Trayectoria](docs/img/trayectoria.jpg) |

### Estructura

```
app/
  ejecutar_peso.py     lanza el motor de peso y muestra su progreso
  entrenador*.py       reglas que convierten las medidas en un informe (peso, disco y jabalina)
  especialidad.py      reconoce si el vídeo es de peso, disco o jabalina
  personas.py          fichas y reconocimiento de cada lanzador
  fallos.py            señales de que algo se ha detectado mal
  aprendizaje.py       lo que se aprende de marcas y correcciones
  comparador.py        imágenes y sincronización para comparar dos lanzamientos
  servidor.py          API local (Flask + Waitress) y cola de trabajo
  web/                 interfaz en HTML, CSS y JavaScript sin dependencias
  ventana.pyw          ventana de escritorio (pywebview)
skill/
  analisis-tecnica-peso/   motor de peso; también es una skill de Claude
  analisis-tecnica-disco/  motor de disco; también es una skill de Claude
  analisis-tecnica-jabalina/  motor de jabalina; también es una skill de Claude
demo/                  lanzador sintético y datos de demostración
herramientas/          empaquetado de las skills
tests/                 pruebas del motor, las reglas y la API
```

La app ejecuta los motores directamente desde `skill/`, sin copias: la app y las skills dan siempre lo mismo.

## Validación

El lanzador sintético tiene velocidad, ángulo y apoyos conocidos. Se sustituyen solo los detectores (con ruido
añadido); la estabilización, los apoyos, la trayectoria y las medidas son las del motor real.

| Lanzamiento | Velocidad (real → medida) | Ángulo (real → medido) | Caída (real → estimada) |
|---|---|---|---|
| Demo 1 | 9,2 → 9,2 m/s | 31 → 30° | 10,1 → 10,1 m |
| Demo 4 | 9,8 → 9,8 m/s | 35 → 34° | 11,4 → 11,4 m |
| Demo 6 | 10,5 → 10,4 m/s | 36 → 35° | 12,9 → 12,7 m |

Esto valida la geometría y la física, no la precisión de los detectores. Con vídeo real la evidencia es todavía pequeña: en cuatro
lanzamientos de peso laterales con marca medida, la caída sin ajustar se sobrestimó entre un 1 y un 13 %. Los motores de disco y
jabalina solo se han probado con unos pocos lanzamientos reales sin marca medida, y las pruebas automáticas no los cubren. El reparto por
especialidad acertó en 17 de 23 vídeos y preguntó en los otros 6, pero se ajustó con esos mismos vídeos.

```bash
ruff check .
pytest
```

## Límites

- Peso: solo lanzadores diestros. Siempre en toma lateral: en diagonal no da velocidad, ángulo ni caída.
- Es una medida 2D: los ángulos articulares son aproximados y el giro del pie derecho es una estimación.
- A 30 fps cada tiempo tiene un margen de ±0,033 s; a 120–240 fps mejora mucho.
- El instalador y la ventana de escritorio son para Windows. El motor, la demo y las pruebas también funcionan en Linux.
- Es una ayuda para entrenar, no sustituye a un entrenador.

## Privacidad y seguridad

- Los vídeos y resultados se guardan solo en el PC, fuera del repositorio, y `.gitignore` los excluye.
- El servidor escucha en `127.0.0.1`. Nadie más en la red puede abrirla.
- Claude es opcional y va mediante Claude Code: recibe imágenes y medidas, no el vídeo. Se usa al pulsar «Revisar con Claude» y, si está marcada la
  casilla «Si la app no lo detecta bien, que lo intente Claude» (viene marcada), en los vídeos que salen mal. Sin ellas no sale nada del PC.
- El aspecto de cada persona y las fichas se guardan solo en el PC y se pueden borrar.

## Autor y licencia

© 2026 Javier Ríos Cledera.

Publicado con licencia [AGPL-3.0](LICENSE), la misma que [Ultralytics YOLO](https://github.com/ultralytics/ultralytics), del que depende el
proyecto. Las fuentes DejaVu tienen [su propia licencia](skill/analisis-tecnica-peso/scripts/fuentes/LICENSE_DEJAVU.txt). Las referencias
biomecánicas están citadas en el `modelo_ideal.md` de [peso](skill/analisis-tecnica-peso/references/modelo_ideal.md) y de [disco](skill/analisis-tecnica-disco/references/modelo_ideal.md).
