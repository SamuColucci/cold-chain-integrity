# Piano v0: pipeline base, senza sicurezza

**Obiettivo:** ESP32 (e nodi simulati) → Mosquitto → gateway Python → SQLite, funzionante da capo a fondo.
Nessuna difesa: alla fine della v0 **FDI e replay devono riuscire**. È il "prima" della demo.

Divisione: proposta 2 di `DIVISIONE_LAVORO.md`. A = firmware + attacchi, B = gateway + storage + nodi simulati.

---

## 1. Decisioni comuni (da fissare prima di scrivere codice)

| Cosa | Scelta v0 |
|---|---|
| Topic | `coldchain/<node_id>/measure` |
| `node_id` | ESP32: `esp32-01`, `esp32-02` (uno a testa, stesso firmware, cambia solo `NODE_ID` in `secrets.h`); nodi simulati: `sim-01`, `sim-02`, ... |
| Payload | `{"v":0,"node":"esp32-01","temp":-18.50}`: una riga, senza spazi, `temp` con 2 decimali fissi |
| Intervallo di pubblicazione | 5 s (ESP32 e simulati) |
| Sensore scollegato | l'ESP32 **non pubblica** e lo scrive sul seriale (niente `-127.00` nel DB) |
| QoS / retain | QoS 0, `retain = false` |
| Misura rifiutata in v0 | solo `malformed`: JSON non valido, campi mancanti, `temp` non numerico, `v` diverso da 0 |

> In v0 il gateway **non** confronta il `node` del topic con quello del payload: il controllo arriva in v1, dopo la verifica della firma (ordine dei controlli, sezione 4.2 della guida).

---

## 2. Persona A: firmware e attacchi

### Cosa capire prima
1. **Come si costruisce il payload in C.** Usare `snprintf(buf, sizeof(buf), "{\"v\":0,\"node\":\"%s\",\"temp\":%.2f}", NODE_ID, t)`. Va controllato il valore di ritorno: se è maggiore o uguale a `sizeof(buf)`, il messaggio è stato troncato. È il punto che conta per la v1, dove si firmeranno proprio questi byte.
2. **Loop non bloccante.** `client.loop()` va chiamato spesso. La pubblicazione si temporizza con `millis()`, non con `delay(5000)`, altrimenti la connessione MQTT cade.
3. **Riconnessione.** Se cade il Wi-Fi o il broker, lo sketch si riconnette da solo, senza bisogno di riavviare la scheda.
4. **DS18B20.** `requestTemperatures()` blocca circa 750 ms (risoluzione a 12 bit). In v0 va bene così; `DEVICE_DISCONNECTED_C` indica che il sensore è scollegato.
5. **Buffer di PubSubClient.** Mettere già ora `client.setBufferSize(512)`, perché in v1 il messaggio supera il limite di 256 byte.

### Cosa fare, in ordine
| # | File | Contenuto |
|---|---|---|
| A1 | `firmware/sensor_node/secrets.h` | copiato da `secrets.h.example` e compilato (non va su git) |
| A2 | `firmware/sensor_node/sensor_node.ino` | unione di `provaTemperatura` e `provarete`: lettura → payload → publish ogni 5 s; nessuna iscrizione a topic |
| A3 | `attacks/fdi_inject.py` | pubblica `{"v":0,"node":"esp32-01","temp":12.00}` su `coldchain/esp32-01/measure` (opzioni: `--node`, `--temp`, `--count`) |
| A4 | `attacks/replay.py` | si iscrive a `coldchain/+/measure`, registra N messaggi, aspetta X secondi e li ripubblica identici sullo stesso topic |

**Test in autonomia:** `docker exec coldchain-mosquitto mosquitto_sub -t "coldchain/#" -v` mostra i messaggi dell'ESP32 e quelli degli attacchi, anche senza il gateway.

**Branch:** `v0-firmware`, `v0-attacchi`.

---

## 3. Persona B: gateway, storage, nodi simulati

### Cosa capire prima
1. **paho-mqtt 2.x.** Il client si crea con `mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)` e le firme delle callback sono diverse rispetto alla 1.x: molti esempi online sono vecchi. In `requirements.txt` va fissato `paho-mqtt>=2.0`.
2. **Thread e SQLite.** Con `loop_forever()` le callback girano nello stesso thread del main, quindi una sola connessione SQLite basta. Con `loop_start()` invece girano in un altro thread, e la connessione va creata lì.
3. **Robustezza.** Qualsiasi messaggio malformato finisce in `rejected` con il motivo. **Il listener non va mai in crash.**
4. **L'interfaccia `Storage`** (sezione 4.6 della guida). Tutto il resto del gateway la usa. L'SQL sta **solo** in `sqlite_store.py`.
5. **Cosa salvare.** Il messaggio grezzo va sempre salvato byte per byte: in v0 va nella colonna `p`, mentre `sig` resta `NULL`.

### Schema SQLite v0
Contiene già le colonne delle versioni successive, così non serviranno migrazioni.

```sql
CREATE TABLE IF NOT EXISTS measures (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  node        TEXT    NOT NULL,
  temp        REAL    NOT NULL,
  ts          INTEGER,            -- dal payload, da v2
  seq         INTEGER,            -- da v2
  p           BLOB    NOT NULL,   -- byte esatti del messaggio/payload ricevuto
  sig         TEXT,               -- da v1
  received_at INTEGER NOT NULL,   -- Unix time del gateway
  batch_id    INTEGER,            -- da v3
  leaf_index  INTEGER             -- da v3
) STRICT;
CREATE TABLE IF NOT EXISTS rejected (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  topic       TEXT    NOT NULL,
  node        TEXT,
  reason      TEXT    NOT NULL,
  raw         BLOB    NOT NULL,   -- troncato a MAX_RAW_BYTES
  received_at INTEGER NOT NULL
) STRICT;
```

