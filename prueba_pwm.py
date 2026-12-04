"""Prueba manual de PWM para Inspector_Botellas_PID (Windows)."""
import sys
if sys.platform == 'win32':
    sys.coinit_flags = 0
import argparse
import asyncio
import msvcrt
import time
from enlace_ble import Enlace, NOMBRE


def argumentos():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pwm', type=int, default=100, help='PWM seleccionado al iniciar')
    p.add_argument('--max', type=int, default=150, help='Limite permitido (0-255)')
    p.add_argument('--step', type=int, default=5, help='Incremento por tecla')
    p.add_argument('--address', default=None, help='Direccion BLE opcional')
    a = p.parse_args()
    if not 0 <= a.pwm <= a.max <= 255 or not 1 <= a.step <= 255:
        p.error('Se requiere 0 <= pwm <= max <= 255 y step entre 1 y 255')
    return a


async def main(a):
    enlace = Enlace(NOMBRE, a.address)
    pwm = a.pwm
    armado = False
    ultimo = 0.0

    async def cmd(texto, ack):
        await enlace.enviar(texto)
        await enlace.esperar(ack)

    def estado():
        print(f'PWM seleccionado: {pwm:3d}/255 ({100*pwm/255:.1f} %) | '
              f'Aplicado: {pwm if armado else 0} | '
              f'{"ARMADO" if armado else "DETENIDO"}', flush=True)

    try:
        await enlace.conectar()
        print('\nS = arrancar | X o ESPACIO = parar | + / - o flechas arriba/abajo = ajustar')
        print('0 = PWM cero (parada) | Q / ESC = salir | Ctrl+C = salir')
        print('La banda permanece detenida hasta pulsar S. Mantenga libre la zona de movimiento.')
        estado()
        while True:
            cambio = False
            # Procesar una tecla por vuelta para mantener el latido BLE.
            if msvcrt.kbhit():
                tecla = msvcrt.getwch().lower()
                if tecla in ('\x00', '\xe0'):
                    tecla = {'H': '+', 'P': '-'}.get(msvcrt.getwch(), '')
                if tecla in ('q', '\x1b', '\x03'):
                    break
                if tecla in ('x', ' ', '0'):
                    await cmd('STOP', 'OK STOP')
                    armado = False
                    if tecla == '0':
                        pwm = 0
                    estado()
                elif tecla == 's' and not armado:
                    await cmd('ARM', 'OK ARM')
                    armado = True
                    cambio = True
                elif tecla in ('+', '=', '-'):
                    nuevo = max(0, min(a.max, pwm + (a.step if tecla != '-' else -a.step)))
                    cambio = nuevo != pwm
                    pwm = nuevo
                    if cambio and not armado:
                        estado()
            ahora = time.monotonic()
            if armado and (cambio or ahora - ultimo >= 0.20):
                await cmd(f'PWM {pwm}', 'OK PWM')
                ultimo = time.monotonic()
                if cambio:
                    estado()
            # PING se conserva incluso estando detenido. Si hay un error, salir.
            for mensaje in await enlace.servicio():
                if mensaje.startswith('ERR'):
                    raise RuntimeError(mensaje)
            await asyncio.sleep(0.025)
    finally:
        await enlace.cerrar()  # Enlace envia STOP y desconecta; watchdog como respaldo.
        print('Prueba finalizada. Verifique que la banda este detenida.')


if __name__ == '__main__':
    try:
        asyncio.run(main(argumentos()))
    except KeyboardInterrupt:
        print('Prueba interrumpida por el usuario.')
    except Exception as e:
        print(f'Error: {e}')
        sys.exit(1)
