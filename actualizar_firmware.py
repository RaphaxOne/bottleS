"""Agrega HOLD al firmware MG995 sin alterar los angulos calibrados."""
import argparse
import re
from pathlib import Path


def actualizar(texto):
    if 'OK HOLD' in texto:
        raise ValueError('El firmware ya contiene OK HOLD; no se ha modificado.')
    cambios = [
        ('uint32_t cola[CAP], ultimoMensaje=0, finServo=0;',
         'uint32_t cola[CAP], ultimoMensaje=0, finServo=0;\nuint32_t tiempoServoMs=TIEMPO_SERVO_MS;'),
        ('finServo=ahora+TIEMPO_SERVO_MS;', 'finServo=ahora+tiempoServoMs;'),
        ('  if(calibrando){responder("ERR CAL_STOP_FIRST");return;}',
         '''  if(calibrando){responder("ERR CAL_STOP_FIRST");return;}
  // Duracion de rechazo configurable, solamente con motor desarmado.
  if(strncmp(s,"HOLD ",5)==0){
    if(marcha||desviado){responder("ERR HOLD_BUSY");return;}
    const char* p=s+5; char* end=nullptr;
    if(*p<'0'||*p>'9'){responder("ERR HOLD_VALUE");return;}
    unsigned long ms=strtoul(p,&end,10);
    if(*end!='\\0'||ms<100||ms>30000){responder("ERR HOLD_VALUE");return;}
    tiempoServoMs=(uint32_t)ms;responder("OK HOLD");return;
  }'''),
    ]
    for antes, despues in cambios:
        if texto.count(antes)!=1:
            raise ValueError(f'Firmware diferente al MG995 esperado: no se encontro una coincidencia unica de {antes!r}. No se modifico el original.')
        texto=texto.replace(antes,despues,1)
    return texto


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('ino', type=Path, help='Ruta del ESP32_Banda.ino calibrado que usas actualmente')
    a=p.parse_args()
    original=a.ino.resolve()
    texto=original.read_text(encoding='utf-8-sig')
    nuevo=actualizar(texto)
    carpeta=original.parent.parent/'ESP32_Banda_HOLD'
    carpeta.mkdir(exist_ok=True)
    destino=carpeta/'ESP32_Banda_HOLD.ino'
    if destino.exists():
        raise FileExistsError(f'{destino} ya existe; renombralo o retíralo antes de repetir.')
    destino.write_text(nuevo,encoding='utf-8')
    print('Original intacto:',original)
    for linea in texto.splitlines():
        if re.search(r'constexpr.*(ANGULO_NORMAL|SERVO_MIN_US|TIEMPO_SERVO_MS)',linea):print('Conservado:',linea)
    print('Abre y carga en Arduino IDE:',destino)

if __name__=='__main__':main()
