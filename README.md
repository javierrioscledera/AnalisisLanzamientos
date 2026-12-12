# Análisis de lanzamiento de peso por vídeo

[![Pruebas](https://github.com/javierrioscledera/analisis-lanzamiento-peso/actions/workflows/ci.yml/badge.svg)](https://github.com/javierrioscledera/analisis-lanzamiento-peso/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/Python-3.13-blue)
[![Licencia AGPL-3.0](https://img.shields.io/badge/licencia-AGPL--3.0-green)](LICENSE)

Aplicación de escritorio que convierte un vídeo lateral de un lanzamiento de peso (técnica rotatoria) en medidas
biomecánicas, un informe de entrenador y un seguimiento entre entrenamientos. Todo se calcula en el propio PC, sin GPU
y sin subir el vídeo a ningún sitio.

**Autor:** Javier Ríos Cledera ([@javierrioscledera](https://github.com/javierrioscledera))

> **In short:** a local desktop app that turns a side-view shot put video into biomechanical measurements (release
> speed, angle, height, foot-contact timing), coaching feedback and progress tracking. It combines YOLO pose
> estimation, optical-flow camera stabilisation and projectile physics, and is tested end to end against a synthetic
> thrower with known ground truth.

![Evolución entre entrenamientos](docs/img/evolucion.png)

| Informe de un lanzamiento | Desde el móvil |
|---|---|
| ![Informe](docs/img/informe.png) | <img src="docs/img/movil.png" alt="Informe en el móvil" width="230"> |

*Las imágenes y los datos de este repositorio son sintéticos: no aparece ninguna persona real.*

## Qué hace

- **Mide la salida**: velocidad, ángulo y altura, y estima la caída con un intervalo del 90 % (Monte Carlo).
- **Detecta los apoyos**: cuándo despega y pisa cada pie, y cuánto tarda el izquierdo en llegar tras el derecho.
- **Explica qué corregir**: errores ordenados por importancia, con causa probable, corrección y ejercicios.
- **Sigue la evolución**: compara el mejor lanzamiento de cada día y solo llama mejora a lo que supera el error de medida.
- **Avisa cuando no se puede fiar**: toma en diagonal, piernas confundidas, pocos puntos del peso o fps incorrectos.
- **Funciona desde el móvil** en la misma wifi, con un código QR.

## Probarlo sin vídeos

La demo genera un lanzador sintético, así que no hace falta grabar nada ni descargar modelos. Tarda unos minutos:

```bash
git clone https://github.com/javierrioscledera/analisis-lanzamiento-peso.git
cd analisis-lanzamiento-peso
pip install -r requirements-dev.txt
python demo/generar.py --abrir      # y abre http://127.0.0.1:8765
```

Con vídeos propios, en Windows 10/11 con Python 3.13:

```powershell
powershell -ExecutionPolicy Bypass -File instalar.ps1
```

Crea un entorno con PyTorch para CPU y un acceso directo en el escritorio. La primera vez se descargan los modelos YOLO.
Un vídeo de 30 fps tarda entre uno y dos minutos.

## Cómo funciona

```mermaid
flowchart LR
    V[Vídeo] --> A[Pasada rápida<br>localiza el lanzamiento]
    A --> B[Pasada fina<br>YOLO26-pose sobre recorte]
    B --> C[Estabilización<br>flujo óptico + RANSAC]
    C --> D[Apoyos<br>altura y velocidad del tobillo]
    C --> E[Peso en vuelo<br>YOLO o movimiento + parábola]
    D --> F[Medidas]
    E --> F
    F --> G[Informe por reglas]
    G --> H[App: informe, días y evolución]
```

| Problema | Solución |
|---|---|
| Pasar de píxeles a metros sin calibrar la cámara | La estatura da la escala por dos vías (longitud de segmentos y postura de pie). Si no coinciden, avisa |
| La cámara se mueve | Flujo óptico del fondo con el atleta enmascarado; todo se pasa a las coordenadas del fotograma de salida |
| El peso es pequeño y sale de plano en 3–5 fotogramas | Solo se aceptan detecciones que sigan una parábola con *g* real y que nazca en la mano |
| YOLO confunde la pierna izquierda y la derecha | Se corrige por continuidad entre fotogramas y se cuentan los cambios como señal de fiabilidad |
| Cámara lenta con fps mal etiquetados | La gravedad estimada en la trayectoria delata un tiempo mal escalado |
| Un solo vídeo con marca real no basta para calibrar | Factor de ajuste personal con encogimiento hacia 1, que pesa más cuantas más marcas hay |

| Apoyos detectados | Trayectoria ajustada |
|---|---|
| ![Hoja de apoyos](docs/img/apoyos.jpg) | ![Trayectoria](docs/img/trayectoria.jpg) |

### Estructura

```
app/
  motor/         análisis de vídeo: pose, cámara, apoyos, trayectoria, medidas e imágenes anotadas
  entrenador.py  reglas que convierten las medidas en un informe
  servidor.py    API local (Flask + Waitress), cola de trabajo y acceso desde el móvil
  web/           interfaz en HTML, CSS y JavaScript sin dependencias
  ventana.pyw    ventana de escritorio (pywebview)
demo/            lanzador sintético y datos de demostración
skill/           el mismo motor, empaquetable como skill de Claude
tests/           pruebas del motor, las reglas y la API
```

## Validación

El lanzador sintético tiene velocidad, ángulo y apoyos conocidos. Se sustituyen solo los detectores YOLO (con ruido
añadido); la estabilización, los apoyos, la trayectoria y las medidas son las del motor real.

| Lanzamiento | Velocidad (real → medida) | Ángulo (real → medido) | Caída (real → estimada) |
|---|---|---|---|
| Demo 1 | 9,2 → 9,1 m/s | 31 → 30° | 10,1 → 9,9 m |
| Demo 4 | 9,8 → 9,7 m/s | 35 → 34° | 11,4 → 11,2 m |
| Demo 6 | 10,5 → 10,4 m/s | 36 → 35° | 12,9 → 12,7 m |

Esto valida la geometría y la física, no la precisión de YOLO. Con vídeo real la evidencia es todavía pequeña:
en cinco lanzamientos a 30 fps los apoyos quedaron a ±1 fotograma de lo que se ve en la imagen, y en los dos que
tenían marca real medida la caída se sobrestimó entre un 3 y un 10 %.

```bash
ruff check .
pytest
```

## Límites

- Solo lanzadores diestros con técnica rotatoria, grabados en lateral. En diagonal no da velocidad, ángulo ni caída.
- Es una medida 2D: los ángulos articulares son aproximados y el giro del pie derecho no se mide.
- A 30 fps cada tiempo tiene un margen de ±0,033 s; a 120–240 fps mejora mucho.
- El instalador y la ventana de escritorio son para Windows. El motor, la demo y las pruebas también funcionan en Linux.
- Es una ayuda para entrenar, no sustituye a un entrenador.

## Privacidad y seguridad

- Los vídeos y resultados se guardan solo en el PC, fuera del repositorio, y `.gitignore` los excluye.
- El servidor escucha en `127.0.0.1`. El acceso desde el móvil hay que activarlo y exige una clave aleatoria.
- «Revisar con Claude» es opcional: al pulsarlo, las imágenes y medidas de ese lanzamiento se envían a Claude mediante
  Claude Code. Sin pulsarlo no sale nada del PC.

## Autor y licencia

© 2026 Javier Ríos Cledera.

Publicado con licencia [AGPL-3.0](LICENSE), la misma que [Ultralytics YOLO](https://github.com/ultralytics/ultralytics), del que depende el
proyecto. Las fuentes DejaVu tienen [su propia licencia](app/motor/fuentes/LICENSE_DEJAVU.txt). Las referencias
biomecánicas están citadas en [`modelo_ideal.md`](app/motor/modelo_ideal.md).
