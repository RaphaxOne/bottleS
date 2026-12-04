from ultralytics import YOLO
from pathlib import Path
from datetime import datetime
import torch
import yaml
import shutil
import os

# ==========================================
# CONFIGURACION
# ==========================================

# COLOCA AQUI LA RUTA DE TU NUEVO DATASET
DATASET = Path(
    r"C:\Users\rapha\Downloads\Bottle Defects.v1i.yolov11"
)

MODELO = "yolo11n.pt"

EPOCHS = 60
IMGSZ = 640
BATCH = 4

RESULTADOS = (
    Path(os.environ["LOCALAPPDATA"])
    / "Inspector_Tapas_3_Clases"
)


def main():

    archivo = DATASET / "data.yaml"

    if not archivo.exists():
        raise FileNotFoundError(archivo)

    config = yaml.safe_load(
        archivo.read_text(encoding="utf-8")
    )

    # Verificar las clases antes de entrenar
    esperadas = [
        "good_cap",
        "loose_cap",
        "no_cap"
    ]

    if config["nc"] != 3 or config["names"] != esperadas:
        raise ValueError(
            f"Dataset incorrecto: {config['names']}"
        )

    print("Dataset:", DATASET)
    print("Clases:", config["names"])

    # Corregir rutas
    config["path"] = DATASET.resolve().as_posix()
    config["train"] = "train/images"
    config["val"] = "valid/images"
    config["test"] = "test/images"

    fecha = datetime.now().strftime("%Y%m%d_%H%M%S")

    trabajo = RESULTADOS / fecha
    trabajo.mkdir(parents=True, exist_ok=True)

    data = trabajo / "data.yaml"

    data.write_text(
        yaml.safe_dump(config, sort_keys=False),
        encoding="utf-8"
    )

    # Seleccionar GPU
    dispositivo = 0 if torch.cuda.is_available() else "cpu"

    if dispositivo == 0:
        print("GPU:", torch.cuda.get_device_name(0))
    else:
        print("ADVERTENCIA: Entrenamiento en CPU")

    # Modelo preentrenado
    modelo = YOLO(MODELO)

    modelo.train(
        data=str(data),
        epochs=EPOCHS,
        imgsz=IMGSZ,
        batch=BATCH,
        device=dispositivo,

        workers=2,
        cache="ram",
        amp=False,
        patience=15,

        optimizer="AdamW",
        lr0=0.001,

        degrees=3.0,
        translate=0.05,
        scale=0.15,

        hsv_h=0.0,
        hsv_s=0.1,
        hsv_v=0.15,

        fliplr=0.5,
        flipud=0.0,

        mosaic=0.25,
        mixup=0.0,
        close_mosaic=10,

        resume=False,
        save=True,
        save_period=5,
        plots=True,

        project=str(trabajo),
        name="entrenamiento"
    )

    best = (
        Path(modelo.trainer.save_dir)
        / "weights"
        / "best.pt"
    )

    # Verificar el modelo entrenado
    modelo_final = YOLO(str(best))

    print("\nClases del modelo entrenado:")
    print(modelo_final.names)

    if modelo_final.names != dict(enumerate(esperadas)):
        raise RuntimeError("Clases incorrectas")

    destino = (
        Path(__file__).resolve().parent
        / "best_tapas_3_clases.pt"
    )

    shutil.copy2(best, destino)

    print("\nModelo guardado en:")
    print(destino)


if __name__ == "__main__":
    main()