"""Inspeccion YOLO + ESP32-S3. Una botella por zona de inspeccion."""
import sys
if sys.platform == "win32":
    sys.coinit_flags = 0  # MTA para bibliotecas que importan pythoncom
    # Evitar que Windows amplie una ventana de baja resolucion por DPI.
    try:
        import ctypes
        if not ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try: ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError): pass

import argparse
import threading
from concurrent.futures import Future
import time
from collections import deque, Counter
import numpy as np
from pathlib import Path
import cv2
import asyncio
from enlace_ble import Enlace, NOMBRE
from ultralytics import YOLO

class EnlaceAislado:
    """Ejecuta todas las operaciones BLE en un hilo MTA independiente de la camara."""
    def __init__(self, nombre, direccion):
        self.nombre = nombre
        self.direccion = direccion
        self._ready = Future()
        self._enlace = None
        self._loop = None
        self._thread = threading.Thread(target=self._worker, name='BLE-MTA', daemon=True)
        self._thread.start()

    def _worker(self):
        com = None
        inicializado = False
        loop = None
        try:
            if sys.platform == 'win32':
                import ctypes
                com = ctypes.windll.ole32
                com.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
                com.CoInitializeEx.restype = ctypes.c_long
                hr = com.CoInitializeEx(None, 0)  # COINIT_MULTITHREADED
                if hr not in (0, 1):
                    raise RuntimeError(f'No se pudo inicializar COM MTA: 0x{hr & 0xffffffff:08X}')
                inicializado = True
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._enlace = Enlace(self.nombre, self.direccion)
            self._ready.set_result(loop)
            loop.run_forever()
        except BaseException as e:
            if not self._ready.done():
                self._ready.set_exception(e)
            else:
                print('FALLO hilo BLE:', e)
        finally:
            if loop is not None:
                pendientes = asyncio.all_tasks(loop)
                for t in pendientes:
                    t.cancel()
                if pendientes:
                    loop.run_until_complete(asyncio.gather(*pendientes, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
                loop.close()
            if inicializado:
                com.CoUninitialize()

    async def _llamar(self, metodo, *args):
        self._loop = await asyncio.shield(asyncio.wrap_future(self._ready))
        if not self._thread.is_alive():
            raise RuntimeError('El hilo BLE no esta disponible')
        coro = getattr(self._enlace, metodo)(*args)
        try:
            f = asyncio.run_coroutine_threadsafe(coro, self._loop)
        except BaseException:
            coro.close()
            raise
        return await asyncio.wrap_future(f)

    async def conectar(self):
        await self._llamar('conectar')

    async def enviar(self, comando):
        await self._llamar('enviar', comando)

    async def esperar(self, respuesta):
        return await self._llamar('esperar', respuesta)

    async def servicio(self):
        return await self._llamar('servicio')

    async def cerrar(self):
        try:
            if self._thread.is_alive():
                await self._llamar('cerrar')
        finally:
            if self._loop is not None and not self._loop.is_closed():
                self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=2)


CLASES = {'good_cap', 'loose_cap', 'no_cap'}
VALIDAS = {'good_cap'}
DEFECTOS = {'loose_cap', 'no_cap'}


def normalizar(nombre):
    return nombre.strip().lower().replace(' ', '_').replace('-', '_')


def limites_roi(roi, w, h):
    x1, y1, x2, y2 = [int(round(v*s)) for v,s in zip(roi,(w,h,w,h))]
    if x2-x1 < 16 or y2-y1 < 16:
        raise RuntimeError('ROI demasiado pequeno; vuelve a seleccionarlo')
    return x1,y1,x2,y2


async def seleccionar_roi(cam, servicio, anterior=None, linea=None):
    # Seleccion en vivo, sin bloquear los PING de BLE.
    ventana = 'Seleccionar ROI - ENTER confirma | ESC cancela'
    puntos = [None, None]
    arrastrando = False
    def mouse(evento,x,y,flags,param):
        nonlocal arrastrando
        if evento == cv2.EVENT_LBUTTONDOWN:
            puntos[:] = [(x,y),(x,y)]; arrastrando = True
        elif evento == cv2.EVENT_MOUSEMOVE and arrastrando:
            puntos[1] = (x,y)
        elif evento == cv2.EVENT_LBUTTONUP and arrastrando:
            puntos[1] = (x,y); arrastrando = False
    cv2.namedWindow(ventana,cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(ventana,mouse)
    print('Arrastra el ROI de las tapas y confirma con ENTER o ESPACIO. ESC cancela.')
    try:
        while True:
            await servicio()
            ok, imagen = cam.read()
            if not ok: raise RuntimeError('No se pudo leer camara durante seleccion')
            h,w=imagen.shape[:2]
            vista=imagen.copy(); elegido=None
            if all(pt is not None for pt in puntos):
                xa,xb=sorted((puntos[0][0],puntos[1][0])); ya,yb=sorted((puntos[0][1],puntos[1][1]))
                xa=max(0,min(w,xa)); xb=max(0,min(w,xb)); ya=max(0,min(h,ya)); yb=max(0,min(h,yb))
                cv2.rectangle(vista,(xa,ya),(xb,yb),(0,255,255),2)
                if xb-xa>=16 and yb-ya>=16:
                    elegido=(xa/w,ya/h,xb/w,yb/h)
                    cv2.line(vista,((xa+xb)//2,ya),((xa+xb)//2,yb),(255,255,0),2)
            elif anterior is not None:
                xa,ya,xb,yb=limites_roi(anterior,w,h)
                cv2.rectangle(vista,(xa,ya),(xb,yb),(0,255,255),2)
            cv2.putText(vista,'Arrastra ROI | ENTER confirma | ESC cancela',(10,26),cv2.FONT_HERSHEY_SIMPLEX,.65,(0,255,255),2)
            cv2.imshow(ventana,vista)
            key=cv2.waitKey(1)&255
            if key in (13,10,32) and elegido is not None and not arrastrando:
                if linea is not None and not elegido[0]<linea<elegido[2]:
                    print('El ROI debe contener la linea indicada por --line')
                else:
                    print('ROI seleccionado:',elegido); return elegido
            if key in (27,ord('q'),ord('Q')) or cv2.getWindowProperty(ventana,cv2.WND_PROP_VISIBLE)<1:
                return None
            await asyncio.sleep(.01)
    finally:
        try: cv2.destroyWindow(ventana)
        except cv2.error: pass

class Fondo:
    def __init__(self, n=35, umbral=30, min_area=100, estabilizar=12):
        self.n, self.umbral = n, umbral
        self.min_area, self.estabilizar = min_area, estabilizar
        self.muestras = []
        self.base = self.ruido = None
        self.aprendiendo = False
        self.espera = 0
    def iniciar(self):
        self.muestras.clear(); self.base = self.ruido = None
        self.aprendiendo = True; self.espera = self.estabilizar
    def actualizar(self, frame):
        # Usar color para diferenciar objetos de brillo similar.
        h,w = frame.shape[:2]
        escala = min(1.,640/w,480/h)
        pequeno = cv2.resize(frame,(max(1,round(w*escala)),max(1,round(h*escala))),interpolation=cv2.INTER_AREA) if escala<1 else frame
        img = cv2.GaussianBlur(pequeno, (5,5), 0)
        if self.aprendiendo:
            if self.espera:
                self.espera -= 1
                return None
            self.muestras.append(img.copy())
            if len(self.muestras)>=self.n:
                stack = np.stack(self.muestras)
                self.base = np.median(stack,axis=0).astype(np.uint8)
                # Variabilidad normal de cada pixel durante calibracion.
                desviacion = np.max(np.abs(stack.astype(np.int16)-self.base.astype(np.int16)),axis=3)
                self.ruido = np.percentile(desviacion,90,axis=0).astype(np.float32)
                self.muestras.clear(); self.aprendiendo = False
            return None # no YOLO durante la calibracion, incluido el ultimo cuadro
        if self.base is None:
            return None
        if self.base.shape != img.shape:
            raise RuntimeError('Cambio de resolucion: volver a aprender fondo')
        delta = img.astype(np.int16)-self.base.astype(np.int16)
        # Compensar cambios globales pequenos de iluminacion, no aprender objetos.
        ajuste = np.clip(np.median(delta[::8,::8],axis=(0,1)), -18,18)
        dif = np.max(np.abs(delta-ajuste),axis=2)
        mascara = (dif >= np.maximum(self.umbral, self.ruido*2+8)).astype(np.uint8)*255
        mascara = cv2.morphologyEx(mascara,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
        mascara = cv2.morphologyEx(mascara,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
        n, etiquetas, stats, _ = cv2.connectedComponentsWithStats(mascara, connectivity=8)
        area_min = max(12,round(self.min_area*img.shape[0]*img.shape[1]/(640*480)))
        validas = stats[:,cv2.CC_STAT_AREA]>=area_min
        validas[0]=False
        limpia = validas[etiquetas].astype(np.uint8)*255
        return cv2.resize(limpia,(w,h),interpolation=cv2.INTER_NEAREST) if escala<1 else limpia

class Confirmacion:
    def __init__(self, n=3, pausa=3.0):
        self.n=n; self.pausa=pausa; self.reset()
    def reset(self):
        self.cuenta=0; self.pos=None; self.ultimo=None
    def paso(self, posicion, ancho, ahora):
        if self.ultimo is not None and ahora-self.ultimo>self.pausa:
            self.reset()
        if posicion is None:
            return False
        if self.pos is None or abs(posicion-self.pos)>ancho*.15:
            self.cuenta=1
        else: self.cuenta+=1
        self.pos=posicion; self.ultimo=ahora
        return self.cuenta>=self.n

class PID:
    # Error en pixeles normalizados a una imagen de 640 px; salida PWM 0..255.
    # Derivada filtrada, integral limitada y anti-windup. No invierte la banda.
    def __init__(self,kp,ki,kd,limite,minimo):
        self.kp,self.ki,self.kd=kp,ki,kd
        self.limite,self.minimo=limite,minimo
        self.reset()
    def reset(self):
        self.i=0.; self.d=0.; self.prev=None; self.t=None
    def paso(self,e,t):
        dt=max(.015,min(.5,t-self.t)) if self.t is not None else .05
        raw=(e-self.prev)/dt if self.prev is not None else 0.
        self.d=.65*self.d+.35*raw
        candidato=max(-100.,min(100.,self.i+e*dt))
        u=self.kp*e+self.ki*candidato+self.kd*self.d
        if 0<u<self.limite or (u>=self.limite and e<0): self.i=candidato
        u=self.kp*e+self.ki*self.i+self.kd*self.d
        self.prev,self.t=e,t
        return round(max(self.minimo,min(self.limite,u))) if u>0 and e>0 else 0

def grupos(dets):
    # El anillo no es evidencia de posicion de tapa: no entra en control ni votos.
    out=[]
    for d in sorted(dets,key=lambda x:x[2]):
        if d[0]=='Broken Ring': continue
        compatible=[g for g in out if any(max(0,min(d[4],v[4])-max(d[3],v[3]))>=.5*max(1,min(d[4]-d[3],v[4]-v[3])) for v in g)]
        if compatible:
            g=compatible[0];g.append(d)
            for extra in compatible[1:]:g.extend(extra);out.remove(extra)
        else:out.append([d])
    return out

class VentanaConfianza:
    """Maximo de confianza de una sola botella en reposo; no vota por clase."""
    def __init__(self, duracion, umbral):
        self.duracion=duracion; self.umbral=umbral; self.reset()
    def reset(self):
        self.inicio=None; self.mejor=None
    def iniciar(self, ahora, grupo):
        self.reset(); self.inicio=ahora; self.observar(grupo)
    def observar(self, grupo):
        if grupo:
            for d in grupo:
                if d[0] in CLASES and d[1]>=self.umbral:
                    if self.mejor is None or d[1]>self.mejor[1]:
                        self.mejor=d
    def terminada(self, ahora):
        return self.inicio is not None and ahora-self.inicio>=self.duracion
    def restante(self, ahora):
        return max(0.,self.duracion-(ahora-self.inicio)) if self.inicio is not None else self.duracion


def presencia_local(mascara, deteccion, limites):
    """No liberar una decision almacenada si ya no hay objeto cerca de la tapa."""
    if mascara is None or deteccion is None:return False
    _,_,cx,bx,ex,cy=deteccion
    x1,y1,x2,y2=limites
    radio=max(4,round((ex-bx)*.6))
    zona=mascara[max(y1,round(cy)-radio):min(y2,round(cy)+radio),max(x1,bx):min(x2,ex)]
    return bool(zona.size and cv2.countNonZero(zona)/zona.size>=.05)

# Interfaz OpenCV: no requiere Qt, Tkinter ni librerias adicionales.
ETIQUETAS={'good_cap':'GoodCap','loose_cap':'LooseCap','no_cap':'NoCap'}
TONOS={'good_cap':(115,220,95),'loose_cap':(75,173,255),'no_cap':(105,105,255)}

def dibujar_panel(frame,estado,pwm,mensaje,actual,conteo,clases,pruebas,esperado,eventos,sim,delay,hold,servo,error,memoria=False,panel_width=1920):
    # Renderizar cada elemento en resolucion nativa (no escalar un panel rasterizado).
    W,H=panel_width,round(panel_width*9/16)
    k=W/1600
    def px(v): return round(v*k)
    def punto(x,y): return (px(x),px(y))
    def rect(x1,y1,x2,y2,c,g=-1):
        cv2.rectangle(im,punto(x1,y1),punto(x2,y2),c,-1 if g<0 else max(1,round(g*k)),cv2.LINE_AA)
    def circulo(x,y,r,c):
        cv2.circle(im,punto(x,y),max(1,px(r)),c,-1,cv2.LINE_AA)
    im=np.full((H,W,3),(14,10,15),np.uint8)
    tinta=(232,218,232); suave=(166,154,175); violeta=(244,169,205); azul=(245,191,118)
    fondo=(29,19,26); borde=(63,41,65)
    def texto(t,x,y,esc=.53,c=tinta,g=1,maxw=None):
        t=str(t)
        # Las etiquetas pequenas ganan legibilidad sin cambiar la distribucion.
        esc=max(esc,.45)*k
        g=max(1,round(g*k))
        if maxw is not None: maxw=px(maxw)
        if maxw and cv2.getTextSize(t,cv2.FONT_HERSHEY_SIMPLEX,esc,g)[0][0]>maxw:
            while t and cv2.getTextSize(t+'...',cv2.FONT_HERSHEY_SIMPLEX,esc,g)[0][0]>maxw:
                t=t[:-1]
            t+='...' 
        cv2.putText(im,t,punto(x,y),cv2.FONT_HERSHEY_SIMPLEX,esc,c,g,cv2.LINE_AA)
    def caja(x,y,w,h,relleno=fondo):
        rect(x,y,x+w,y+h,relleno)
        rect(x,y,x+w,y+h,borde,1)
    def seccion(t,y,h):
        caja(1058,y,528,h)
        rect(1074,y+16,1078,y+35,violeta)
        texto(t,1088,y+31,.55,azul,1)
    def metricas(valores,y):
        ancho=494//len(valores)
        for i,(n,t,c) in enumerate(valores):
            xx=1075+i*ancho
            caja(xx,y,ancho-8,60,(19,13,20))
            texto(n,xx+12,y+28,.85,c,2)
            texto(t,xx+12,y+49,.39,suave,maxw=ancho-22)
    # Area camara, conserva relacion de aspecto y evita ampliar fuera del lienzo.
    fh,fw=frame.shape[:2]; escala=min(px(1038)/fw,px(754)/fh)
    dw,dh=max(1,round(fw*escala)),max(1,round(fh*escala))
    ox,oy=(px(1046)-dw)//2,px(55)+(px(754)-dh)//2
    im[oy:oy+dh,ox:ox+dw]=cv2.resize(frame,(dw,dh),interpolation=cv2.INTER_AREA if escala<1 else cv2.INTER_CUBIC)
    texto('CAMARA  /  INSPECCION VISUAL',20,31,.65,violeta,2)
    texto(f'{estado}   |   PWM {pwm}'+(f'   |   Error {error:+.1f} px' if error is not None else ''),20,49,.43,suave)
    texto(mensaje,20,837,.55,tinta,maxw=1000)
    texto('R ROI   B fondo   S marcha/reintento   X parada   T servo   M mascara   F pantalla   Q salir',20,866,.48,suave,maxw=1000)
    # Columna de inspeccion.
    caja(1058,12,528,77)
    texto('PANEL DE INSPECCION',1075,41,.86,violeta,2)
    texto('MODO AUTOMATICO',1075,68,.47,tinta,1)
    texto('ESP32: SIMULADA' if sim else 'ESP32: BLE',1400,68,.46,suave)
    seccion('MEJOR MUESTRA / MEMORIA' if memoria else 'DETECCION ACTUAL',99,122)
    if actual:
        n,c=actual[:2]
        texto(ETIQUETAS.get(n,n),1076,166,1.0,TONOS.get(n,tinta),2)
        texto(f'{c:.1%}',1454,166,.83,azul,2)
        texto(('Candidata: ' if memoria and estado=='CLASIFICAR' else '')+('Aceptar' if n in VALIDAS else 'Rechazar'),1076,198,.53,suave)
    else:
        texto('Sin deteccion',1076,167,.85,suave,2)
        texto('Coloca una botella dentro del ROI',1076,198,.52,suave)
    seccion('CONTADORES',231,142)
    ok,mal=conteo['OK'],conteo['RECHAZO']
    metricas([(ok,'Aceptadas',TONOS['good_cap']),(mal,'Rechazadas',violeta),(ok+mal,'Total',azul)],271)
    for i,n in enumerate(ETIQUETAS):
        xx=1076+i*164
        circulo(xx+4,350,4,TONOS[n])
        texto(f'{ETIQUETAS[n]} {clases[n]}',xx+14,355,.46,TONOS[n])
    seccion('PRUEBA DE ACEPTACION / RECHAZO',383,131)
    texto('Esperado: '+(ETIQUETAS.get(esperado,esperado) if esperado else 'Sin definir')+'  (1-3; 0 limpiar)',1076,432,.45,suave,maxw=490)
    metricas([(pruebas['total'],'Pruebas',azul),(pruebas['aciertos'],'Aciertos',azul),(pruebas['fa'],'F. aceptados',azul),(pruebas['fr'],'F. rechazados',azul)],442)
    seccion('SERVO MG995',524,95)
    texto(f'Retardo: {delay} ms   |   Permanencia: {hold} ms',1076,574,.49,tinta)
    texto(servo,1076,601,.48,violeta,maxw=490)
    seccion('REGISTRO DE EVENTOS',629,214)
    texto('HORA',1076,677,.42,suave);texto('CLASE',1185,677,.42,suave);texto('CONF.',1350,677,.42,suave);texto('RESULTADO',1440,677,.42,suave)
    for i,(hora,n,c,d) in enumerate(eventos):
        yy=702+i*23
        texto(hora,1076,yy,.44,suave)
        texto(ETIQUETAS.get(n,'Sin clase'),1185,yy,.46,TONOS.get(n,tinta))
        texto(f'{c:.0%}',1350,yy,.45,azul)
        texto('ACEPTAR' if d=='OK' else 'RECHAZAR',1440,yy,.47,TONOS['good_cap'] if d=='OK' else TONOS['no_cap'])
    texto('1 GoodCap  |  2 LooseCap  |  3 NoCap',1076,865,.45,suave)
    texto('Pruebas: marca la clase real de la siguiente botella.',1076,885,.39,suave,maxw=490)
    return im


async def main():
    p=argparse.ArgumentParser(description='Inspeccion ROI con centrado aproximado y reintentos en reposo')
    p.add_argument('--camera',type=int,default=1)
    p.add_argument('--device',default='0')
    p.add_argument('--model',default=str(Path(__file__).resolve().parent/'best_tapas_3_clases.pt'))
    p.add_argument('--name',default=NOMBRE);p.add_argument('--address')
    p.add_argument('--direction',choices=['right','left'],default='right')
    p.add_argument('--imgsz',type=int,default=640)
    p.add_argument('--width',type=int,default=1280);p.add_argument('--height',type=int,default=720)
    p.add_argument('--panel-width',type=int,choices=[1280,1600,1920,2560,3840],default=1920,help='Ancho nativo del panel 16:9; 1920 Full HD')
    p.add_argument('--fullscreen',action='store_true',help='Iniciar panel en pantalla completa; F alterna')
    p.add_argument('--mode',choices=['roi','line'],default='roi',help='roi: aproximar al centro del ROI; line: aproximar a la linea indicada')
    p.add_argument('--line',type=float,default=.50)
    p.add_argument('--delay-ms',type=int,default=1000,help='Retardo desde reanudacion hasta orden de rechazo')
    p.add_argument('--servo-hold-ms',type=int,default=1500,help='Tiempo en posicion de rechazo; requiere firmware HOLD (100-30000 ms)')
    p.add_argument('--pwm-max',type=int,default=100);p.add_argument('--pwm-min',type=int,default=65)
    p.add_argument('--kp',type=float,default=1.5);p.add_argument('--ki',type=float,default=.08);p.add_argument('--kd',type=float,default=.35)
    p.add_argument('--tol',type=float,default=10,help='Tolerancia en pixeles equivalentes a 640 de ancho')
    p.add_argument('--center-tol',type=float,default=None,help='Margen de centrado ROI; por defecto usa --tol (10 px)')
    p.add_argument('--approach-ms',type=int,default=0,help='Limite total opcional de aproximacion; 0 desactivado')
    p.add_argument('--retry-ms',type=int,default=700,help='Pausa entre intentos de deteccion con banda detenida')
    p.add_argument('--settle-ms',type=int,default=450)
    p.add_argument('--hold-ms',type=int,default=1500)
    p.add_argument('--conf',type=float,default=.55)
    p.add_argument('--sample-ms',type=int,default=3000,help='Ventana de maxima confianza y tolerancia de perdida (ms)')
    p.add_argument('--bg-threshold',type=int,default=30)
    p.add_argument('--bg-overlap',type=float,default=.22,help='Fraccion minima de primer plano en caja YOLO')
    p.add_argument('--bg-min-area',type=int,default=100,help='Area minima de cambio equivalente a 640x480')
    p.add_argument('--detect-conf',type=float,default=.45,help='Confianza minima para localizar tapa')
    p.add_argument('--confirm-frames',type=int,default=3)
    p.add_argument('--release-clear-ms',type=int,default=600,help='Tiempo sin detecciones para rearmar el ROI')
    p.add_argument('--roi-clear',type=float,default=.04,help='Fraccion maxima de primer plano para considerar ROI libre')
    p.add_argument('--roi',type=float,nargs=4,default=None,metavar=('X1','Y1','X2','Y2'),help='ROI normalizado opcional; si no se indica, seleccionar al inicio')
    p.add_argument('--debug-bg',action='store_true',help='Mostrar cajas descartadas y fraccion de fondo')
    p.add_argument('--dry-run',action='store_true')
    a=p.parse_args()
    if not 100<=a.servo_hold_ms<=30000:p.error('--servo-hold-ms debe estar entre 100 y 30000')
    if not 500<=a.sample_ms<=10000:p.error('--sample-ms debe estar entre 500 y 10000')
    if not (0<a.pwm_min<=a.pwm_max<=255 and (a.roi is None or (0<=a.roi[0]<a.roi[2]<=1 and 0<=a.roi[1]<a.roi[3]<=1 and (a.mode=='roi' or a.roi[0]<a.line<a.roi[2]))) and 0<a.line<1 and 100<=a.release_clear_ms<=5000 and 0<=a.roi_clear<=1 and 1<=a.bg_min_area and .3<=a.detect_conf<=a.conf and 2<=a.confirm_frames<=10 and 0<=a.delay_ms<=30000 and 0<a.tol<=40 and .3<=a.conf<=1 and 0<=a.bg_overlap<=1 and 1<=a.bg_threshold<=255 and a.settle_ms>=200 and a.hold_ms>=500 and min(a.kp,a.ki,a.kd)>=0):p.error('Parametros fuera de rango')
    if not ((a.center_tol is None or 1<=a.center_tol<=150) and (a.approach_ms==0 or 200<=a.approach_ms<=10000) and 100<=a.retry_ms<=10000):p.error('Parametros de centrado/reintento fuera de rango')
    if not Path(a.model).is_file(): raise FileNotFoundError(f'Modelo no encontrado: {a.model}. Usa --model RUTA')
    model=YOLO(a.model)
    nombres={i:normalizar(n) for i,n in model.names.items()}
    if model.task!='detect' or len(nombres)!=3 or set(nombres.values())!=CLASES:
        raise RuntimeError(f'Modelo incompatible: {model.names}. Usa el modelo propio de tres clases.')
    print('Modelo:',a.model,'| Clases:',model.names)
    if sys.platform=='win32':
        cam=cv2.VideoCapture(a.camera,cv2.CAP_DSHOW)
        if not cam.isOpened():cam.release();cam=cv2.VideoCapture(a.camera)
    else:cam=cv2.VideoCapture(a.camera)
    cam.set(cv2.CAP_PROP_FRAME_WIDTH,a.width);cam.set(cv2.CAP_PROP_FRAME_HEIGHT,a.height)
    link=None; fondo=Fondo(35,a.bg_threshold,a.bg_min_area);confirmacion=Confirmacion(a.confirm_frames,a.sample_ms/1000);pid=PID(a.kp,a.ki,a.kd,a.pwm_max,a.pwm_min)
    estado='PARADA';mensaje='B: aprender fondo vacio; S: arrancar';pwm=0;ultimo_pwm=0.;conteo=Counter()
    inicio=0.;muestras=VentanaConfianza(a.sample_ms/1000,a.conf);decision=None;libres=0;pos=None;ultimo_progreso=0.;mejor_error=1e9
    mostrar_mascara=False; libre_desde=None; pos_estable=None
    clases_contadas=Counter(); eventos=deque(maxlen=6); pruebas=Counter(); esperado=None; clase_decidida=None; conf_decidida=0.0
    ventana='Inspeccion de tapas'
    servo_desde=None
    signo=1 if a.direction=='right' else -1
    tolerancia=a.center_tol if a.mode=='roi' and a.center_tol is not None else a.tol
    limite_aprox=float('inf'); reintentos=0; intentos=0; ultimo_visto=0.; corregir=True
    async def cmd(c,ack=None):
        if link:
            await link.enviar(c)
            if ack:await link.esperar(ack)
        elif not c.startswith('PWM '):print('[SIM]',c)
    async def velocidad(v,force=False):
        nonlocal pwm,ultimo_pwm
        now=time.monotonic()
        if force or (v==0 and pwm!=0) or now-ultimo_pwm>=.10 and (v!=pwm or now-ultimo_pwm>=.30):
            await cmd(f'PWM {v}','OK PWM');pwm=v;ultimo_pwm=time.monotonic()
    async def stop(texto):
        nonlocal estado,mensaje,pwm,servo_desde,decision
        servo_desde=None; muestras.reset(); decision=None
        estado='PARADA';pwm=0;pid.reset();confirmacion.reset();mensaje=texto;print(texto)
        await cmd('STOP','OK STOP')
    async def reintentar(texto):
        nonlocal estado,mensaje,inicio,reintentos,decision
        await velocidad(0,force=pwm!=0)
        estado='REINTENTAR';inicio=time.monotonic();reintentos+=1
        confirmacion.reset();pid.reset();muestras.reset();decision=None
        mensaje=f'Reintento {reintentos}: {texto}';print(mensaje)
    async def servicio_ble():
        if link:
            for m in await link.servicio():
                if m.startswith('ERR') or m=='READY':raise RuntimeError('ESP32: '+m)
    try:
        if not cam.isOpened():raise RuntimeError('No se pudo abrir camara')
        ok,frame=cam.read()
        if not ok:raise RuntimeError('No se pudo leer camara')
        if not a.dry_run:
            link=EnlaceAislado(a.name,a.address);await link.conectar()
            # Configurar duracion antes de armar. Fallar con motor detenido si falta HOLD.
            try: await cmd(f'HOLD {a.servo_hold_ms}','OK HOLD')
            except Exception as e: raise RuntimeError('No se pudo configurar HOLD. Actualiza el firmware con actualizar_firmware.py. '+str(e)) from e
        # Motor desarmado y STOP confirmado por Enlace.conectar.
        if a.roi is None:
            a.roi=await seleccionar_roi(cam,servicio_ble,linea=a.line if a.mode=='line' else None)
            if a.roi is None:return
        ok,frame=cam.read()
        if not ok:raise RuntimeError('No se pudo leer camara')
        h,w=frame.shape[:2];x1,y1,x2,y2=limites_roi(a.roi,w,h)
        # Calentar YOLO con el mismo recorte a color que se usara durante el ciclo.
        # La banda permanece desarmada; en caso de calentamiento largo, renovar PING.
        if link:
            await cmd('STOP','OK STOP')
        model.predict(frame[y1:y2,x1:x2].copy(),imgsz=a.imgsz,device=a.device,verbose=False)
        if link:
            await cmd('PING','PONG')
        cv2.namedWindow(ventana,cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
        # Ajustar al area visible del escritorio sin forzar 1440x810.
        ancho_panel=a.panel_width; alto_panel=round(ancho_panel*9/16)
        ancho_ventana,alto_ventana=ancho_panel,alto_panel
        if sys.platform=='win32':
            try:
                from ctypes import wintypes
                area=wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(48,0,ctypes.byref(area),0):
                    escala=min(1.,max(1,area.right-area.left-24)/ancho_panel,max(1,area.bottom-area.top-80)/alto_panel)
                    ancho_ventana,alto_ventana=round(ancho_panel*escala),round(alto_panel*escala)
            except (AttributeError,OSError,NameError): pass
        cv2.resizeWindow(ventana,ancho_ventana,alto_ventana)
        pantalla_completa=a.fullscreen
        if pantalla_completa:cv2.setWindowProperty(ventana,cv2.WND_PROP_FULLSCREEN,cv2.WINDOW_FULLSCREEN)
        print(f'Camara real: {w}x{h} | Panel nativo: {ancho_panel}x{alto_panel} | F: pantalla completa')
        mensaje='Retira las botellas y pulsa B para aprender fondo; S para arrancar'
        print(mensaje)
        # B confirma expresamente que la banda esta vacia antes de aprender el fondo.
        while True:
            ok,frame=cam.read();captura=time.monotonic()
            if not ok:raise RuntimeError('Camara desconectada')
            await servicio_ble()
            h,w=frame.shape[:2];x1,y1,x2,y2=limites_roi(a.roi,w,h);linea=(x1+x2)//2 if a.mode=='roi' else round(a.line*w)
            mascara=fondo.actualizar(frame)
            dets=[]; ring=False
            if mascara is not None and cv2.countNonZero(mascara[y1:y2,x1:x2])>0:
                res=model.predict(frame[y1:y2,x1:x2].copy(),imgsz=a.imgsz,conf=a.detect_conf,iou=.5,agnostic_nms=False,device=a.device,verbose=False)[0]
                for b in res.boxes:
                    bx,by,ex,ey=map(int,b.xyxy[0].tolist());bx=max(x1,bx+x1);by=max(y1,by+y1);ex=min(x2,ex+x1);ey=min(y2,ey+y1)
                    if ex<=bx or ey<=by:continue
                    nombre=nombres[int(b.cls.item())];conf=float(b.conf.item());cx=(bx+ex)/2;cy=(by+ey)/2
                    dentro=x1<=cx<=x2 and y1<=cy<=y2
                    fg=cv2.countNonZero(mascara[by:ey,bx:ex])/((ex-bx)*(ey-by))
                    pasa=dentro and fg>=a.bg_overlap
                    if pasa:
                        dets.append((nombre,conf,cx,bx,ex,cy));ring|=nombre=='Broken Ring'
                    color=(140,140,140) if not pasa or nombre=='Broken Ring' else (0,210,0) if nombre in VALIDAS else (0,0,230)
                    if (pasa and nombre!='Broken Ring') or a.debug_bg:
                        cv2.rectangle(frame,(bx,by),(ex,ey),color,2);cv2.putText(frame,f'{nombre} {conf:.0%} FG:{fg:.0%}',(bx,max(15,by-4)),cv2.FONT_HERSHEY_SIMPLEX,.48,color,1)
            gs=grupos(dets);now=time.monotonic();error=None;g=None
            roi_fg=(cv2.countNonZero(mascara[y1:y2,x1:x2])/max(1,(x2-x1)*(y2-y1))) if mascara is not None else 1.0
            if len(gs)==1:
                g=gs[0];top=max(g,key=lambda d:d[1]);pos=top[2];error=signo*(linea-pos)*640/w
                cv2.circle(frame,(round(pos),round(top[5])),5,(0,255,255),-1)
            else:pos=None
            if estado!='PARADA':
                # Los fallos de hardware/comunicacion conservan la parada de seguridad.
                # Las dudas de vision se recuperan sin desarmar el motor.
                if now-captura>.85 and pwm!=0:
                    await stop('FALLO: procesamiento demasiado lento con banda en marcha')
                elif len(gs)>1 and estado!='REINTENTAR':
                    if estado=='LIBERAR':await stop('FALLO: nueva botella antes de liberar zona')
                    else:await reintentar('varias tapas en ROI; separar botellas')
                elif estado=='BUSCAR':
                    if g:
                        libres=0
                        await velocidad(0)
                        if confirmacion.paso(pos,w,now):
                            confirmacion.reset();reintentos=0;intentos=0;corregir=True
                            limite_aprox=now+a.approach_ms/1000 if a.approach_ms else float('inf')
                            if error<=tolerancia:
                                estado='ASENTAR';inicio=time.monotonic();intentos=1
                            else:
                                estado='APROXIMAR';pid.reset();ultimo_progreso=ultimo_visto=now;mejor_error=error
                            mensaje='Botella confirmada; aproximando al centro'
                    elif mascara is not None:
                        if confirmacion.cuenta:
                            await velocidad(0)
                            if now-confirmacion.ultimo>a.sample_ms/1000:
                                await reintentar('deteccion perdida al confirmar')
                            else:mensaje='Esperando recuperar la tapa sin mover banda'
                        else:
                            referencia=linea;f=max(4,round(w*.025))
                            franja=mascara[y1:y2,max(x1,referencia-f):min(x2,referencia+f)]
                            if franja.size and cv2.countNonZero(franja)/franja.size>.35:
                                libres+=1
                                if libres>=3:await reintentar('objeto aun no reconocido')
                            else:libres=0
                elif estado=='APROXIMAR':
                    if g is None:
                        await velocidad(0,force=pwm!=0)
                        if now-ultimo_visto>a.sample_ms/1000:await reintentar('tapa perdida durante aproximacion')
                        else:mensaje='Tapa intermitente; PID en pausa'
                    else:
                        ultimo_visto=now
                        if error<mejor_error-2:mejor_error=error;ultimo_progreso=now
                        if error<=tolerancia:
                            await velocidad(0,True);estado='ASENTAR';inicio=time.monotonic();intentos+=1
                            mensaje='Posicion aproximada; inspeccion en reposo'
                        elif now>=limite_aprox or now-ultimo_progreso>3:
                            await velocidad(0,True);estado='ASENTAR';inicio=time.monotonic();corregir=False
                            mensaje='Sin progreso; inspeccion en posicion actual'
                        else:
                            await velocidad(pid.paso(error,now))
                elif estado=='ASENTAR':
                    await velocidad(0)
                    if now-inicio>=a.settle_ms/1000:
                        if g is None:
                            if now-inicio>=a.settle_ms/1000+a.sample_ms/1000:await reintentar('no se ve la tapa al parar')
                            else:mensaje='Esperando tapa con banda detenida'
                        elif corregir and error>tolerancia and intentos<4 and now<limite_aprox:
                            estado='APROXIMAR';pid.reset();ultimo_progreso=ultimo_visto=now;mejor_error=error
                            mensaje='Corrigiendo posicion de la botella'
                        else:
                            pos_estable=pos;estado='CLASIFICAR';inicio=now;muestras.iniciar(now,g)
                            mensaje='Clasificando botella detenida'
                elif estado=='REINTENTAR':
                    await velocidad(0)
                    if len(gs)>1:confirmacion.reset()
                    if now-inicio>=a.retry_ms/1000:
                        if confirmacion.paso(pos if len(gs)==1 else None,w,now):
                            confirmacion.reset();estado='ASENTAR';inicio=time.monotonic();corregir=False
                            mensaje='Deteccion recuperada; inspeccion sin mover banda'
                        # Nunca reanudar por ausencia de deteccion: podria quedar una botella.
                elif estado=='CLASIFICAR':
                    await velocidad(0)
                    if g is not None and abs(pos-pos_estable)*640/w>max(2*tolerancia,20):
                        await reintentar('posicion de la muestra cambio; descartar memoria')
                    else:
                        if not muestras.terminada(now):muestras.observar(g)
                        mejor=muestras.mejor
                        mensaje=(f'Mejor {ETIQUETAS[mejor[0]]} {mejor[1]:.1%}' if mejor else 'Buscando muestra fiable')+f' | {muestras.restante(now):.1f} s'+(' | deteccion intermitente' if g is None else '')
                        if muestras.terminada(now):
                            if mejor is None:
                                await reintentar('ninguna muestra supero confianza minima')
                            elif g is None and not presencia_local(mascara,mejor,(x1,y1,x2,y2)):
                                await reintentar('no se confirma presencia fisica de la muestra')
                            else:
                                clase_decidida,conf_decidida=mejor[:2]
                                decision='OK' if clase_decidida in VALIDAS else 'RECHAZO'
                                mensaje=f'{decision} | maximo {ETIQUETAS[clase_decidida]} {conf_decidida:.1%}';print(mensaje)
                                await cmd('ACCEPT','OK ACCEPT') if decision=='OK' else await cmd('BAD','OK BAD')
                                estado='MOSTRAR';inicio=time.monotonic()
                elif estado=='MOSTRAR':
                    await velocidad(0)
                    if g is not None and abs(pos-pos_estable)*640/w>max(2*tolerancia,20):
                        await reintentar('posicion cambio antes de liberar')
                    elif now-inicio>=a.hold_ms/1000:
                        # Conservar la decision de la ventana aunque YOLO parpadee.
                        if g is None and not presencia_local(mascara,muestras.mejor,(x1,y1,x2,y2)):
                            await reintentar('muestra ausente antes de liberar')
                        else:
                            # Contar una sola vez, al confirmar la salida.
                            await velocidad(a.pwm_max,True)
                            if decision=='RECHAZO':
                                await cmd(f'REJECT {a.delay_ms}','OK REJECT');servo_desde=time.monotonic()+a.delay_ms/1000
                            conteo[decision]+=1
                            if clase_decidida: clases_contadas[clase_decidida]+=1
                            eventos.appendleft((time.strftime('%H:%M:%S'),clase_decidida,conf_decidida,decision))
                            if esperado is not None:
                                pruebas['total']+=1
                                if esperado==clase_decidida:pruebas['aciertos']+=1
                                if esperado in DEFECTOS and decision=='OK':pruebas['fa']+=1
                                if esperado in VALIDAS and decision=='RECHAZO':pruebas['fr']+=1
                                esperado=None
                            estado='LIBERAR';inicio=time.monotonic();libres=0;libre_desde=None
                elif estado=='LIBERAR':
                    await velocidad(a.pwm_max)
                    libre=(not g and (roi_fg<=a.roi_clear if a.mode=='roi' else not ring))
                    libres=libres+1 if libre else 0
                    libre_desde=(now if libre_desde is None else libre_desde) if libre else None
                    espera=max(.4,(a.delay_ms+a.servo_hold_ms+150)/1000) if decision=='RECHAZO' else .4
                    if libres>=4 and libre_desde is not None and now-libre_desde>=a.release_clear_ms/1000 and now-inicio>=espera:
                        estado='BUSCAR';pid.reset();libres=0;confirmacion.reset();muestras.reset()
                    elif now-inicio>max(8.,espera+5):await stop('FALLO: zona no liberada; retirar botella')
                if estado=='BUSCAR' and g is None and not confirmacion.cuenta:await velocidad(a.pwm_max)
            cv2.rectangle(frame,(x1,y1),(x2,y2),(225,150,195),2)
            cv2.line(frame,(linea,y1),(linea,y2),(0,255,255),2)
            margen=round(tolerancia*w/640)
            for borde in (linea-margen,linea+margen):
                if x1<borde<x2:cv2.line(frame,(borde,y1),(borde,y2),(0,160,160),1)
            txt=(f'Estabilizando camara: {fondo.espera}' if fondo.espera else f'Aprendiendo fondo vacio: {len(fondo.muestras)}/{fondo.n}') if fondo.aprendiendo else (mensaje if estado=='REINTENTAR' else 'Confirmando objeto: '+str(confirmacion.cuenta)+'/'+str(confirmacion.n) if confirmacion.cuenta else mensaje)
            memoria=estado in ('CLASIFICAR','MOSTRAR') and muestras.mejor is not None
            actual=muestras.mejor if memoria else max(g,key=lambda d:d[1]) if g else None
            if servo_desde is None: servo_txt='Normal / sin rechazo pendiente'
            elif now<servo_desde:servo_txt=f'Activacion en {servo_desde-now:.1f} s (est.)'
            elif now<servo_desde+a.servo_hold_ms/1000:servo_txt=f'Rechazo: quedan {servo_desde+a.servo_hold_ms/1000-now:.1f} s (est.)'
            else:servo_desde=None;servo_txt='Normal / fin estimado'
            panel=dibujar_panel(frame,estado,pwm,txt,actual,conteo,clases_contadas,pruebas,esperado,eventos,a.dry_run,a.delay_ms,a.servo_hold_ms,servo_txt,error,memoria,panel_width=a.panel_width)
            cv2.imshow(ventana,panel)
            if mostrar_mascara and mascara is not None:cv2.imshow('Mascara de fondo',mascara)
            key=cv2.waitKey(1)&255
            if key in (ord('q'),27) or cv2.getWindowProperty(ventana,cv2.WND_PROP_VISIBLE)<1:break
            if key in (ord('1'),ord('2'),ord('3')):
                esperado=('good_cap','loose_cap','no_cap')[key-ord('1')]
            elif key==ord('0'):esperado=None
            elif key in (ord('f'),ord('F')):
                pantalla_completa=not pantalla_completa
                cv2.setWindowProperty(ventana,cv2.WND_PROP_FULLSCREEN,cv2.WINDOW_FULLSCREEN if pantalla_completa else cv2.WINDOW_NORMAL)
                if not pantalla_completa:cv2.resizeWindow(ventana,ancho_ventana,alto_ventana)
            elif key==ord('b'):
                await stop('Aprendiendo fondo: retirar botellas');fondo.iniciar()
            elif key==ord('s') and estado=='PARADA':
                if fondo.base is None or fondo.aprendiendo:mensaje='Espera a que aprenda el fondo'
                elif mascara is None:mensaje='Espera el primer cuadro despues del aprendizaje'
                elif cv2.countNonZero(mascara[y1:y2,x1:x2])/max(1,(x2-x1)*(y2-y1))>.08:mensaje='Zona ocupada: vacia la banda o pulsa B para recalibrar'
                else:
                    await cmd('ARM','OK ARM');estado='BUSCAR';pid.reset();libres=0;reintentos=0;mensaje='Banda en marcha';await velocidad(a.pwm_max,True)
            elif key==ord('x'):await stop('Parada manual')
            elif key==ord('s') and estado=='REINTENTAR':
                mensaje='Reintentando ahora con banda detenida';inicio=time.monotonic()-a.retry_ms/1000;confirmacion.reset()
            elif key==ord('r'):
                await stop('Banda detenida para seleccionar ROI')
                nuevo=await seleccionar_roi(cam,servicio_ble,a.roi,a.line if a.mode=='line' else None)
                if nuevo is not None:
                    a.roi=nuevo
                    fondo=Fondo(35,a.bg_threshold,a.bg_min_area)
                    mensaje='ROI actualizado; retira botellas y pulsa B'
                else:mensaje='ROI anterior conservado; banda detenida'
                muestras.reset();decision=None;libres=0
            elif key==ord('t') and estado=='PARADA':
                await cmd('TEST','OK TEST');servo_desde=time.monotonic()
            elif key==ord('m'):
                mostrar_mascara=not mostrar_mascara
                if not mostrar_mascara:
                    try:cv2.destroyWindow('Mascara de fondo')
                    except cv2.error:pass
            await asyncio.sleep(0)
    finally:
        try:
            if link:await link.cerrar()
        finally:cam.release();cv2.destroyAllWindows()

if __name__=='__main__':
    try:asyncio.run(main())
    except KeyboardInterrupt:pass
    except Exception as e:print('FALLO:',e);raise
