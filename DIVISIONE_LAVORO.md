# Divisione del lavoro (2 persone)

Ci sono due proposte. In entrambe ognuno lavora su **file diversi**, così le modifiche non vanno in conflitto. Cambia chi tocca quali argomenti.

| | Proposta 1: per lato della pipeline | Proposta 2: aree mescolate |
|---|---|---|
| **Idea** | A fa il dispositivo, B fa gateway e blockchain | ognuno ha un pezzo di IoT e un pezzo di blockchain/dati |
| **Punti di contatto** | 1 (formato del messaggio) | 2 (formato del messaggio + interfaccia del contratto) |
| **Pro** | massima indipendenza, coordinamento minimo | entrambi conoscono tutto il progetto (utile all'orale); chi attacca non è chi difende |
| **Contro** | A non tocca Merkle/blockchain, B non tocca il firmware | un'interfaccia in più da concordare prima di v3 |

> Dividere **a metà la stessa area** (es. metà firmware a testa) è sconsigliato: stessi file, conflitti continui su git e un solo ESP32 da condividere.

---

## Proposta 1: per lato della pipeline

| | **Persona A: lato dispositivo e attacchi** | **Persona B: lato gateway e blockchain** |
|---|---|---|
| **Area** | IoT Security | Sicurezza dei dati |
| **Cartelle** | `firmware/`, `attacks/`, `tools/` | `gateway/`, `blockchain/` |
| **v0** | sketch ESP32 (sensore + MQTT in chiaro) | listener MQTT + salvataggio su SQLite |
| **v1** | `keygen.py`, firma ECDSA sull'ESP32, `fdi_inject.py` | verifica della firma, tabella `rejected` |
| **v2** | NTP, `nonce`, `seq` in NVS, `replay.py` | controllo di `ts` e `seq` sul gateway |
| **v3** | `db_tamper.py`, nodi simulati in Python | `merkle.py`, contratto + test, `anchor.py`, `verify_proof.py` |
| **v4** | TLS/ACL su Mosquitto, flash encryption | InfluxDB + Grafana (`influx_store.py`), allarme sui buchi di `seq` |

---

## Proposta 2: aree mescolate

| | **Persona A: dispositivo, attacchi e contratto** | **Persona B: gateway, Merkle e infrastruttura** |
|---|---|---|
| **IoT Security** | firmware ESP32, script di attacco, flash/NVS encryption | nodi simulati in Python, TLS/ACL su Mosquitto |
| **Sicurezza dei dati** | contratto `MeasurementAnchor.sol` + test Hardhat, `verify_proof.py` | verifica firma, freschezza, storage, `merkle.py`, `anchor.py` |
| **Cartelle** | `firmware/`, `attacks/`, `tools/`, `blockchain/` | `gateway/`, `mosquitto.conf`, `docker-compose.yml` |
| **v0** | sketch ESP32 (sensore + MQTT in chiaro) | listener MQTT + salvataggio su SQLite |
| **v1** | `keygen.py`, firma ECDSA sull'ESP32, `fdi_inject.py` | verifica della firma, tabella `rejected`, nodi simulati che firmano |
| **v2** | NTP, `nonce`, `seq` in NVS, `replay.py` | controllo di `ts` e `seq` sul gateway, nodi simulati con `ts`/`seq` |
| **v3** | contratto + test Hardhat, `verify_proof.py`, `db_tamper.py` | `merkle.py`, `anchor.py` (chiama il contratto di A) |
| **v4** | flash/NVS encryption, attacco al broker senza credenziali | TLS/ACL su Mosquitto, InfluxDB + Grafana, allarme sui buchi di `seq` |

**Red team / blue team:** A scrive gli attacchi (`fdi_inject.py`, `replay.py`, `db_tamper.py`, accesso al broker) contro le difese di B (gateway, Merkle, TLS/ACL). In demo si racconta bene, ed è un test più onesto: chi attacca non conosce già le scorciatoie della difesa.

**Secondo punto di contatto, da fissare prima di v3:**
- l'interfaccia del contratto: nome e parametri di `anchor(...)`, evento emesso, come si identifica un batch;
- il formato del Merkle proof che `merkle.py` (B) produce e `verify_proof.py` (A) legge: ordine delle foglie, come si calcola l'hash di una misura, come si combinano due nodi.

---

## Regole per lavorare in parallelo (valgono per entrambe)

- **Prima di iniziare v1, fissate insieme il formato del messaggio** (sezione 3 di `GUIDA_PROGETTO.md`). Se cambia, cambia per entrambi.
- **Vettori di test condivisi** nella repo:
  - firma: chiave di test + payload + firma attesa (firmware ↔ gateway);
  - Merkle (proposta 2): un piccolo batch + root attesa + proof di una misura (`merkle.py` ↔ `verify_proof.py`).
- **Ognuno testa in autonomia:**
  - chi fa il firmware verifica le proprie firme con un piccolo script Python;
  - chi fa il gateway usa i nodi simulati in Python senza aspettare l'ESP32.
- **Review incrociata:** ognuno approva le pull request dell'altro, così entrambi leggono tutto il codice.
- **Ogni versione si chiude insieme:** demo completa (prima l'attacco riesce, poi viene bloccato) e solo allora si passa alla successiva.
- **Git:** un branch per funzionalità (es. `v1-firma-esp32`, `v1-verifica-gateway`) e merge su `main` quando la versione funziona.

## Da fare insieme

- Threat model e tabella delle vulnerabilità note.
- Slide: ognuno presenta la propria parte, la demo finale si fa insieme.