### Cosa fare, in ordine
| # | File | Contenuto |
|---|---|---|
| B1 | `gateway/storage/base.py` | classe `Storage` con i metodi della sezione 4.6; in v0 si implementano solo `save_measure` e `save_rejected` |
| B2 | `gateway/storage/sqlite_store.py` | crea le tabelle se non esistono, implementa i due metodi; DB in `gateway/coldchain.db` |
| B3 | `gateway/storage/__init__.py` | `get_storage()` che sceglie il backend da `STORAGE` (default `sqlite`) |
| B4 | `gateway/listener.py` | iscrizione a `coldchain/+/measure` → parsing → `save_measure` oppure `save_rejected("malformed")`; una riga di log per ogni messaggio (`ACCEPTED` / `REJECTED <motivo>`) |
| B5 | `gateway/sim_node.py` | `--node sim-01 --interval 5`, temperatura casuale tra -20 e -16; stesso formato dell'ESP32 |

**Test in autonomia:** prima `sim_node.py`, poi `mosquitto_pub` a mano. L'ESP32 non serve.

**Branch:** `v0-gateway`, `v0-sim-node`.

---

## 4. Checklist di accettazione v0

La v0 è finita quando **tutte** le voci sono spuntate, provate insieme su una sola macchina.

Comando per leggere il DB (non serve installare sqlite3):
```powershell
python -c "import sqlite3; c=sqlite3.connect('gateway/coldchain.db'); [print(r) for r in c.execute('SELECT id,node,temp,received_at FROM measures ORDER BY id DESC LIMIT 10')]; print('--- rejected'); [print(r) for r in c.execute('SELECT id,topic,reason,raw FROM rejected ORDER BY id DESC LIMIT 10')]"
```

### Ambiente
- [ ] `docker compose up -d` → `docker compose ps` mostra `coldchain-mosquitto` in stato `Up`
- [ ] `pip install -r requirements.txt` nel venv va a buon fine
- [ ] `git status` non mostra nessun `secrets.h` né `coldchain.db`

### Flusso normale
- [ ] Il seriale dell'ESP32 mostra `Wi-Fi connesso`, `connesso` al broker e un publish ogni circa 5 s
- [ ] `mosquitto_sub -t "coldchain/#" -v` mostra `coldchain/esp32-01/measure {"v":0,"node":"esp32-01","temp":-18.50}`: una riga, senza spazi, 2 decimali
- [ ] `python gateway/listener.py` registra `ACCEPTED esp32-01 ...` per ogni messaggio
- [ ] La query sul DB mostra le misure di `esp32-01` con temperature plausibili
- [ ] Entrambi gli ESP32 accesi (`esp32-01`, `esp32-02`) più `python gateway/sim_node.py --node sim-01`: nel DB compaiono tre nodi distinti

### Robustezza
- [ ] `docker exec coldchain-mosquitto mosquitto_pub -t coldchain/x/measure -m ciao` → riga in `rejected` con `reason = malformed`; il listener continua a girare
- [ ] Lo stesso con `-m "{\"v\":0,\"node\":\"x\"}"` (manca `temp`) → `malformed`
- [ ] Con il sensore scollegato l'ESP32 non pubblica e lo segnala sul seriale
- [ ] `docker compose restart mosquitto` → ESP32, simulatori e listener si riconnettono da soli
- [ ] Riavviando il listener i dati restano nel DB, e le nuove misure si aggiungono

### Attacchi (in v0 devono RIUSCIRE)
- [ ] `python attacks/fdi_inject.py --node esp32-01 --temp 12.0` → nel DB c'è una misura `esp32-01` a `12.00`, indistinguibile da quelle vere
- [ ] `python attacks/replay.py` → nel DB ci sono misure duplicate (stesso `p`, `received_at` diverso)
- [ ] Screenshot o log di entrambi salvati in `docs/demo/v0/`, per le slide

### Regole del codice
- [ ] Nessun SQL fuori da `sqlite_store.py`: `git grep -n -i -E "insert into|select .* from|create table" -- gateway` trova solo quel file (il pattern largo `select\|insert` dava falsi positivi come `sys.path.insert` e `_insert_measure`)
- [ ] Review incrociata: A approva la PR di B e viceversa
- [ ] Merge su `main` e tag `v0`

---

## 5. Passo 0 (già fatto)

- [x] Credenziali Wi-Fi e IP del broker spostati da `provarete.ino` a `provarete/secrets.h` (escluso da git); modello in `secrets.h.example`
- [x] Modello `firmware/sensor_node/secrets.h.example` con `NODE_ID`
- [x] Cartelle `firmware/sensor_node/`, `gateway/storage/`, `attacks/`, `tools/`
- [x] Rinominato `provaTeperatura` in `provaTemperatura`
- [ ] Cambiare nome e password dell'hotspot (quelli vecchi restano nel commit `0b1ce4e`, lo storico non si riscrive) e aggiornare `provarete/secrets.h`. Sul dispositivo le credenziali restano in chiaro nella flash: è una vulnerabilità nota da citare nelle slide (la flash/NVS encryption è un extra facoltativo).
