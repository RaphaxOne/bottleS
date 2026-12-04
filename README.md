# BottleS — Bottle Cap Inspection System

Sistema de inspección de tapas mediante visión artificial y control automático de una banda transportadora.

*Computer vision and automatic conveyor control for bottle cap inspection.*

**Idioma / Language:** [Español](#español) · [English](#english)

![BottleS - System demonstration](BottleS_demo_GitHub.gif)

---

## Español

### Descripción

**BottleS** es un prototipo de inspección automatizada de botellas PET que combina detección de objetos con YOLO, procesamiento de imágenes con OpenCV, control PID de posición y comunicación Bluetooth Low Energy (BLE) con una ESP32-S3.

El sistema localiza la tapa o el cuello de una botella, aproxima la botella a una posición de inspección y detiene la banda para evaluar el estado de la tapa. Según la clasificación obtenida, la botella continúa su recorrido o se desvía mediante un servomotor MG995.

El punto de entrada principal es **`bottleS.py`**. Esta versión emplea un único modelo personalizado de detección de tapas. `bottleS_v2.py` es una variante experimental que añade un segundo detector para localizar la botella completa y optimizar su posicionamiento.

### Características

- Selección manual de la región de interés (ROI) y aprendizaje del fondo vacío.
- Control PID visual con PWM ajustable y sentido de desplazamiento configurable en la imagen.
- Muestreo de tres segundos por defecto y conservación de la detección de mayor confianza durante la inspección; tolerancia a pérdidas temporales de detección.
- Panel gráfico Full HD con imagen de cámara, estado de inspección, confianza, contadores y registro de eventos.
- Control de aceptación y rechazo mediante BLE, con retardo de activación y permanencia del servo configurables.
- Modo de simulación sin ESP32 (`--dry-run`) y herramientas de diagnóstico.

### Clases del modelo

El archivo `best.pt` contiene un modelo de detección personalizado basado en YOLO11n con tres clases:

| ID | Clase | Condición | Acción |
|---:|---|---|---|
| 0 | `good_cap` | Tapa correctamente colocada | Aceptar |
| 1 | `loose_cap` | Tapa floja o mal posicionada | Rechazar |
| 2 | `no_cap` | Botella sin tapa | Rechazar |

El fondo no es una cuarta clase: las imágenes negativas del entrenamiento deben carecer de anotaciones de objetos. La ausencia de detección no equivale por sí sola a `no_cap`.

### Estructura del repositorio

```text
BottleS/
├── bottleS.py
├── bottleS_v2.py
├── best.pt
├── enlace_ble.py
├── actualizar_firmware.py
├── calibrar_servo.py
├── diagnostico_ble.py
├── entrenar_yolo11s.py
├── modelo.py
├── prueba_pwm.py
└── README.md
```

| Archivo | Función |
|---|---|
| `bottleS.py` | Programa principal: inspección de tapas, PID, panel Full HD y comunicación BLE. |
| `bottleS_v2.py` | Variante de dos detectores, con captura de cuadros recientes, compensación de latencia y renderizado independiente. |
| `best.pt` | Pesos entrenados del modelo de tapas de tres clases. |
| `enlace_ble.py` | Transporte BLE, notificaciones, confirmaciones y latido PING/PONG. |
| `actualizar_firmware.py` | Añade el comando HOLD a un firmware MG995 compatible sin alterar sus ángulos calibrados. |
| `calibrar_servo.py` | Versión alternativa de inspección con PID y prueba del servo mediante T. En su estado actual no es un calibrador de ángulos manual. |
| `diagnostico_ble.py` | Escaneo de dispositivos y prueba opcional de conexión, STOP y PING/PONG. |
| `entrenar_yolo11s.py` | Entrenamiento personalizado; aunque su nombre indica YOLO11s, actualmente configura `yolo11n.pt`. |
| `modelo.py` | Prueba del modelo en tiempo real con cámara, selección ROI y ajuste de confianza. |
| `prueba_pwm.py` | Prueba manual de velocidad PWM del motor en Windows. |

### Requisitos

**Hardware:** computadora con cámara y Bluetooth LE; ESP32-S3 con firmware compatible; motor DC y controlador L293D; servomotor MG995 con alimentación regulada según sus especificaciones. Usar tierra común y no alimentar el servo directamente con los 12 V del motor.

**Software:** Python en Windows (el proyecto incluye herramientas específicas de Windows), Ultralytics, OpenCV, NumPy, Bleak, PyTorch y PyYAML. Una GPU NVIDIA con CUDA es opcional; se puede usar CPU.

Instalar las dependencias desde la carpeta del repositorio:

```powershell
python -m pip install ultralytics opencv-python numpy bleak torch pyyaml
```

Para aceleración por GPU, instalar una versión de PyTorch compatible con la GPU, los controladores y la versión de Python. Verificar CUDA:

```powershell
python -c "import torch; print(torch.cuda.is_available())"
```

### Ejecución

Colocar `best.pt` y `enlace_ble.py` junto a `bottleS.py`. Los comandos siguientes especifican el nombre real del modelo porque el valor predeterminado del programa es `best_tapas_3_clases.pt`.

**Prueba sin ESP32:**

```powershell
python bottleS.py --model best.pt --camera 0 --device cpu --dry-run
```

**Inspección con la banda y GPU NVIDIA:**

```powershell
python bottleS.py --model best.pt --camera 0 --device 0 --direction left --delay-ms 1000 --servo-hold-ms 2000 --pwm-min 130 --pwm-max 140 --sample-ms 3000 --fullscreen
```

Estos valores son un ejemplo de configuración para el prototipo; deben ajustarse al montaje físico. Si la botella avanza de izquierda a derecha en la cámara, utilizar `--direction right`. Este parámetro no invierte físicamente el motor. Cambiar `--camera` si se utiliza otro dispositivo y `--device cpu` si CUDA no está disponible.

#### Secuencia de operación

1. Encender la ESP32 y ejecutar el programa. En modo real, el sistema conecta por BLE con `Inspector-Botellas` y confirma la parada antes de iniciar.
2. Seleccionar con el ratón un ROI que incluya la tapa y el cuello de la botella en el área de inspección. Confirmar con Enter o Espacio.
3. Retirar las botellas y presionar B para aprender el fondo. Esperar a que termine la captura de referencia.
4. Presionar S para habilitar el motor. El PID aproxima la detección hacia el centro del ROI y el sistema realiza la inspección en reposo.
5. La decisión se basa en la mayor confianza válida de la ventana de muestreo. Si no hay evidencia suficiente, se reintenta la inspección.
6. La banda reanuda su recorrido; una botella rechazada activa el servo después del retardo configurado. X detiene el sistema y Q lo cierra.

#### Controles

| Tecla | Acción |
|---|---|
| R | Seleccionar nuevamente el ROI. |
| B | Aprender el fondo vacío. |
| S | Arrancar; en reintento permite recuperar la inspección según el estado. |
| X | Detener la banda. |
| T | Probar el rechazo mediante el servo con la banda parada. |
| M | Alternar la visualización de la máscara del fondo. |
| F | Alternar pantalla completa. |
| 1 / 2 / 3 | Indicar clase esperada para la prueba: `good_cap` / `loose_cap` / `no_cap`. |
| 0 | Limpiar la clase esperada. |
| Q / Esc | Salir. |

#### Parámetros principales

| Argumento | Valor predeterminado | Descripción |
|---|---:|---|
| `--camera` | 1 | Índice de cámara. |
| `--device` | 0 | Dispositivo de inferencia; `cpu` o GPU. |
| `--imgsz` | 640 | Resolución de inferencia. |
| `--width` / `--height` | 1280 / 720 | Resolución solicitada a la cámara. |
| `--panel-width` | 1920 | Ancho nativo del panel 16:9. |
| `--direction` | right | Sentido de avance en la imagen. |
| `--pwm-min` / `--pwm-max` | 65 / 100 | Límites de PWM durante el movimiento. |
| `--kp` / `--ki` / `--kd` | 1.5 / 0.08 / 0.35 | Ganancias del PID. |
| `--sample-ms` | 3000 | Ventana de muestreo y tolerancia de pérdida. |
| `--conf` | 0.55 | Confianza mínima para clasificar. |
| `--detect-conf` | 0.45 | Confianza mínima para localizar. |
| `--delay-ms` | 1000 | Retardo antes de activar el rechazo. |
| `--servo-hold-ms` | 1500 | Duración en posición de rechazo; requiere HOLD. |
| `--settle-ms` | 450 | Tiempo de asentamiento antes de inspeccionar. |

Consultar todas las opciones con `python bottleS.py --help`.

### Firmware y herramientas auxiliares

El repositorio contiene la herramienta de actualización, **no el firmware Arduino original**. Para operación física se requiere una ESP32 programada con el firmware BLE del proyecto, incluyendo el comando `HOLD` y sus confirmaciones. Si ya dispone de dicho firmware, no es necesario actualizarlo.

Si se cuenta con el firmware MG995 anterior compatible, ejecutar:

```powershell
python actualizar_firmware.py "C:\ruta\ESP32_Banda\ESP32_Banda.ino"
```

El script conserva el archivo original y genera un sketch en una carpeta independiente `ESP32_Banda_HOLD`. Abrir ese sketch en Arduino IDE y cargarlo en la ESP32. No colocar dos sketches completos `.ino` en la misma carpeta. El script no genera un firmware desde cero y rechaza entradas incompatibles.

**Diagnóstico BLE y prueba PWM:**

```powershell
python diagnostico_ble.py
python diagnostico_ble.py --connect
python prueba_pwm.py --pwm 100 --max 150 --step 5
```

En la prueba PWM, S arranca, X o Espacio detiene, +/− ajusta la velocidad y Q sale. Mantener despejada la banda y disponer de una desconexión física. Cerrar el inspector antes de usar otra herramienta BLE.

**Prueba visual del modelo:** editar `MODELO` en `modelo.py` para que apunte a `best.pt` en lugar de `best_tapas_3_clases.pt`, y ejecutar `python modelo.py`. R selecciona el ROI, +/− ajusta la confianza y Q cierra. No controla la banda.

### Entrenamiento y evaluación

El dataset no está incluido. Para reproducir el entrenamiento se requiere un dataset de detección YOLO con `data.yaml`, carpetas `train`, `valid` y `test`, y sus subcarpetas `images` y `labels`. El YAML debe declarar `names: [good_cap, loose_cap, no_cap]` y `nc: 3`.

Modificar `DATASET` en `entrenar_yolo11s.py` para indicar la ruta local. El script parte de `yolo11n.pt`, con 60 épocas máximas, resolución 640, batch 4 y parada anticipada; guarda los resultados en `%LOCALAPPDATA%\Inspector_Tapas_3_Clases` y exporta `best_tapas_3_clases.pt` junto al script.

```powershell
python entrenar_yolo11s.py
```

Para evaluar `best.pt` sobre el conjunto de prueba, usar un YAML con rutas válidas y ejecutar (ajustar la ruta y el dispositivo):

```powershell
yolo detect val model=best.pt data="C:\ruta\dataset\data.yaml" split=test imgsz=640 batch=4 device=cpu plots=True
```

La validación genera matrices de confusión y métricas de detección. Las cifras de rendimiento del modelo y de la banda física deben reportarse a partir de pruebas reales; los contadores de la interfaz representan decisiones del sistema, no una verificación física de la salida de las botellas.

### Estado de la versión 2 y limitaciones

`bottleS_v2.py` utiliza un detector adicional de botellas (por defecto `yolo11n.pt`, con clase `bottle` o `botella`), pero importa `enlace_ble_rapido.py`, que no está incluido en los archivos seleccionados. Por tanto, esta variante no es ejecutable con este repositorio tal como está. El programa principal `bottleS.py` sí utiliza el módulo BLE incluido. El archivo `calibrar_servo.py` tampoco proporciona una interfaz de calibración angular; conserva la prueba de rechazo mediante T.

Este proyecto es un prototipo; su funcionamiento depende de la iluminación, la cámara, la calidad del modelo, el tiempo de respuesta y el montaje mecánico. Antes de operar la banda, verificar los límites PWM, la alimentación del servo, las protecciones de parada y los ángulos reales. No usar el software como único mecanismo de seguridad.

### Licencia

No se incluye una licencia propia del repositorio en los archivos seleccionados. El checkpoint declara AGPL-3.0 de Ultralytics; revisar las condiciones aplicables al código, los pesos y los datos antes de su redistribución. No se incluye el dataset original.

---

## English

### Overview

**BottleS** is an automated PET bottle inspection prototype combining YOLO object detection, OpenCV image processing, visual PID position control, and Bluetooth Low Energy (BLE) communication with an ESP32-S3.

The system locates the cap or neck of a bottle, moves the bottle toward an inspection position, and stops the conveyor to evaluate the cap condition. Depending on the result, the bottle continues along the conveyor or is diverted by an MG995 servo motor.

The main entry point is **`bottleS.py`**. This version uses a single custom cap detection model. `bottleS_v2.py` is an experimental variant that adds a second detector for full-bottle localization and positioning optimization.

### Features

- Manual region of interest (ROI) selection and empty-background learning.
- Visual PID control with adjustable PWM and configurable travel direction in the camera image.
- A default three-second sampling window that retains the highest-confidence detection and tolerates temporary detection loss.
- Full HD dashboard with camera view, inspection state, confidence, counters, and event log.
- BLE acceptance and rejection control, with configurable servo activation delay and hold duration.
- Simulation mode without an ESP32 (`--dry-run`) and diagnostic tools.

### Model classes

The `best.pt` file contains a custom YOLO11n-based object detection model with three classes:

| ID | Class | Condition | Action |
|---:|---|---|---|
| 0 | `good_cap` | Correctly fitted cap | Accept |
| 1 | `loose_cap` | Loose or misaligned cap | Reject |
| 2 | `no_cap` | Bottle without a cap | Reject |

Background is not a fourth class: negative training images should have no object annotations. A missing detection does not itself mean `no_cap`.

### Repository structure

```text
BottleS/
├── bottleS.py
├── bottleS_v2.py
├── best.pt
├── enlace_ble.py
├── actualizar_firmware.py
├── calibrar_servo.py
├── diagnostico_ble.py
├── entrenar_yolo11s.py
├── modelo.py
├── prueba_pwm.py
└── README.md
```

| File | Purpose |
|---|---|
| `bottleS.py` | Main program: cap inspection, PID, Full HD dashboard, and BLE communication. |
| `bottleS_v2.py` | Dual-detector variant with latest-frame capture, latency compensation, and independent rendering. |
| `best.pt` | Trained weights for the three-class cap detector. |
| `enlace_ble.py` | BLE transport, notifications, acknowledgments, and PING/PONG heartbeat. |
| `actualizar_firmware.py` | Adds HOLD support to compatible MG995 firmware without changing calibrated angles. |
| `calibrar_servo.py` | Alternative PID inspection script with a servo test using T. It is not currently a manual angle calibrator. |
| `diagnostico_ble.py` | Device discovery and optional connection, STOP, and PING/PONG test. |
| `entrenar_yolo11s.py` | Custom training; despite its filename, it currently configures `yolo11n.pt`. |
| `modelo.py` | Live camera model test with ROI selection and confidence adjustment. |
| `prueba_pwm.py` | Manual motor PWM speed test for Windows. |

### Requirements

**Hardware:** computer with a camera and Bluetooth LE; ESP32-S3 with compatible firmware; DC motor and L293D driver; MG995 servo motor with a regulated supply suitable for its specifications. Use a common ground and do not power the servo directly from the motor's 12 V supply.

**Software:** Python on Windows (the project includes Windows-specific tools), Ultralytics, OpenCV, NumPy, Bleak, PyTorch, and PyYAML. An NVIDIA CUDA-capable GPU is optional; CPU inference is supported.

Install the dependencies from the repository directory:

```powershell
python -m pip install ultralytics opencv-python numpy bleak torch pyyaml
```

For GPU acceleration, install a PyTorch build compatible with your GPU, drivers, and Python version. Check CUDA availability:

```powershell
python -c "import torch; print(torch.cuda.is_available())"
```

### Running BottleS

Keep `best.pt` and `enlace_ble.py` alongside `bottleS.py`. The following commands explicitly specify the actual model filename because the application's default is `best_tapas_3_clases.pt`.

**Test without an ESP32:**

```powershell
python bottleS.py --model best.pt --camera 0 --device cpu --dry-run
```

**Conveyor inspection with an NVIDIA GPU:**

```powershell
python bottleS.py --model best.pt --camera 0 --device 0 --direction left --delay-ms 1000 --servo-hold-ms 2000 --pwm-min 130 --pwm-max 140 --sample-ms 3000 --fullscreen
```

These values are an example configuration for the prototype and should be adjusted to the physical setup. If the bottle moves from left to right in the camera view, use `--direction right`. This argument does not physically reverse the motor. Change `--camera` for another camera and use `--device cpu` if CUDA is unavailable.

#### Operating sequence

1. Power on the ESP32 and run the program. In hardware mode, the system connects to `Inspector-Botellas` over BLE and confirms a stop before starting.
2. Draw an ROI covering the cap and neck in the inspection area. Confirm with Enter or Space.
3. Remove all bottles and press B to learn the empty background. Wait for the reference capture to finish.
4. Press S to enable the motor. The PID controller brings the detection toward the ROI center, and inspection takes place while the conveyor is stopped.
5. The decision uses the highest valid confidence in the sampling window. If the evidence is insufficient, inspection is retried.
6. The conveyor resumes; rejected bottles trigger the servo after the configured delay. Press X to stop or Q to exit.

#### Keyboard controls

| Key | Action |
|---|---|
| R | Select the ROI again. |
| B | Learn the empty background. |
| S | Start; when retrying, recover inspection according to the current state. |
| X | Stop the conveyor. |
| T | Test the rejection servo while stopped. |
| M | Toggle the background mask view. |
| F | Toggle fullscreen. |
| 1 / 2 / 3 | Set the expected test class: `good_cap` / `loose_cap` / `no_cap`. |
| 0 | Clear the expected class. |
| Q / Esc | Exit. |

#### Main parameters

| Argument | Default | Description |
|---|---:|---|
| `--camera` | 1 | Camera index. |
| `--device` | 0 | Inference device; `cpu` or GPU. |
| `--imgsz` | 640 | Inference image size. |
| `--width` / `--height` | 1280 / 720 | Requested camera resolution. |
| `--panel-width` | 1920 | Native 16:9 dashboard width. |
| `--direction` | right | Travel direction in the image. |
| `--pwm-min` / `--pwm-max` | 65 / 100 | PWM limits while moving. |
| `--kp` / `--ki` / `--kd` | 1.5 / 0.08 / 0.35 | PID gains. |
| `--sample-ms` | 3000 | Sampling window and detection-loss tolerance. |
| `--conf` | 0.55 | Minimum classification confidence. |
| `--detect-conf` | 0.45 | Minimum localization confidence. |
| `--delay-ms` | 1000 | Delay before rejection is activated. |
| `--servo-hold-ms` | 1500 | Time in rejection position; requires HOLD. |
| `--settle-ms` | 450 | Settling time before inspection. |

Run `python bottleS.py --help` for all available options.

### Firmware and auxiliary tools

The repository includes the update utility, **not the original Arduino firmware**. Physical operation requires an ESP32 running the project's compatible BLE firmware, including the `HOLD` command and its acknowledgments. No update is required if this firmware is already installed.

If you have the compatible earlier MG995 firmware, run:

```powershell
python actualizar_firmware.py "C:\path\ESP32_Banda\ESP32_Banda.ino"
```

The script leaves the original file unchanged and generates a sketch in a separate `ESP32_Banda_HOLD` directory. Open the generated sketch in Arduino IDE and upload it to the ESP32. Do not place two complete `.ino` sketches in the same directory. The script does not create firmware from scratch and rejects incompatible input.

**BLE diagnostics and PWM testing:**

```powershell
python diagnostico_ble.py
python diagnostico_ble.py --connect
python prueba_pwm.py --pwm 100 --max 150 --step 5
```

In the PWM test, S starts, X or Space stops, +/− changes speed, and Q exits. Keep the conveyor clear and have a physical power disconnect available. Close the inspector before using another BLE utility.

**Visual model test:** edit `MODELO` in `modelo.py` to point to `best.pt` instead of `best_tapas_3_clases.pt`, then run `python modelo.py`. R selects the ROI, +/− adjusts confidence, and Q exits. This tool does not control the conveyor.

### Training and evaluation

The dataset is not included. Reproducing training requires a YOLO detection dataset with `data.yaml`, `train`, `valid`, and `test` directories, each with `images` and `labels` subdirectories. The YAML must declare `names: [good_cap, loose_cap, no_cap]` and `nc: 3`.

Edit `DATASET` in `entrenar_yolo11s.py` to specify the local path. The script starts from `yolo11n.pt`, uses up to 60 epochs, image size 640, batch size 4, and early stopping. It saves results under `%LOCALAPPDATA%\Inspector_Tapas_3_Clases` and exports `best_tapas_3_clases.pt` alongside the script.

```powershell
python entrenar_yolo11s.py
```

To evaluate `best.pt` on the test set, use a YAML file with valid paths and run (adjust the path and device):

```powershell
yolo detect val model=best.pt data="C:\path\dataset\data.yaml" split=test imgsz=640 batch=4 device=cpu plots=True
```

Validation produces confusion matrices and detection metrics. Model and physical conveyor performance should be reported using actual test results; dashboard counters record inspection decisions rather than physically verified bottle outputs.

### Version 2 status and limitations

`bottleS_v2.py` uses an additional bottle detector (`yolo11n.pt` by default, with a `bottle` or `botella` class), but imports `enlace_ble_rapido.py`, which is not among the selected files. Therefore, this variant cannot run with this repository as provided. The main `bottleS.py` uses the included BLE module. `calibrar_servo.py` does not provide a manual angle calibration interface either; it retains a rejection test using T.

This project is a prototype. Its performance depends on lighting, camera quality, model quality, response times, and mechanical setup. Before running the conveyor, verify PWM limits, servo power, stop protections, and actual servo angles. Do not rely on software as the sole safety mechanism.

### License

No separate repository license is included among the selected files. The checkpoint declares Ultralytics AGPL-3.0; review the applicable terms for code, weights, and data before redistribution. The original dataset is not included.
