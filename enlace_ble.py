"""Transporte BLE, sin puerto COM. Una sola sesion asyncio."""
import asyncio
import time
from collections import deque
from bleak import BleakClient, BleakScanner

NOMBRE = 'Inspector-Botellas'
SVC = '6e400001-b5a3-f393-e0a9-e50e24dcca9e'
RX = '6e400002-b5a3-f393-e0a9-e50e24dcca9e'
TX = '6e400003-b5a3-f393-e0a9-e50e24dcca9e'

class Enlace:
    def __init__(self, nombre=NOMBRE, direccion=None):
        self.nombre, self.direccion = nombre, direccion
        self.cliente = None
        self.mensajes = deque()
        self.ultimo_ping = 0.0
        self.ultimo_pong = time.monotonic()

    def _notificacion(self, _, datos):
        m = bytes(datos).decode('ascii', errors='replace').strip()
        if m == 'PONG':
            self.ultimo_pong = time.monotonic()
        elif m != 'OK PWM':
            print('[ESP32]', m)
        self.mensajes.append(m)

    async def conectar(self):
        print('Buscando ESP32 por BLE:', self.direccion or self.nombre)
        if self.direccion:
            dispositivo = await BleakScanner.find_device_by_address(self.direccion, timeout=25)
        else:
            dispositivo = await BleakScanner.find_device_by_filter(
                lambda d, adv: self.nombre.casefold() in {
                    (adv.local_name or "").casefold(), (d.name or "").casefold()
                }, timeout=25)
        if dispositivo is None:
            raise RuntimeError('ESP32 no encontrada. Ejecuta python diagnostico_ble.py y prueba --address con la MAC de tu ESP32.')
        self.cliente = BleakClient(dispositivo, timeout=15)
        try:
            await self.cliente.connect()
            await self.cliente.start_notify(TX, self._notificacion)
            await self.enviar('STOP')
            await self.esperar('OK STOP')
            # Respetar los 3 segundos de azul fijo antes de habilitar el inicio.
            await asyncio.sleep(3.1)
            await self.enviar('PING')
            await self.esperar('PONG')
            self.ultimo_ping = time.monotonic()
            print('BLE conectado. Banda detenida.')
        except BaseException:
            await self.cerrar()
            raise

    async def enviar(self, comando):
        if not self.cliente or not self.cliente.is_connected:
            raise RuntimeError('Bluetooth desconectado')
        await asyncio.wait_for(self.cliente.write_gatt_char(RX, comando.encode('ascii'), response=True), timeout=2)

    def leer(self):
        m = list(self.mensajes)
        self.mensajes.clear()
        return m

    async def esperar(self, respuesta, segundos=2):
        limite = time.monotonic()+segundos
        while time.monotonic()<limite:
            while self.mensajes:
                m = self.mensajes.popleft()
                if m.startswith('ERR'):
                    raise RuntimeError(m)
                if m == respuesta:
                    return
            await asyncio.sleep(0.03)
        raise RuntimeError('Sin confirmacion: '+respuesta)

    async def servicio(self):
        if not self.cliente or not self.cliente.is_connected:
            raise RuntimeError('Bluetooth desconectado')
        ahora = time.monotonic()
        if ahora-self.ultimo_pong>3.5:
            raise RuntimeError('ESP32 sin respuesta PONG')
        if ahora-self.ultimo_ping>=0.4:
            await self.enviar('PING')
            self.ultimo_ping = ahora
        await asyncio.sleep(0)  # permite despachar notificaciones BLE
        return self.leer()

    async def cerrar(self):
        if self.cliente and self.cliente.is_connected:
            try:
                await self.enviar('STOP')
            except Exception as e:
                print('STOP no confirmado; actua watchdog de ESP32:', e)
            finally:
                await self.cliente.disconnect()
