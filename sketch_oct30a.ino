#include <Arduino.h>

// Buffer para almacenar datos recibidos - AUMENTADO Y VERIFICADO
byte receivedData[1024];
int dataIndex = 0;

// Variables para el protocolo
enum ProtocolState {
  WAITING_START,
  READING_COMMAND,
  READING_LENGTH_HIGH,
  READING_LENGTH_LOW,
  READING_DATA,
  READING_CHECKSUM,
  READING_END
};

ProtocolState currentState = WAITING_START;
byte currentCommand = 0;
unsigned int expectedLength = 0;
unsigned int dataReceived = 0;
byte calculatedChecksum = 0;
byte receivedChecksum = 0;

// Constantes del protocolo
const byte START_BYTE = 0xAA;
const byte END_BYTE = 0x55;
const byte CMD_STORE_DATA = 0x01;
const byte CMD_READ_DATA = 0x02;
const byte CMD_CLEAR_MEMORY = 0x03;
const byte CMD_GET_STATUS = 0x04;

void setup() {
  Serial.begin(115200);
  
  // Espera más tiempo para inicialización
  delay(3000);
  
  Serial.println();
  Serial.println("========================================");
  Serial.println("🚀 ESP32 - PROTOCOLO CORREGIDO");
  Serial.println("========================================");
  Serial.println("Configuración verificada:");
  Serial.print("Tamaño buffer: ");
  Serial.println(sizeof(receivedData));
  Serial.print("Free Heap: ");
  Serial.println(ESP.getFreeHeap());
  Serial.println("Protocolo listo - Esperando paquetes...");
  Serial.println("========================================");
  
  memset(receivedData, 0, sizeof(receivedData));
  dataIndex = 0;
  currentState = WAITING_START;
}

void processProtocolCommand(byte command, byte* data, unsigned int length) {
  switch (command) {
    case CMD_STORE_DATA:
      if (length <= sizeof(receivedData)) {
        memcpy(receivedData, data, length);
        dataIndex = length;
        Serial.println("✅ DATOS ALMACENADOS CORRECTAMENTE");
        Serial.print("📦 Bytes recibidos: ");
        Serial.println(length);
        Serial.print("💾 Total en memoria: ");
        Serial.print(dataIndex);
        Serial.println(" bytes");
      } else {
        Serial.print("❌ ERROR: Buffer insuficiente. Requerido: ");
        Serial.print(length);
        Serial.print(", Disponible: ");
        Serial.println(sizeof(receivedData));
      }
      break;
      
    case CMD_READ_DATA:
      Serial.print("📖 DATOS ALMACENADOS (");
      Serial.print(dataIndex);
      Serial.print(" bytes): ");
      for (int i = 0; i < dataIndex; i++) {
        if (receivedData[i] < 16) Serial.print("0");
        Serial.print(receivedData[i], HEX);
        Serial.print(" ");
      }
      Serial.println();
      break;
      
    case CMD_CLEAR_MEMORY:
      memset(receivedData, 0, sizeof(receivedData));
      dataIndex = 0;
      Serial.println("🗑️ MEMORIA LIMPIADA CORRECTAMENTE");
      break;
      
    case CMD_GET_STATUS:
      Serial.println("📊 ESTADO DEL SISTEMA:");
      Serial.print("  • Bytes almacenados: ");
      Serial.println(dataIndex);
      Serial.print("  • Memoria libre: ");
      Serial.print(ESP.getFreeHeap());
      Serial.println(" bytes");
      Serial.print("  • Tamaño buffer: ");
      Serial.print(sizeof(receivedData));
      Serial.println(" bytes");
      Serial.print("  • Chip: ");
      Serial.println(ESP.getChipModel());
      break;
  }
}

void resetProtocol() {
  currentState = WAITING_START;
  expectedLength = 0;
  dataReceived = 0;
  calculatedChecksum = 0;
}

void processIncomingByte(byte incomingByte) {
  switch (currentState) {
    case WAITING_START:
      if (incomingByte == START_BYTE) {
        currentState = READING_COMMAND;
        calculatedChecksum = 0;
      }
      break;
      
    case READING_COMMAND:
      currentCommand = incomingByte;
      calculatedChecksum ^= incomingByte;
      currentState = READING_LENGTH_HIGH;
      break;
      
    case READING_LENGTH_HIGH:
      expectedLength = incomingByte << 8;
      calculatedChecksum ^= incomingByte;
      currentState = READING_LENGTH_LOW;
      break;
      
    case READING_LENGTH_LOW:
      expectedLength |= incomingByte;
      calculatedChecksum ^= incomingByte;
      
      // DEBUG: Mostrar información de longitud
      Serial.print("🔍 Longitud recibida: ");
      Serial.print(expectedLength);
      Serial.print(" | Buffer disponible: ");
      Serial.println(sizeof(receivedData));
      
      if (expectedLength == 0) {
        currentState = READING_CHECKSUM;
      } else if (expectedLength <= sizeof(receivedData)) {
        currentState = READING_DATA;
        dataReceived = 0;
      } else {
        Serial.print("❌ ERROR: Longitud excesiva. Max: ");
        Serial.println(sizeof(receivedData));
        resetProtocol();
      }
      break;
      
    case READING_DATA:
      if (dataReceived < sizeof(receivedData)) {
        receivedData[dataReceived] = incomingByte;
        calculatedChecksum ^= incomingByte;
        dataReceived++;
      }
      
      if (dataReceived >= expectedLength) {
        currentState = READING_CHECKSUM;
      }
      break;
      
    case READING_CHECKSUM:
      receivedChecksum = incomingByte;
      currentState = READING_END;
      break;
      
    case READING_END:
      if (incomingByte == END_BYTE) {
        if (calculatedChecksum == receivedChecksum) {
          processProtocolCommand(currentCommand, receivedData, expectedLength);
        } else {
          Serial.println("❌ ERROR: Checksum incorrecto");
          Serial.print("  Esperado: ");
          Serial.print(calculatedChecksum, HEX);
          Serial.print(" | Recibido: ");
          Serial.println(receivedChecksum, HEX);
        }
      } else {
        Serial.println("❌ ERROR: Fin de trama incorrecto");
      }
      resetProtocol();
      break;
  }
}

void loop() {
  if (Serial.available() > 0) {
    byte incomingByte = Serial.read();
    processIncomingByte(incomingByte);
  }
}