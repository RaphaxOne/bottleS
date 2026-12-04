// Arduino-ESP32 3.x (API BLE clasica, p.ej. 3.3.x), ESP32-S3
#include <Arduino.h>
#include <BLEDevice.h>
#include <BLEAdvertising.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLE2902.h>
#include <atomic>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

constexpr uint8_t ENA=9, IN1=10, IN2=11, SERVO=12;
// Si no funciona el RGB, revisar el pin de la placa (algunas usan 38).
#ifndef INSPECTOR_RGB_PIN
#ifdef RGB_BUILTIN
#define INSPECTOR_RGB_PIN RGB_BUILTIN
#else
#define INSPECTOR_RGB_PIN 48
#endif
#endif
constexpr uint8_t BRILLO=40, MOTOR_PWM=150;
constexpr bool INVERTIR_MOTOR=false;
constexpr int ANGULO_NORMAL=180, ANGULO_RECHAZO=115;
// MG995: rango nominal; ajustar tras comprobar el recorrido fisico.
constexpr uint32_t SERVO_MIN_US=600, SERVO_MAX_US=2400;
constexpr uint32_t TIEMPO_SERVO_MS=850, WATCHDOG_MS=3500, MAX_DELAY_MS=30000;
constexpr uint32_t PWM_TIMEOUT_MS=1200;
constexpr uint32_t AZUL_FIJO_MS=3000, PARPADEO_MS=400, COLOR_MS=1500;
constexpr uint8_t CAP=12;
const char* NOMBRE="Inspector-Botellas";
const char* SVC="6e400001-b5a3-f393-e0a9-e50e24dcca9e";
const char* RX_UUID="6e400002-b5a3-f393-e0a9-e50e24dcca9e";
const char* TX_UUID="6e400003-b5a3-f393-e0a9-e50e24dcca9e";
BLECharacteristic* tx=nullptr;
std::atomic<bool> conectado{false}, saturado{false};
std::atomic<uint32_t> epoca{0};
struct Comando { uint32_t ep; char texto[24]; };
QueueHandle_t recibidos=nullptr;
uint32_t epLocal=0, desdeConexion=0, desdeColor=0;
bool enlaceLocal=false, marcha=false, desviado=false, listo=false, motorPWM=false, servoPWM=false;
uint32_t cola[CAP], ultimoMensaje=0, finServo=0;
uint32_t tiempoServoMs=TIEMPO_SERVO_MS;
bool modoPID=false, calibrando=false;
uint32_t ultimoPWM=0;
uint8_t pwmActual=0;
uint8_t cantidad=0, colorBotella=0; // 0 apagado, 1 verde, 2 rojo

bool vencido(uint32_t ahora,uint32_t objetivo){return (int32_t)(ahora-objetivo)>=0;}
void rgb(uint8_t r,uint8_t g,uint8_t b){
  static int anterior=-1; int actual=((int)r<<16)|((int)g<<8)|b;
  if(actual!=anterior){rgbLedWrite(INSPECTOR_RGB_PIN,r,g,b);anterior=actual;}
}
void actualizarRGB(uint32_t ahora){
  if(!enlaceLocal){rgb(0,0,((ahora/PARPADEO_MS)%2==0)?BRILLO:0);return;}
  if(ahora-desdeConexion<AZUL_FIJO_MS){rgb(0,0,BRILLO);return;}
  if(ahora-desdeColor>=COLOR_MS)colorBotella=0;
  rgb(colorBotella==2?BRILLO:0,colorBotella==1?BRILLO:0,0);
}
void mostrar(uint8_t c){colorBotella=c;desdeColor=millis();}
void responder(const char* s){
  Serial.println(s);
  if(tx && conectado.load()){tx->setValue(s);tx->notify();}
}
void servoAngulo(int a){
  if(!servoPWM)return;
  a=constrain(a,0,180);
  uint32_t us=SERVO_MIN_US+((uint32_t)a*(SERVO_MAX_US-SERVO_MIN_US)+90)/180;
  ledcWrite(SERVO,(us*16384UL+10000)/20000UL);
}
void parar(){
  if(motorPWM)ledcWrite(ENA,0);else digitalWrite(ENA,LOW);
  digitalWrite(IN1,LOW);digitalWrite(IN2,LOW);
  marcha=false;modoPID=false;calibrando=false;pwmActual=0;cantidad=0;desviado=false;servoAngulo(ANGULO_NORMAL);colorBotella=0;
}
void aplicarPWM(uint8_t pwm){
  if(pwm==0){
    // Parada por rueda libre, sin invertir el motor ni accionar el servo.
    ledcWrite(ENA,0);digitalWrite(IN1,LOW);digitalWrite(IN2,LOW);
  } else {
    digitalWrite(IN1,INVERTIR_MOTOR?LOW:HIGH);digitalWrite(IN2,INVERTIR_MOTOR?HIGH:LOW);
    ledcWrite(ENA,pwm);
  }
  pwmActual=pwm;
}
void arrancar(){modoPID=false;marcha=true;aplicarPWM(MOTOR_PWM);}

