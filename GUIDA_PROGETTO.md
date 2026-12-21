# Guida al progetto: integrità dei dati dei sensori (catena del freddo)

> Corsi: **Sicurezza dei dati** e **IoT Security**
> Stato: bozza di progetto. Le scelte implementative qui sotto sono proposte, non decisioni definitive.

---

## 1. L'idea 

## 2. Architettura

```
 ┌──────────────┐  MQTT (payload firmato)   ┌───────────┐       ┌────────────────────────────┐
 │ ESP32 + DS18B20│ ───────────────────────▶ │ Mosquitto │ ────▶ │ Gateway (Python)           │
 │ chiave privata │  coldchain/<node>/measure │  broker   │       │ 1. cert X.509 + firma      │
 └──────────────┘                            └───────────┘       │ 2. controllo ts + seq      │
 ┌──────────────┐                                  ▲             │ 3. salva su SQLite         │
 │ Nodi simulati │ ───────────────────────────────┘             │ 4. batch → Merkle root     │
 │ (Python)      │                                               │ 5. anchor() sul contratto  │
 └──────────────┘                                               └─────────────┬──────────────┘
 ┌──────────────┐                                                              │ web3.py
 │ Attaccante    │ ── inietta / ritrasmette ──▶ broker                         ▼
 │ (script Python)│                                            ┌────────────────────────────┐
 └──────────────┘                                              │ Smart contract (Hardhat)    │
                                                               │ MeasurementAnchor.sol       │
                                                               └────────────────────────────┘
```

Ci sono **due ESP32 con DS18B20** (`esp32-01`, `esp32-02`). Altri nodi si possono simulare in Python, ognuno con una propria coppia di chiavi e un proprio certificato X.509. La pipeline non cambia.

---

## 3. Formato del messaggio

Il formato si definisce **man mano**, insieme alle versioni della roadmap (sezione 5). Qui sotto c'è quello che è già deciso, poi le decisioni ancora aperte con la versione in cui vanno prese.

### Deciso

- **Serializzazione: JSON.** È leggibile con `mosquitto_sub`, semplice da produrre sull'ESP32 e da leggere in Python.
- **Campo `v`** (versione del formato) in ogni messaggio, così il gateway sa quali campi aspettarsi mentre il progetto evolve.
- **Algoritmo di firma:** ECDSA P-256 su SHA-256 del payload.
- **Identità dei nodi:** certificati X.509 emessi da una CA del progetto (vedi 4.7). Il gateway si fida solo della CA.

| Decisione | Versione | Scelta | Motivo |
|---|---|---|---|
| Rappresentazione della temperatura | v1 | float con 2 decimali fissi (`-18.50`, `%.2f` sul firmware) | leggibile; con la busta esterna la formattazione non incide sulla firma |
| Dove mettere la firma | v1 | busta esterna `{"p":"<payload>","sig":"..."}` | si firmano i byte di `p` così come arrivano, senza ricostruire il JSON |
| Codifica della firma | v1 | DER in base64 | mbedTLS lo produce e `cryptography` lo accetta senza conversioni |
| Formato di `ts` | v2 | Unix time in secondi | NTP con `configTime()` |
| Lunghezza e codifica del `nonce` | v2 | 8 byte in hex (16 caratteri), da `esp_random()` | 64 bit bastano (`ts` e `seq` coprono già il replay); hex è semplice in C e leggibile nei log |
| Persistenza di `seq` | v2 | NVS (`Preferences`) | in RAM ripartirebbe da 0 a ogni riavvio e il gateway rifiuterebbe il nodo |

**Topic:** `coldchain/<node_id>/measure`

> Gli esempi sono formattati su più righe per leggibilità. **Sulla rete il messaggio viaggia compatto, su una riga sola e senza spazi**: la firma è calcolata su quei byte esatti, quindi il firmware non deve aggiungere spazi o a capo.

### v0: formato di partenza

