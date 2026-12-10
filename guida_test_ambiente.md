# Guida al test dell'ambiente — Progetto Catena del Freddo

Questa guida verifica che l'ambiente locale funzioni correttamente:
1. **Docker Desktop** e il servizio **Mosquitto** (`coldchain-mosquitto`) avviati tramite `docker compose`.
2. **Broker MQTT** funzionante sulla porta `1883` con test `pub/sub` interno.
3. **Scheda ESP32** collegata alla rete Wi-Fi, connessa al broker e in grado di inviare/ricevere messaggi.

---

## Prerequisiti

* **Docker Desktop** installato e avviato (non in pausa).
* Cartella del progetto contenente il file `docker-compose.yml` (es. `<percorso-progetto>/progetto-catena-freddo`).
* **Arduino IDE** (o PlatformIO) con la libreria `PubSubClient` installata.
* PC ed ESP32 collegati alla **stessa rete Wi-Fi** (senza isolamento client o blocchi firewall sulla porta `1883`).

---

## 1. Avvio e verifica del container Mosquitto

Apri il terminale (PowerShell, CMD o Bash) e spostati nella cartella del progetto:

```bash
cd <percorso-progetto>/progetto-catena-freddo
docker compose up -d
docker compose ps
```

* **Verifica:** `coldchain-mosquitto` risulta `running` (`Up`) e la porta `1883` è esposta (`0.0.0.0:1883->1883/tcp`).
* In **Docker Desktop** (scheda **Containers**), il gruppo del progetto mostra `coldchain-mosquitto` attivo.

Per controllare i log di avvio:

```bash
docker compose logs --tail 20 mosquitto
```

---

## 2. Test locale del broker MQTT (pub/sub)

Apri **due finestre del terminale** per simulare un subscriber e un publisher direttamente sul container.

### Finestra 1 — Subscriber (in ascolto)

```bash
docker exec -it coldchain-mosquitto mosquitto_sub -h localhost -t "test/catena-freddo"
```

### Finestra 2 — Publisher (invio messaggio di test)

```bash
docker exec -it coldchain-mosquitto mosquitto_pub -h localhost -t "test/catena-freddo" -m "sensore1: -18.5C"
```

* **Verifica:** Nella **Finestra 1** compare immediatamente `sensore1: -18.5C`. Premi `Ctrl + C` per uscire dall'ascolto quando hai finito.

---

## 3. Test con ESP32

### 3.1 Ricava l'indirizzo IPv4 del PC host

Nel terminale esegui il comando adatto al tuo sistema operativo:

* **Windows (PowerShell/CMD):**
  ```powershell
  ipconfig
  ```
* **Linux / macOS:**
  ```bash
  ip a
  # oppure: ifconfig
  ```

Annota l'**Indirizzo IPv4** della scheda di rete attiva (es. `Wi-Fi` o `Ethernet`, come `192.168.x.x` o `10.x.x.x`). Non usare `localhost` (`127.0.0.1`) né gli IP di interfacce virtuali (es. VMware, VirtualBox o WSL).

### 3.2 Controlla il Firewall (se necessario)

Se l'ESP32 non riesce a raggiungere la porta `1883` (`rc=-2` in `PubSubClient`), consenti il traffico TCP in ingresso sulla porta `1883`:

* **Windows (PowerShell eseguita come Amministratore):**
  ```powershell
  New-NetFirewallRule -DisplayName "Mosquitto MQTT 1883" -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow
  ```

### 3.3 Configura e carica lo sketch sull'ESP32

Copia `provarete/secrets.h.example` in `provarete/secrets.h` (escluso da git) e imposta:
* `WIFI_SSID` e `WIFI_PASSWORD` della rete Wi-Fi.
* `MQTT_HOST` con l'**IPv4 del PC host** (es. `"<IP_DEL_TUO_PC>"`) e `MQTT_PORT` a `1883`.

Nello sketch restano solo i topic:
* Topic di pubblicazione (es. `catena-freddo/cella1/temperatura`) e topic di sottoscrizione (es. `test/catena-freddo`).

Carica il codice sulla scheda e apri il **Monitor seriale** a `115200` baud.

* **Verifica:**
  * Nel Monitor seriale compare `Wi-Fi connesso!` e `Mosquitto... connesso!`.
  * Nei log di `coldchain-mosquitto` compare `New connection from <IP_ESP32>:... on port 1883`.

### 3.4 Verifica end-to-end (ESP32 -> Mosquitto -> Subscriber)

Nel terminale mettiti in ascolto sui topic della catena del freddo:

```bash
docker exec -it coldchain-mosquitto mosquitto_sub -h localhost -t "catena-freddo/#"
```

* **Verifica:** Arrivano regolarmente i messaggi inviati dall'ESP32 (es. `{"cella":"cella1","temp":-18.5}`).

---

## 4. Spegnimento dell'ambiente

Quando vuoi fermare e rimuovere i container e la rete del progetto:

```bash
cd <percorso-progetto>/progetto-catena-freddo
docker compose down
```

* **Verifica:** `docker compose ps` non mostra più `coldchain-mosquitto` attivo.