void desviar(uint32_t ahora){servoAngulo(ANGULO_RECHAZO);desviado=true;finServo=ahora+tiempoServoMs;}
class Eventos : public BLEServerCallbacks {
  void onConnect(BLEServer*) override {conectado.store(true);epoca.fetch_add(1);}
  void onDisconnect(BLEServer*) override {conectado.store(false);epoca.fetch_add(1);}
};
class Entrada : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic* c) override {
    auto v=c->getValue(); Comando cmd{};cmd.ep=epoca.load();
    if(!conectado.load())return;
    if(v.length()==0 || v.length()>=sizeof(cmd.texto)){saturado.store(true);return;}
    memcpy(cmd.texto,v.c_str(),v.length());
    if(xQueueSend(recibidos,&cmd,0)!=pdTRUE)saturado.store(true);
  }
};
void procesar(const char* s){
  if(!listo){responder("ERR PWM");return;}
  if(strcmp(s,"PING")==0){ultimoMensaje=millis();responder("PONG");return;}
  if(strcmp(s,"STOP")==0){parar();responder("OK STOP");return;}
  // Calibracion manual: nunca habilita el motor.
  if(strncmp(s,"SERVO ",6)==0){
    if(marcha||desviado){responder("ERR SERVO_BUSY");return;}
    const char* p=s+6;char* end=nullptr;
    if(*p<'0'||*p>'9'){responder("ERR SERVO_VALUE");return;}
    unsigned long a=strtoul(p,&end,10);
    if(*end!='\0'||a>180){responder("ERR SERVO_VALUE");return;}
    aplicarPWM(0);cantidad=0;calibrando=true;ultimoMensaje=millis();
    servoAngulo((int)a);responder("OK SERVO");return;
  }
  if(calibrando){responder("ERR CAL_STOP_FIRST");return;}
  // Duracion de rechazo configurable, solamente con motor desarmado.
  if(strncmp(s,"HOLD ",5)==0){
    if(marcha||desviado){responder("ERR HOLD_BUSY");return;}
    const char* p=s+5; char* end=nullptr;
    if(*p<'0'||*p>'9'){responder("ERR HOLD_VALUE");return;}
    unsigned long ms=strtoul(p,&end,10);
    if(*end!='\0'||ms<100||ms>30000){responder("ERR HOLD_VALUE");return;}
    tiempoServoMs=(uint32_t)ms;responder("OK HOLD");return;
  }
  if(strcmp(s,"ARM")==0){
    if(marcha||desviado){responder("ERR ARM_BUSY");return;}
    if(millis()-desdeConexion<AZUL_FIJO_MS){responder("ERR WAIT_BLUE");return;}
    ultimoMensaje=ultimoPWM=millis();modoPID=true;marcha=true;aplicarPWM(0);
    responder("OK ARM");return;
  }
  if(strncmp(s,"PWM ",4)==0){
    if(!marcha||!modoPID){responder("ERR NOT_ARMED");return;}
    const char* p=s+4; char* end=nullptr;
    if(*p<'0'||*p>'9'){parar();responder("ERR PWM_VALUE");return;}
    unsigned long v=strtoul(p,&end,10);
    if(*end!='\0'||v>255){parar();responder("ERR PWM_VALUE");return;}
    ultimoPWM=ultimoMensaje=millis();aplicarPWM((uint8_t)v);
    responder("OK PWM");return;
  }
  if(strcmp(s,"BAD")==0){
    if(!marcha){responder("ERR STOPPED");return;}
    mostrar(2);responder("OK BAD");return;
  }
  if(strcmp(s,"START")==0){
    if(desviado||modoPID){responder("ERR SERVO_BUSY");return;}
    if(millis()-desdeConexion<AZUL_FIJO_MS){responder("ERR WAIT_BLUE");return;}
    ultimoMensaje=millis();arrancar();responder("OK START");return;
  }
  if(strcmp(s,"ACCEPT")==0){
    if(!marcha){responder("ERR STOPPED");return;}
    mostrar(1);responder("OK ACCEPT");return;
  }
  if(strcmp(s,"TEST")==0){
    if(marcha||desviado){responder("ERR TEST_BUSY");return;}
    mostrar(2);desviar(millis());responder("OK TEST");return;
  }
  if(strncmp(s,"REJECT ",7)==0){
    char* end=nullptr;const char* p=s+7;
    if(*p<'0'||*p>'9'){parar();responder("ERR DELAY");return;}
    unsigned long d=strtoul(p,&end,10);
    if(*end!='\0'||d>MAX_DELAY_MS){parar();responder("ERR DELAY");return;}
    if(!marcha){responder("ERR STOPPED");return;}
    if(cantidad>=CAP){parar();responder("ERR QUEUE_FULL");return;}
    cola[cantidad++]=millis()+(uint32_t)d;
    mostrar(2);responder("OK REJECT");return;
  }
  parar();responder("ERR COMMAND");
}
void setup(){
  pinMode(ENA,OUTPUT);digitalWrite(ENA,LOW);
  pinMode(IN1,OUTPUT);pinMode(IN2,OUTPUT);digitalWrite(IN1,LOW);digitalWrite(IN2,LOW);
  Serial.begin(115200);
  motorPWM=ledcAttachChannel(ENA,1000,8,0);
  servoPWM=ledcAttachChannel(SERVO,50,14,2);
  listo=motorPWM&&servoPWM;parar();rgb(0,0,BRILLO);
  recibidos=xQueueCreate(16,sizeof(Comando));
  if(!recibidos){Serial.println("ERR QUEUE");return;}
  Serial.println("Iniciando Bluetooth BLE...");
  BLEDevice::init(NOMBRE);
  BLEServer* servidor=BLEDevice::createServer();servidor->setCallbacks(new Eventos());
  BLEService* svc=servidor->createService(SVC);
  tx=svc->createCharacteristic(TX_UUID,BLECharacteristic::PROPERTY_NOTIFY);
  tx->addDescriptor(new BLE2902());
  auto* rx=svc->createCharacteristic(RX_UUID,BLECharacteristic::PROPERTY_WRITE);
  rx->setCallbacks(new Entrada());svc->start();
  auto* adv=BLEDevice::getAdvertising();
  // Anuncio primario: nombre completo + flags (23 bytes).
  // Respuesta de escaneo: UUID de 128 bits (18 bytes).
  BLEAdvertisementData anuncio, respuesta;
  anuncio.setFlags(0x06);
  anuncio.setName(NOMBRE);
  respuesta.setCompleteServices(BLEUUID(SVC));
  adv->setScanResponse(true);
  bool anuncioOK=adv->setAdvertisementData(anuncio);
  bool respuestaOK=adv->setScanResponseData(respuesta);
  delay(100);
  bool inicioOK=adv->start();
  Serial.printf("BLE anuncio=%d respuesta=%d inicio=%d\n", anuncioOK, respuestaOK, inicioOK);
  Serial.printf("BLE MAC: %s\n", BLEDevice::getAddress().toString().c_str());
  Serial.println(inicioOK?"Esperando BLE: Inspector-Botellas":"ERROR: no se pudo iniciar BLE");
}
void loop(){
  uint32_t ahora=millis(), ep=epoca.load();
  if(ep!=epLocal){
    parar();epLocal=ep;enlaceLocal=conectado.load();desdeConexion=ahora;ultimoMensaje=ahora;
    if(enlaceLocal) Serial.println("BLE conectado");
    else if(recibidos){
      Serial.println("BLE desconectado; reiniciando anuncio");
      BLEDevice::startAdvertising();
    }
  }
  if(saturado.exchange(false)){parar();responder("ERR RX_QUEUE");}
  Comando cmd;
  while(recibidos && xQueueReceive(recibidos,&cmd,0)==pdTRUE){
    if(enlaceLocal&&conectado.load()&&cmd.ep==epLocal&&epoca.load()==epLocal)procesar(cmd.texto);
  }
  ahora=millis();
  if(!conectado.load()&&(marcha||desviado||calibrando))parar();
  if(marcha&&modoPID&&ahora-ultimoPWM>PWM_TIMEOUT_MS){parar();responder("ERR PWM_TIMEOUT");}
  if((marcha||calibrando)&&ahora-ultimoMensaje>WATCHDOG_MS){parar();responder("ERR WATCHDOG");}
  if(desviado&&vencido(ahora,finServo)){servoAngulo(ANGULO_NORMAL);desviado=false;responder("SERVO NORMAL");}
  if(marcha){
    for(uint8_t i=0;i<cantidad;){
      if(vencido(ahora,cola[i])){desviar(ahora);responder("SERVO RECHAZO");for(uint8_t j=i+1;j<cantidad;j++)cola[j-1]=cola[j];cantidad--;}
      else i++;
    }
  }
  actualizarRGB(ahora);delay(2);
}
