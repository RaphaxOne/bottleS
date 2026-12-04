from pathlib import Path
import time
import cv2
import torch
from ultralytics import YOLO

# CONFIGURACION
MODELO = Path(__file__).resolve().parent / 'best_tapas_3_clases.pt'
CAMARA = 0
IMGSZ = 640  # Usa el mismo imgsz que durante el entrenamiento
CONFIANZA = 0.50
VENTANA = 'Prueba YOLO - Tapas'


def seleccionar_roi(frame, anterior):
    x, y, w, h = map(int, cv2.selectROI(
        'Seleccionar ROI', frame, showCrosshair=True, fromCenter=False
    ))
    cv2.destroyWindow('Seleccionar ROI')
    return (x, y, w, h) if w > 0 and h > 0 else anterior


def color_clase(nombre):
    nombre = ''.join(c for c in nombre.lower() if c.isalnum())
    if nombre in ('goodcap', 'withcap'):
        return (0, 220, 0)
    if nombre in ('loosecap', 'nocap', 'nocaps'):
        return (0, 0, 255)
    return (0, 200, 255)


def main():
    if not MODELO.is_file():
        raise FileNotFoundError(f'No se encontro el modelo: {MODELO}')

    modelo = YOLO(str(MODELO))
    if modelo.task != 'detect':
        raise ValueError('Se necesita un modelo de deteccion de objetos.')
    device = 0 if torch.cuda.is_available() else 'cpu'
    confianza = CONFIANZA
    print('Dispositivo:', device)
    print('Clases:', modelo.names)
    print('R: seleccionar ROI | + / -: confianza | Q: salir')

    cap = cv2.VideoCapture(CAMARA, cv2.CAP_DSHOW)
    try:
        if not cap.isOpened():
            raise RuntimeError('No se pudo abrir la camara. Prueba CAMARA = 0.')
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        ok, frame = cap.read()
        if not ok:
            raise RuntimeError('No se pudo leer la camara.')

        alto, ancho = frame.shape[:2]
        roi = seleccionar_roi(frame, (0, 0, ancho, alto))
        cv2.namedWindow(VENTANA, cv2.WINDOW_NORMAL)
        while True:
            inicio = time.perf_counter()
            ok, frame = cap.read()
            if not ok:
                print('Se perdio la imagen de la camara.')
                break

            alto, ancho = frame.shape[:2]
            x, y, w, h = roi
            if x + w > ancho or y + h > alto:
                roi = (0, 0, ancho, alto)
                x, y, w, h = roi

            recorte = frame[y:y+h, x:x+w].copy()
            resultado = modelo.predict(
                source=recorte, imgsz=IMGSZ, conf=confianza,
                device=device, verbose=False
            )[0]

            vista = frame.copy()
            cv2.rectangle(vista, (x, y), (x+w-1, y+h-1), (0, 255, 255), 2)
            objetivo = (x+w//2, y+h//2)
            cv2.line(vista, (objetivo[0], y), (objetivo[0], y+h-1), (255, 255, 0), 1)
            cv2.drawMarker(vista, objetivo, (255, 255, 0), cv2.MARKER_CROSS, 18, 2)

            cajas = resultado.boxes
            cantidad = len(cajas) if cajas is not None else 0
            if cantidad:
                coords = cajas.xyxy.cpu().numpy()
                probs = cajas.conf.cpu().numpy()
                clases = cajas.cls.cpu().numpy()
                for (x1, y1, x2, y2), prob, clase in zip(coords, probs, clases):
                    x1, y1 = int(x1)+x, int(y1)+y
                    x2, y2 = int(x2)+x, int(y2)+y
                    cx, cy = (x1+x2)//2, (y1+y2)//2
                    nombre = modelo.names[int(clase)]
                    color = color_clase(nombre)
                    cv2.rectangle(vista, (x1,y1), (x2,y2), color, 2)
                    cv2.circle(vista, (cx,cy), 4, color, -1)
                    cv2.putText(vista, f'{nombre} {prob:.0%}', (x1,max(20,y1-8)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
                    cv2.putText(vista, f'X:{cx-x} Y:{cy-y} | eX:{w//2-(cx-x)}',
                                (x1,min(alto-8,y2+20)), cv2.FONT_HERSHEY_SIMPLEX,
                                0.5, color, 1)

            fps = 1/max(time.perf_counter()-inicio, 1e-6)
            estado = f'Objetos: {cantidad}' if cantidad else 'Sin detecciones'
            cv2.rectangle(vista, (0,0), (min(ancho-1,790),65), (20,20,20), -1)
            cv2.putText(vista, f'{estado} | Conf: {confianza:.0%} | FPS: {fps:.1f}',
                        (10,23), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255,255,255), 2)
            cv2.putText(vista, 'R: ROI | +/-: confianza | Q: salir', (10,51),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255,255,255), 1)
            cv2.imshow(VENTANA, vista)

            tecla = cv2.waitKey(1) & 0xFF
            if tecla in (ord('q'), ord('Q'), 27):
                break
            elif tecla in (ord('r'), ord('R')):
                roi = seleccionar_roi(frame, roi)
            elif tecla in (ord('+'), ord('=')):
                confianza = min(0.95, round(confianza+0.05, 2))
            elif tecla in (ord('-'), ord('_')):
                confianza = max(0.05, round(confianza-0.05, 2))
            if cv2.getWindowProperty(VENTANA, cv2.WND_PROP_VISIBLE) < 1:
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == '__main__':
    main()
