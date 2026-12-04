"""Escaneo BLE y prueba STOP/PING opcional, sin arrancar motor ni desviar servo."""
import argparse
import asyncio
from bleak import BleakScanner
from enlace_ble import Enlace, NOMBRE, SVC

async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--connect', action='store_true')
    parser.add_argument('--address')
    args = parser.parse_args()
    print('Escaneando dispositivos BLE durante 15 segundos...')
    resultados = await BleakScanner.discover(timeout=15, return_adv=True)
    if not resultados:
        print('No se detectaron dispositivos BLE. Comprueba Bluetooth y su controlador.')
    for d, adv in resultados.values():
        nombre = adv.local_name or d.name or '(sin nombre)'
        servicio = SVC.lower() in [x.lower() for x in adv.service_uuids]
        marca = ' [servicio UART compatible; verifica la MAC]' if servicio else ''
        print(f'{d.address} | {nombre} | RSSI {adv.rssi} dBm{marca}')
    if args.connect:
        enlace = Enlace(direccion=args.address)
        try:
            await enlace.conectar()
            print('PRUEBA OK: conexion, STOP y PING/PONG confirmados.')
        finally:
            await enlace.cerrar()

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception as error:
        print(f'ERROR {type(error).__name__}: {error}')
        raise SystemExit(1)
