#include <WiFi.h>
#include <PubSubClient.h>

// 1-2. Credenziali Wi-Fi e indirizzo del broker: stanno in secrets.h (escluso da git).
//      Copiare secrets.h.example in secrets.h e compilarlo.
#include "secrets.h"

const char* ssid = WIFI_SSID;
const char* password = WIFI_PASSWORD;
const char* mqtt_server = MQTT_HOST;
const int mqtt_port = MQTT_PORT;

// 3. Topic MQTT
const char* topic_pub = "catena-freddo/cella1/temperatura";
const char* topic_sub = "test/catena-freddo";

WiFiClient espClient;
PubSubClient client(espClient);

unsigned long lastMsg = 0;

void callback(char* topic, byte* payload, unsigned int length) {
  String msg = "";
  for (unsigned int i = 0; i < length; i++) {
    msg += (char)payload[i];
  }
  Serial.print("Messaggio ricevuto su [");
  Serial.print(topic);
  Serial.print("]: ");
  Serial.println(msg);
}

void setupWiFi() {
  delay(10);
  Serial.print("Connessione al Wi-Fi: ");
  Serial.println(ssid);

  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid, password);

  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }

  Serial.println("\nWi-Fi connesso! IP ESP32: ");
  Serial.println(WiFi.localIP());
}

void reconnectMQTT() {
  while (!client.connected()) {
    Serial.print("Connessione a Mosquitto...");
    String clientId = "ESP32-ColdChain-" + String(random(0xffff), HEX);

    if (client.connect(clientId.c_str())) {
      Serial.println(" connesso!");
      client.subscribe(topic_sub);
      Serial.print("In ascolto su: ");
      Serial.println(topic_sub);
    } else {
      Serial.print(" fallita, rc=");
      Serial.print(client.state());
      Serial.println(" - riprovo tra 3 secondi");
      delay(3000);
    }
  }
}

void setup() {
  Serial.begin(115200);
  setupWiFi();
  client.setServer(mqtt_server, mqtt_port);
  client.setCallback(callback);
}

void loop() {
  if (!client.connected()) {
    reconnectMQTT();
  }
  client.loop();

  unsigned long now = millis();
  if (now - lastMsg > 5000) {
    lastMsg = now;
    String payload = "{\"cella\":\"cella1\",\"temp\":-18.5}";
    client.publish(topic_pub, payload.c_str());
    Serial.print("Pubblicato su ");
    Serial.print(topic_pub);
    Serial.print(": ");
    Serial.println(payload);
  }
}