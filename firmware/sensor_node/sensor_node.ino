// Nodo sensore v0: legge il DS18B20 e pubblica la temperatura su MQTT ogni 5 s.
// Nessuna sicurezza (v0): niente firma, niente TLS. Vedi PIANO_V0.md.
//
// Librerie (Arduino IDE > Gestione librerie):
//   - PubSubClient (Nick O'Leary)
//   - OneWire
//   - DallasTemperature (Miles Burton)
//
// Collegamenti DS18B20: VDD -> 3V3, GND -> GND, DAT -> GPIO 4, resistenza 4.7 kOhm tra DAT e 3V3.

#include <WiFi.h>
#include <PubSubClient.h>
#include <OneWire.h>
#include <DallasTemperature.h>

#include "secrets.h"  // WIFI_SSID, WIFI_PASSWORD, MQTT_HOST, MQTT_PORT, NODE_ID

// ---- Configurazione ----
const int ONE_WIRE_PIN = 4;
const unsigned long PUBLISH_INTERVAL_MS = 5000;
const unsigned long WIFI_RETRY_MS = 5000;
const unsigned long MQTT_RETRY_MS = 3000;

// Topic: coldchain/<node_id>/measure
const char TOPIC[] = "coldchain/" NODE_ID "/measure";

// ---- Oggetti globali ----
OneWire oneWire(ONE_WIRE_PIN);
DallasTemperature sensors(&oneWire);
WiFiClient espClient;
PubSubClient client(espClient);

unsigned long lastPublish = 0;
unsigned long lastWifiAttempt = 0;
unsigned long lastMqttAttempt = 0;
bool wifiWasConnected = false;

// ---- Wi-Fi ----
// Non blocca: se la rete non c'è, riprova ogni WIFI_RETRY_MS e intanto il loop continua.
bool ensureWiFi() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiWasConnected) {
      wifiWasConnected = true;
      Serial.print("Wi-Fi connesso, IP: ");
      Serial.println(WiFi.localIP());
    }
    return true;
  }

  if (wifiWasConnected) {
    wifiWasConnected = false;
    Serial.println("Wi-Fi perso");
  }

  unsigned long now = millis();
  if (lastWifiAttempt == 0 || now - lastWifiAttempt >= WIFI_RETRY_MS) {
    lastWifiAttempt = now;
    Serial.print("Connessione al Wi-Fi ");
    Serial.print(WIFI_SSID);
    Serial.println("...");
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  }
  return false;
}

// ---- MQTT ----
// Un tentativo ogni MQTT_RETRY_MS, senza cicli while che bloccano il loop.
bool ensureMqtt() {
  if (client.connected()) {
    return true;
  }

  unsigned long now = millis();
  if (lastMqttAttempt != 0 && now - lastMqttAttempt < MQTT_RETRY_MS) {
    return false;
  }
  lastMqttAttempt = now;

  Serial.print("Connessione al broker ");
  Serial.print(MQTT_HOST);
  Serial.print(":");
  Serial.print(MQTT_PORT);
  Serial.print("...");

  // Client id = NODE_ID: ogni nodo ha il suo, così due schede non si scollegano a vicenda.
  if (client.connect(NODE_ID)) {
    Serial.println(" connesso");
    return true;
  }

  Serial.print(" fallita, rc=");
  Serial.println(client.state());
  return false;
}

// ---- Lettura e pubblicazione ----
void readAndPublish() {
  sensors.requestTemperatures();  // blocca circa 750 ms a 12 bit
  float t = sensors.getTempCByIndex(0);

  if (t == DEVICE_DISCONNECTED_C) {
    Serial.println("Sensore non rilevato: misura NON pubblicata");
    return;
  }

  char payload[128];
  int n = snprintf(payload, sizeof(payload),
                   "{\"v\":0,\"node\":\"%s\",\"temp\":%.2f}", NODE_ID, t);
  if (n < 0 || n >= (int)sizeof(payload)) {
    Serial.println("Payload troncato: misura NON pubblicata");
    return;
  }

  // QoS 0, retain = false
  if (client.publish(TOPIC, payload, false)) {
    Serial.print("Pubblicato su ");
    Serial.print(TOPIC);
    Serial.print(": ");
    Serial.println(payload);
  } else {
    Serial.println("Publish fallito");
  }
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.print("Avvio nodo ");
  Serial.println(NODE_ID);

  sensors.begin();
  if (sensors.getDeviceCount() == 0) {
    Serial.println("Attenzione: nessun DS18B20 trovato all'avvio");
  }

  WiFi.mode(WIFI_STA);
  client.setServer(MQTT_HOST, MQTT_PORT);
  client.setBufferSize(512);  // in v1 il messaggio firmato supera i 256 byte di default
}

void loop() {
  if (!ensureWiFi()) {
    return;
  }
  if (!ensureMqtt()) {
    return;
  }
  client.loop();

  unsigned long now = millis();
  if (lastPublish == 0 || now - lastPublish >= PUBLISH_INTERVAL_MS) {
    lastPublish = now;
    readAndPublish();
  }
}
