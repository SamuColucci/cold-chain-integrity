# Divisione del lavoro (2 persone)

> **Scelta: proposta 2 (aree mescolate)**, con le correzioni riportate nella sua sezione. La proposta 1 resta qui sotto solo come confronto.

Ci sono due proposte. In entrambe ognuno lavora su **file diversi**, così le modifiche non vanno in conflitto. Cambia chi tocca quali argomenti.

| | Proposta 1: per lato della pipeline | Proposta 2: aree mescolate |
|---|---|---|
| **Idea** | A fa il dispositivo, B fa gateway e blockchain | ognuno ha un pezzo di IoT e un pezzo di blockchain/dati |
| **Punti di contatto** | 1 (formato del messaggio) | 3 (formato del messaggio + interfaccia del contratto e formato Merkle + lettura dallo storage) |
| **Pro** | massima indipendenza, coordinamento minimo | entrambi portano all'orale una parte di tutti e due i corsi; chi attacca non è chi difende |
| **Contro** | A non tocca Merkle/blockchain, B non tocca il firmware | più interfacce da concordare all'inizio di v3; carico non uniforme nel tempo |

> Dividere **a metà la stessa area** (es. metà firmware a testa) è sconsigliato: stessi file e conflitti continui su git.

**Hardware:** 2 ESP32 + 2 DS18B20, uno a testa. Entrambi possono provare il firmware: chi fa il gateway usa il proprio ESP32 come secondo nodo reale (`esp32-02`), oltre ai nodi simulati.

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
| **v4** | autenticazione + ACL su Mosquitto, attacchi al broker | InfluxDB + Grafana (`influx_store.py`), allarme sui buchi di `seq` |

---

## Proposta 2: aree mescolate (scelta)

| | **Persona A: dispositivo, attacchi e contratto** | **Persona B: gateway, Merkle e infrastruttura** |
|---|---|---|
| **IoT Security** | firmware ESP32, script di attacco | nodi simulati in Python, autenticazione + ACL su Mosquitto |
| **Sicurezza dei dati** | contratto `MeasurementAnchor.sol` + test Hardhat, `verify_proof.py` | verifica firma, freschezza, storage, `merkle.py`, `anchor.py` |
| **Cartelle** | `firmware/`, `attacks/`, `tools/` (incluso `tools/verify_proof.py`), `blockchain/` | `gateway/`, `mosquitto.conf`, `docker-compose.yml` |
| **v0** | sketch ESP32 (sensore + MQTT in chiaro) | listener MQTT + salvataggio su SQLite |
| **v1** | `tools/ca.py` (CA + certificati X.509 dei nodi + CRL), firma ECDSA sull'ESP32, `fdi_inject.py` | verifica di certificato (CA, scadenza, CRL, `CN`) e firma, tabella `rejected`, nodi simulati che firmano |
| **v2** | NTP, `nonce`, `seq` in NVS, `replay.py` | controllo di `ts` e `seq` sul gateway, nodi simulati con `ts`/`seq` |
| **v3** | contratto + test Hardhat, `verify_proof.py`, `db_tamper.py` | `merkle.py`, `anchor.py` (chiama il contratto di A) |
| **v4** | flash/NVS encryption (facoltativa), attacchi al broker (senza credenziali, nodo che scrive sul topic di un altro, certificato revocato), firmware con credenziali del broker, certificati TLS dei client da `ca.py` se si fa mTLS | autenticazione (username/password o mTLS) + ACL su Mosquitto (obbligatorie), attacchi aggiornati per usare credenziali, InfluxDB + Grafana, allarme sui buchi di `seq` |

**Red team / blue team:** A scrive gli attacchi (`fdi_inject.py`, `replay.py`, `db_tamper.py`, accesso al broker) contro le difese di B (gateway, Merkle, TLS/ACL). In demo si racconta bene, ed è un test più onesto: chi attacca non conosce già le scorciatoie della difesa.

**Punti di contatto da fissare il primo giorno di v3** (non a metà versione, altrimenti uno dei due resta fermo):
- **Interfaccia del contratto:** nome e parametri di `anchor(...)`, evento emesso, come si identifica un batch. Una volta fissata, B scrive `anchor.py` contro un contratto finto o contro la sola ABI, senza aspettare il contratto vero di A.
- **Regola Merkle:** ordine delle foglie, hash di una misura (`H(0x00 || p || sig)`), combinazione di due nodi (`H(0x01 || sx || dx)`), gestione del nodo dispari. La regola è implementata **due volte**: in `merkle.py` (B, Python) e in `verify()` del contratto (A, Solidity). Devono dare lo stesso risultato, quindi il vettore di test Merkle va usato anche nei test Hardhat, non solo da `verify_proof.py`.
- **Lettura dallo storage:** `verify_proof.py` (A) sta in `tools/`, non in `gateway/`, e legge le misure solo tramite `Storage.get_measure()` e `Storage.get_batch_leaves()` di B. La firma di questi due metodi e i campi restituiti (`p`, `sig`, `batch_id`, `leaf_index`) si fissano insieme alla regola Merkle. Niente query dirette al DB da `tools/`.

**Carico nel tempo:**
- **v1-v2 più pesanti per A:** la firma ECDSA con mbedTLS sull'ESP32, la NVS e il buffer di PubSubClient sono la parte più rischiosa del progetto.
- **v3-v4 più pesanti per B:** `merkle.py`, `anchor.py`, TLS/ACL, InfluxDB.
- Se A si blocca sul firmware, B anticipa `merkle.py` (con i suoi test), che non dipende da nessun'altra parte.

---

## Regole per lavorare in parallelo (valgono per entrambe)

- **Prima di iniziare v1, fissate insieme il formato del messaggio** (sezione 3 di `GUIDA_PROGETTO.md`). Se cambia, cambia per entrambi.
- **Vettori di test condivisi** nella repo:
  - firma: chiave di test + payload + firma attesa (firmware ↔ gateway);
  - Merkle (proposta 2): un piccolo batch con numero dispari di foglie + root attesa + proof di una misura (`merkle.py` ↔ `verify_proof.py` ↔ test Hardhat di `verify()`).
- **Ognuno testa in autonomia:**
  - chi fa il firmware verifica le proprie firme con un piccolo script Python;
  - chi fa il gateway usa i nodi simulati in Python senza aspettare l'ESP32.
- **Review incrociata:** ognuno approva le pull request dell'altro, così entrambi leggono tutto il codice.
- **Ogni versione si chiude insieme:** demo completa (prima l'attacco riesce, poi viene bloccato) e solo allora si passa alla successiva.
- **Git:** un branch per funzionalità (es. `v1-firma-esp32`, `v1-verifica-gateway`) e merge su `main` quando la versione funziona.

## Da fare insieme

- Threat model e tabella delle vulnerabilità note.
- Slide: ognuno presenta la propria parte, la demo finale si fa insieme.