```json
{
  "v": 0,
  "node": "esp32-01",
  "temp": -18.50
}
```

### v1: firma

Busta:

```json
{
  "p": "<payload v1 come stringa>",
  "sig": "MEUCIQ..."
}
```

Contenuto di `p`:

```json
{
  "v": 1,
  "node": "esp32-01",
  "temp": -18.50
}
```

### v2: freschezza

Busta:

```json
{
  "p": "<payload v2 come stringa>",
  "sig": "MEUCIQ..."
}
```

Contenuto di `p`:

```json
{
  "v": 2,
  "node": "esp32-01",
  "temp": -18.50,
  "ts": 1765280000,
  "seq": 42,
  "nonce": "a3f19c0b7e2d4815"
}
```

Messaggio v2 completo, come passa davvero sulla rete:

```json
{"p":"{\"v\":2,\"node\":\"esp32-01\",\"temp\":-18.50,\"ts\":1765280000,\"seq\":42,\"nonce\":\"a3f19c0b7e2d4815\"}","sig":"MEUCIQ..."}
```

**Come si usa la busta:**
- `p` è una **stringa** JSON: dentro la busta le virgolette del payload diventano `\"`.
- **ESP32:** costruisce il payload → firma quei byte → li inserisce in `p` sostituendo ogni `"` con `\"` (il payload non contiene altri caratteri da gestire).
- **Gateway:** `p = json.loads(msg)["p"].encode()` → verifica la firma su `p` → solo dopo `json.loads(p)` per leggere i campi.
- `sig` è la firma DER in base64. Il `nonce` del messaggio **non** è il `k` della firma ECDSA (vedi sezione 1, punto 5).
- `esp_random()` è davvero casuale solo con Wi-Fi/BT attivi: generate il nonce dopo la connessione.

### Come fissare ogni decisione

2. Da v1 in poi tenete nella repo un **vettore di test** (chiave di test + payload + firma attesa). A lo usa per controllare il firmware, B il gateway: se entrambi lo passano, il formato è davvero condiviso.

> ⚠️ Con la firma il messaggio si avvicina ai 256 byte (o li supera), il limite di default di PubSubClient: nello sketch serve `client.setBufferSize(512)`, altrimenti `publish()` fallisce senza errori.

---

## 4. Componenti da realizzare

### 4.1 Firmware ESP32 (`firmware/sensor_node/`)
- Si parte dagli sketch esistenti (`provaTemperatura` + `provarete`).
- Librerie: `OneWire`, `DallasTemperature`, `PubSubClient`, **mbedTLS** (già incluso nel core ESP32) oppure `micro-ecc`.
- Chiave privata in `secrets.h` (già nel `.gitignore`), generata da `tools/ca.py` insieme al certificato del nodo (vedi 4.7). Il firmware non legge certificati: tiene solo la chiave privata e firma.
- Ciclo: lettura → costruzione payload → firma → publish → `seq++` → salvataggio in NVS.

### 4.2 Gateway (`gateway/`, Python)
| Modulo | Compito |
|---|---|
| `listener.py` | iscrizione a `coldchain/+/measure` (paho-mqtt) |
| `verify.py` | carica `pki/ca.crt`, i certificati dei nodi (`pki/certs/`) e la CRL; per ogni messaggio controlla il certificato del nodo (vedi 4.7) e poi la firma ECDSA con la libreria `cryptography` |
| `freshness.py` | rifiuta se `abs(now − ts) > W` (es. 60 s) o `seq <= last_seq[node]`; controlla che il `node` nel topic sia lo stesso del payload |
| `storage/` | salvataggio delle misure accettate e di quelle rifiutate (con il motivo, utile per la demo). SQLite all'inizio, InfluxDB in seguito: vedi 4.6 |
| `merkle.py` | costruzione dell'albero e generazione/verifica delle proof (scritto da voi, è parte del contenuto didattico) |
| `anchor.py` | ogni N misure o T minuti: calcolo della root → `anchor()` sul contratto (web3.py) |
| `tools/verify_proof.py` | (fuori da `gateway/`) CLI/endpoint Flask: data una misura, ricostruisce la proof e la confronta con la root on-chain. Legge il DB solo tramite `Storage.get_measure()` / `get_batch_leaves()` |

