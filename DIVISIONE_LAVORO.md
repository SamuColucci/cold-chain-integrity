# Divisione del lavoro (2 persone)

Divisione per **lato della pipeline**, così ognuno lavora su file diversi e le modifiche non vanno in conflitto.

| | **Persona A: lato dispositivo e attacchi** | **Persona B: lato gateway e blockchain** |
|---|---|---|
| **Area** | IoT Security | Sicurezza dei dati |
| **Cartelle** | `firmware/`, `attacks/`, `tools/` | `gateway/`, `blockchain/` |
| **v0** | sketch ESP32 (sensore + MQTT in chiaro) | listener MQTT + salvataggio su SQLite |
| **v1** | `keygen.py`, firma ECDSA sull'ESP32, `fdi_inject.py` | verifica della firma, tabella `rejected` |
| **v2** | NTP, `nonce`, `seq` in NVS, `replay.py` | controllo di `ts` e `seq` sul gateway |
| **v3** | `db_tamper.py`, nodi simulati in Python | `merkle.py`, contratto + test, `anchor.py`, `verify_proof.py` |
| **v4** | TLS/ACL su Mosquitto, flash encryption | InfluxDB + Grafana (`influx_store.py`), allarme sui buchi di `seq` |

## Regole per lavorare in parallelo

- **Prima di iniziare v1, fissate insieme il formato del messaggio** (sezione 3 di `GUIDA_PROGETTO.md`). È l'unico punto di contatto tra A e B: se cambia, cambia per entrambi.
- **Ognuno testa in autonomia:**
  - A verifica le proprie firme con un piccolo script Python.
  - B usa i nodi simulati in Python senza aspettare l'ESP32.
- **Ogni versione si chiude insieme:** demo completa (prima l'attacco riesce, poi viene bloccato) e solo allora si passa alla successiva.
- **Git:** un branch per funzionalità (es. `v1-firma-esp32`, `v1-verifica-gateway`) e merge su `main` quando la versione funziona.

## Da fare insieme

- Threat model e tabella delle vulnerabilità note.
- Slide: ognuno presenta la propria parte, la demo finale si fa insieme.
