#include <OneWire.h>
#include <DallasTemperature.h>

// Il filo DAT è collegato al GPIO 4
const int oneWireBus = 4;     

OneWire oneWire(oneWireBus);
DallasTemperature sensors(&oneWire);

void setup() {
  Serial.begin(115200);
  sensors.begin();
  Serial.println("Avvio lettura DS18B20...");
}

void loop() {
  sensors.requestTemperatures(); 
  float temperatureC = sensors.getTempCByIndex(0);

  if (temperatureC == DEVICE_DISCONNECTED_C) {
    Serial.println("Errore: Sensore non rilevato! Controlla i collegamenti.");
  } else {
    Serial.print("Temperatura: ");
    Serial.print(temperatureC);
    Serial.println(" °C");
  }
  
  delay(2000); // Legge ogni 2 secondi
}