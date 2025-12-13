#include <Arduino.h>

// =========================
// Pines de salida paralela
// =========================

// Asignación de pines (usar números de GPIO reales en ESP32)
const int DATA_PINS[8] = {
  15, // A0 (LSB)
  2,  // A1
  4,  // A2
  16, // A3
  17, // A4
  5,  // A5
  18, // A6
  19  // A7 (MSB)
};

const int STROBE_PIN = 21;  // B1 - Strobe
const int AUTOFD_PIN = 22;  // B2 - Auto Feed
const int EXTRA_PIN  = 23;  // Libre (por ejemplo ACK o cualquier uso futuro)

// =========================
// Buffer y protocolo Serial
// =========================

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
const byte START_BYTE        = 0xAA;
const byte END_BYTE          = 0x55;
const byte CMD_STORE_DATA    = 0x01;
const byte CMD_READ_DATA     = 0x02;
const byte CMD_CLEAR_MEMORY  = 0x03;
const byte CMD_GET_STATUS    = 0x04;
const byte CMD_SEND_PARALLEL = 0x05;  // Nuevo comando para disparar el envío paralelo

// =========================
// Envío paralelo de N bytes
// =========================

void sendParallelBytes(const uint8_t *buffer, size_t length) {
  if (length == 0) {
    Serial.println("No hay datos para enviar en paralelo.");
    return;
  }

  Serial.print("Enviando ");
  Serial.print(length);
  Serial.println(" bytes por interfaz paralela...");

  // Reposo/estado inicial antes de transmitir: TODO en alto
  for (int i = 0; i < 8; i++) {
    digitalWrite(DATA_PINS[i], HIGH);
  }
  digitalWrite(STROBE_PIN, HIGH);
  digitalWrite(AUTOFD_PIN, HIGH);

  // 1) (Opcional) Inicio de comunicación con AUTO FEED
  // Si quisieras marcar inicio de frame tirando B2 a bajo, descomenta:
  // digitalWrite(AUTOFD_PIN, LOW);

  // 2) Tiempo de estabilización previo
  delayMicroseconds(136);  // redondeado

  // 3) Enviar todos los bytes del buffer
  for (size_t i = 0; i < length; i++) {
    uint8_t currentByte = buffer[i];

    // 3.1) Poner A0-A7 según el byte (A0 = LSB, A7 = MSB)
    // Durante este instante las líneas pueden quedar en bajo según el byte,
    // pero solo mientras dura el envío.
    for (int bitPos = 0; bitPos < 8; bitPos++) {
      uint8_t bitVal = (currentByte >> bitPos) & 0x01;
      digitalWrite(DATA_PINS[bitPos], bitVal ? HIGH : LOW);
    }

    // 3.2) Esperar para que el dato se estabilice en las líneas de datos
    delayMicroseconds(136);

    // 3.3) Pulso de STROBE: B1 a bajo
    digitalWrite(STROBE_PIN, LOW);

    // 3.4) Mantener STROBE en bajo
    delayMicroseconds(327);

    // 3.5) Subir STROBE a alto (fin del pulso)
    digitalWrite(STROBE_PIN, HIGH);

    // 3.6) Volver las líneas de datos a ALTO inmediatamente después
    // de que el receptor haya tenido tiempo de hacer latch con STROBE.
    for (int bitPos = 0; bitPos < 8; bitPos++) {
      digitalWrite(DATA_PINS[bitPos], HIGH);
    }

    // 3.7) Pequeño tiempo antes del siguiente byte
    delayMicroseconds(136);
  }

  // 4) Fin de transmisión: devolver líneas a reposo (todo alto)

  // A0-A7 vuelven a alto (ya están, pero se refuerza el estado)
  for (int bitPos = 0; bitPos < 8; bitPos++) {
    digitalWrite(DATA_PINS[bitPos], HIGH);
  }

  // AUTO FEED vuelve a alto (fin de comunicación, si lo hubieras usado)
  digitalWrite(AUTOFD_PIN, LOW);

  // STROBE también queda en alto
  digitalWrite(STROBE_PIN, HIGH);

  Serial.println("Envío paralelo completado. Bus en reposo (todas las líneas en alto).");
}

// =========================
// Lógica del protocolo
// =========================