**Ordine dei controlli:** parsing → **certificato** del nodo (esiste, firmato dalla CA, non scaduto, non revocato, `CN` = node) → **firma** → coerenza topic/nodo → **timestamp** → **seq** → salvataggio. La firma va verificata *prima* di aggiornare `last_seq`, altrimenti un attaccante può far avanzare il contatore con messaggi falsi e bloccare il nodo legittimo.

### 4.3 Merkle tree
- Foglia: `H(0x00 || p || sig)`. Nodo interno: `H(0x01 || sx || dx)`. I prefissi 0x00/0x01 servono come domain separation contro gli attacchi di second-preimage.
- Se il numero di nodi è dispari si duplica l'ultimo (oppure lo si promuove al livello sopra). La regola scelta va documentata.
- `H` = SHA-256. Solidity ha la precompile `sha256`, quindi la stessa verifica si può fare anche on-chain.
- In DB si salvano, per ogni misura, `batch_id` e `leaf_index`.

### 4.4 Smart contract (`blockchain/contracts/MeasurementAnchor.sol`)
```solidity
contract MeasurementAnchor {
    address public immutable gateway;
    struct Batch { bytes32 root; uint64 fromTs; uint64 toTs; uint32 count; }
    Batch[] public batches;
    event BatchAnchored(uint256 indexed id, bytes32 root, uint64 fromTs, uint64 toTs, uint32 count);

    constructor() { gateway = msg.sender; }
    modifier onlyGateway() { require(msg.sender == gateway, "not gateway"); _; }

    function anchor(bytes32 root, uint64 fromTs, uint64 toTs, uint32 count) external onlyGateway { ... }
    function verify(uint256 batchId, bytes32 leaf, bytes32[] calldata proof, uint256 index)
        external view returns (bool) { ... } // opzionale
}
```
- Rete: `npx hardhat node` in locale. Facoltativo: una testnet come Sepolia, per far vedere che l'ancoraggio è pubblico.
- Test Hardhat: ancoraggio solo da parte del gateway, verifica di una proof valida e di una manomessa.

### 4.5 Script di attacco (`attacks/`)
| Script | Cosa fa | Risultato atteso |
|---|---|---|
| `fdi_inject.py` | pubblica `temp: +12.0` senza firma, con firma casuale, firmata con una chiave senza certificato, con un certificato non emesso dalla CA o con quello di un nodo revocato | `rejected: bad_signature` / `unknown_node` / `bad_cert` / `revoked_cert` |
| `replay.py` | si iscrive al topic, registra i messaggi validi e li ritrasmette dopo X secondi | `rejected: stale_ts` / `seq_replay` |
| `db_tamper.py` | modifica una temperatura direttamente nel DB (SQLite: `UPDATE`; InfluxDB: riscrive il punto con lo stesso timestamp) | `verify_proof.py` → **FAIL** contro la root on-chain |

### 4.6 Database: SQLite ora, InfluxDB dopo

**Da v0 a v2: SQLite.** È un file (`gateway/coldchain.db`, già escluso da git), non un server: non serve Docker e non c'è niente da installare.

**Da v3 o v4: InfluxDB (+ Grafana), facoltativo.** È il database per serie temporali usato in un laboratorio del corso. A differenza di SQLite è un server, quindi va su Docker come Mosquitto. In cambio dà grafici delle temperature quasi gratis.

**Per poterlo aggiungere senza riscrivere il gateway**, fin da v0 tutto il salvataggio passa da un'unica interfaccia:

```
gateway/storage/
├── base.py          # interfaccia comune
├── sqlite_store.py  # implementazione v0
└── influx_store.py  # da aggiungere dopo
```