void processProtocolCommand(byte command, byte* data, unsigned int length) {
  switch (command) {
    case CMD_STORE_DATA:
      if (length <= sizeof(receivedData)) {
        memcpy(receivedData, data, length);
        dataIndex = length;
        Serial.println("DATOS ALMACENADOS CORRECTAMENTE");
        Serial.print("Bytes recibidos: ");
        Serial.println(length);
        Serial.print("Total en memoria: ");
        Serial.print(dataIndex);
        Serial.println(" bytes");
        // El envío paralelo se hará cuando llegue CMD_SEND_PARALLEL.
      } else {
        Serial.print("ERROR: Buffer insuficiente. Requerido: ");
        Serial.print(length);
        Serial.print(", Disponible: ");
        Serial.println(sizeof(receivedData));
      }
      break;
      
    case CMD_READ_DATA:
      Serial.print("DATOS ALMACENADOS (");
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
      Serial.println("MEMORIA LIMPIADA CORRECTAMENTE");
      break;
      
    case CMD_GET_STATUS:
      Serial.println("ESTADO DEL SISTEMA:");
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

    case CMD_SEND_PARALLEL:
      Serial.println("COMANDO DE ENVÍO PARALELO RECIBIDO");
      Serial.print("Bytes en memoria: ");
      Serial.println(dataIndex);
      if (dataIndex > 0) {
        sendParallelBytes(receivedData, dataIndex);
      } else {
        Serial.println("No hay datos almacenados para enviar en paralelo.");
      }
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
      
      Serial.print("Longitud recibida: ");
      Serial.print(expectedLength);
      Serial.print(" | Buffer disponible: ");
      Serial.println(sizeof(receivedData));
      
      if (expectedLength == 0) {
        currentState = READING_CHECKSUM;
      } else if (expectedLength <= sizeof(receivedData)) {
        currentState = READING_DATA;
        dataReceived = 0;
      } else {
        Serial.print("ERROR: Longitud excesiva. Max: ");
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
          Serial.println("ERROR: Checksum incorrecto");
          Serial.print("  Esperado: ");
          Serial.print(calculatedChecksum, HEX);
          Serial.print(" | Recibido: ");
          Serial.println(receivedChecksum, HEX);
        }
      } else {
        Serial.println("ERROR: Fin de trama incorrecto");
      }
      resetProtocol();
      break;
  }
}

// =========================
// Setup y loop principal
// =========================

void setup() {
  Serial.begin(115200);
  
  // Configurar pines de datos
  for (int i = 0; i < 8; i++) {
    pinMode(DATA_PINS[i], OUTPUT);
    digitalWrite(DATA_PINS[i], HIGH); // Reposo: alto
  }
  // Pines de control
  pinMode(STROBE_PIN, OUTPUT);
  pinMode(AUTOFD_PIN, OUTPUT);
  pinMode(EXTRA_PIN, OUTPUT);  // Por si decides usarlo

  // Estados iniciales de control (reposo alto)
  digitalWrite(STROBE_PIN, HIGH);  // B1
  digitalWrite(AUTOFD_PIN, HIGH);  // B2
  digitalWrite(EXTRA_PIN, LOW);    // libre
  
  delay(3000);
  
  Serial.println();
  Serial.println("========================================");
  Serial.println("ESP32 - PROTOCOLO + SALIDA PARALELA");
  Serial.println("========================================");
  Serial.print("Tamaño buffer: ");
  Serial.println(sizeof(receivedData));
  Serial.print("Free Heap: ");
  Serial.println(ESP.getFreeHeap());
  Serial.println("Protocolo listo - Esperando paquetes...");
  Serial.println("CMD_STORE_DATA solo almacena.");
  Serial.println("Para enviar por interfaz paralela, enviar comando CMD_SEND_PARALLEL (0x05) con longitud 0.");
  Serial.println("Líneas A0-A7, B1 y B2 en reposo alto.");
  Serial.println("========================================");
  
  memset(receivedData, 0, sizeof(receivedData));
  dataIndex = 0;
  currentState = WAITING_START;
}

void loop() {
  if (Serial.available() > 0) {
    byte incomingByte = Serial.read();
    processIncomingByte(incomingByte);
  }
}