```python
class Storage:
    def save_measure(self, node, ts, temp, p, sig, seq=None): ...
    def save_rejected(self, node, reason, raw): ...
    def assign_batch(self, ids, batch_id): ...       # salva batch_id e leaf_index (v3)
    def get_batch_leaves(self, batch_id): ...        # (p, sig) in ordine di leaf_index
    def get_measure(self, measure_id): ...           # per verify_proof.py
```

Il backend si sceglie con una variabile d'ambiente (es. `STORAGE=sqlite` / `STORAGE=influx`). Il resto del gateway (verifica, freschezza, Merkle, ancoraggio) non cambia. Passare a InfluxDB vuol dire solo:

1. scrivere `influx_store.py`;
2. aggiungere i servizi a `docker-compose.yml`;
3. aggiungere la libreria Python a `requirements.txt`.

**Regole da seguire da subito**, così il passaggio resta facile:
- **Salvare sempre `p` e `sig` così come sono arrivati**, non solo la temperatura: servono per ricalcolare le foglie del Merkle tree, con qualsiasi database.
- **Niente SQL fuori da `sqlite_store.py`**: né in `listener.py`, né in `merkle.py`, né in `anchor.py`.

**Mappatura su InfluxDB (quando servirà):**

| Dato | InfluxDB |
|---|---|
| misura accettata | measurement `measures`, tag `node`, campi `temp`, `p`, `sig`, `seq`, `batch_id`, `leaf_index` |
| misura rifiutata | measurement `rejected`, tag `node` e `reason`, campo `raw` |
| accesso | token di sola scrittura per il gateway, di sola lettura per Grafana (principio del privilegio minimo, utile per le slide) |

> Prima di iniziare, controllate quale versione di InfluxDB è stata usata nel laboratorio. Con la 1.x si usa InfluxQL; con la 2.x/3.x si usano token e bucket. Cambiano l'immagine Docker e la libreria Python.

### 4.7 Identità dei nodi: CA e certificati X.509

**Idea.** Il gateway non tiene una lista di chiavi pubbliche di cui fidarsi a occhio: si fida di **una sola cosa, la CA del progetto**. Ogni nodo ha un certificato X.509 firmato dalla CA che dice "questa chiave pubblica appartiene a `esp32-01`". È il modello *certificate-based* della lezione 12 di IoT Security (X.509, CA, CRL).

```
            CA del progetto  (ca.key: offline, mai nella repo né sul gateway)
             │ firma
     ┌───────┴────────┬───────────────┐
 esp32-01.crt     esp32-02.crt     sim-01.crt ...
 CN=esp32-01      CN=esp32-02      CN=sim-01
 chiave pub P-256 + scadenza + numero di serie
```

**`tools/ca.py` (Persona A)**

| Comando | Cosa fa |
|---|---|
| `init` | crea la CA: `pki/ca.key` (privata) e `pki/ca.crt` (pubblico) |
| `issue <node>` | genera la coppia P-256 del nodo e il suo certificato (`CN = node`, `keyUsage = digitalSignature`, scadenza es. 1 anno); scrive `pki/certs/<node>.crt`, `pki/keys/<node>.key` e stampa la chiave privata pronta da incollare in `secrets.h` |
| `revoke <node>` | aggiunge il numero di serie del certificato alla CRL firmata dalla CA (`pki/crl.pem`) |

Cosa va su git: `ca.crt`, `certs/*.crt` e `crl.pem` sono pubblici e si committano. `ca.key` e `keys/*.key` **no** (già esclusi da `*.key` nel `.gitignore`).

**Gateway, `verify.py` (Persona B).** All'avvio carica `ca.crt`, i certificati in `pki/certs/` e la CRL. Per ogni messaggio, in quest'ordine:

| # | Controllo | Se fallisce |
|---|---|---|
| 1 | esiste un certificato per il `node` del messaggio | `unknown_node` |
| 2 | il certificato è firmato dalla CA (`verify_directly_issued_by`) e non è scaduto | `bad_cert` |
| 3 | il numero di serie non è nella CRL | `revoked_cert` |
| 4 | `CN` del certificato = node del payload = node del topic | `topic_mismatch` |
| 5 | la firma ECDSA di `p` è valida con la chiave pubblica del certificato | `bad_signature` |

I passi 1-3 si possono fare una volta all'avvio (e a ogni ricarica della CRL), non a ogni messaggio.

**Firmware: non cambia.** Il certificato non viaggia nei messaggi (raddoppierebbe la dimensione e PubSubClient ha un buffer piccolo): il gateway lo ha già. L'ESP32 tiene solo la chiave privata e firma.

**Nodi simulati:** `sim_node.py` legge la propria chiave da `pki/keys/<node>.key`.

**Autenticazione e autorizzazione, riassunto**

| | Messaggio (gateway) | Connessione (broker, v4, obbligatoria) |
|---|---|---|
| **Autenticazione** | certificato X.509 + firma ECDSA (v1), freschezza `ts`/`seq` (v2) | mTLS con certificati della stessa CA (oppure username/password) |
| **Autorizzazione** | un nodo scrive solo a proprio nome: `CN` = node = topic | ACL per topic: `esp32-01` scrive solo su `coldchain/esp32-01/measure`, solo il gateway legge `coldchain/+/measure` |
| **Audit** | ogni rifiuto in `rejected` con il motivo | log di Mosquitto |

Sulla blockchain l'autorizzazione è il modifier `onlyGateway` di `anchor()` (4.4).

**Autenticazione e autorizzazione sono entrambe requisiti del progetto**, su tutti e tre i livelli (gateway, broker, contratto). Quelle del broker si fanno con le funzioni già presenti in Mosquitto, senza codice: `allow_anonymous false`, `password_file` (username e password per nodo) e `acl_file` (permessi per topic).

**mTLS in v4 (facoltativo, al posto di username/password).** Con la stessa CA si emettono anche certificati TLS per ESP32, gateway e Mosquitto: il broker accetta solo client con certificato valido, usa il `CN` come username per le ACL (`use_identity_as_username true`) e cifra il traffico. Per ogni nodo si usa una **seconda coppia di chiavi**, distinta da quella che firma i messaggi: una chiave, uno scopo. Costo: `WiFiClientSecure` sull'ESP32 (più RAM) e porta 8883.

**Limiti da dichiarare.** La CRL è un file che il gateway rilegge: finché non è aggiornata, un nodo compromesso viene ancora accettato. Chi ruba `ca.key` può emettere certificati validi per nodi falsi: per questo la chiave della CA resta fuori dalla repo e dal gateway.

---

## 5. Roadmap incrementale

Si parte da una base **volutamente insicura** e si aggiunge una difesa per volta. Il broker si chiude solo in v4, così in v0-v3 gli attacchi arrivano fino al gateway e si vede quale difesa li ferma. Ogni versione è funzionante e dimostrabile. Per ogni attacco conviene mostrare prima che **funziona** sulla versione precedente e poi che viene **bloccato** su quella nuova: è la parte più convincente della presentazione.

| Versione | Cosa si aggiunge | Attacco che si dimostra |
|---|---|---|
| **v0: base** | ESP32 → MQTT (JSON in chiaro) → gateway Python → SQLite. Nessuna sicurezza. | FDI e replay **riescono** |
| **v1: firma** | CA e certificati X.509 dei nodi (`tools/ca.py`), firma ECDSA sull'ESP32, verifica di certificato e firma sul gateway, tabella `rejected` | FDI **bloccato**, replay ancora **riesce** |
| **v2: freschezza** | `ts` (NTP), `nonce`, `seq` in NVS, controllo sul gateway | replay **bloccato** |
| **v3: Merkle + blockchain** | `merkle.py`, contratto `MeasurementAnchor`, ancoraggio a batch, `verify_proof.py` | manomissione del DB **rilevata** |
| **v4: accesso al broker (obbligatoria)** | autenticazione al broker (username/password per nodo, oppure mTLS con certificati della stessa CA) + ACL per topic, `allow_anonymous false` | connessione anonima **rifiutata**; un nodo che scrive sul topic di un altro **bloccato** dal broker |
| **Extra (facoltativi)** | firma RFC 6979, allarme sui buchi di `seq`, flash/NVS encryption (irreversibile: solo su un ESP32 di prova), InfluxDB + Grafana (sezione 4.6) | a scelta, in base al tempo |

Prima di v0: SSID e password Wi-Fi sono stati spostati da `provarete.ino` a `secrets.h` (modello in `secrets.h.example`). Restano però in chiaro nello storico di git (commit iniziale). Il piano operativo della v0 è in `PIANO_V0.md`. Le dipendenze Python (`cryptography`, `web3`) si aggiungono a `requirements.txt` quando servono.

### Vulnerabilità note (per le slide finali)

Non serve rendere sicuro tutto. Quello che non si implementa va nelle slide come **vulnerabilità nota + come si risolverebbe**:

| Vulnerabilità | Impatto | Soluzione |
|---|---|---|
| MQTT senza TLS (se in v4 si usa username/password e non mTLS) | chi intercetta la rete legge le temperature e le password del broker | mTLS con certificati della CA |
| Chiave privata in chiaro nella flash | chi ha l'ESP32 in mano estrae la chiave e firma misure false | flash encryption + NVS encryption (facoltativo, tra gli Extra) + secure boot (fuori scope); se un nodo viene rubato, revoca del suo certificato con la CRL |
| Gateway che scarta misure prima dell'ancoraggio | omissione di dati (es. nasconde un guasto) | allarme sui buchi di `seq`; il nodo pubblica anche un riepilogo firmato |
| Dati non ancora ancorati | finestra in cui il DB può essere modificato senza traccia | batch più piccoli/frequenti |
| NTP non autenticato | clock sbagliato → misure rifiutate (disponibilità, non integrità) | NTS, o uso del solo `seq` lato gateway |
| Flooding di messaggi con firme false | il gateway spreca CPU nelle verifiche (DoS) | rate limiting per nodo/topic sul broker o sul gateway |
| Chiave privata della CA rubata | si emettono certificati validi per nodi falsi | `ca.key` offline, fuori dalla repo e dal gateway (il gateway ha solo `ca.crt`) |
| CRL non aggiornata | un nodo revocato viene accettato finché il gateway non rilegge la CRL | ricarica periodica della CRL; certificati con scadenza breve |
| Manomissione fisica del sensore | misura vera ma fuorviante (sensore scaldato) | fuori scope: solo controlli di plausibilità |

---

## 6. Cosa mettere nella relazione

- **Threat model:** attaccante sulla rete locale/broker (può leggere, iniettare, ritrasmettere); gateway o DB compromessi *dopo* l'ancoraggio. **Fuori scope:** manomissione fisica del sensore (es. scaldarlo) e estrazione della chiave dal nodo (salvo che facciate la parte facoltativa).
- **Identità:** modello certificate-based con CA del progetto (X.509 + CRL) invece di un elenco di chiavi fidate; confronto con le architetture IdM isolated / centralised / federated.
- **Tabella attacco → difesa → evidenza:** log dei rifiuti e screenshot.
- **Misure:** tempo di firma sull'ESP32 (ms), tempo di verifica sul gateway, gas consumato per `anchor()`, confronto tra 1 transazione per misura e 1 per batch.
- **Limiti:** omissione da parte del gateway (rilevata con `seq`, non impedita), latenza dell'ancoraggio (finestra in cui i dati non sono ancora protetti), dipendenza da NTP (un clock sbagliato causa rifiuti, quindi un problema di disponibilità, non di integrità).
