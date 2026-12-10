# Guida al progetto: integrità dei dati dei sensori (catena del freddo)

> Corsi: **Sicurezza dei dati** e **IoT Security**
> Stato: bozza di progetto. Le scelte implementative qui sotto sono proposte, non decisioni definitive.

---

## 1. L'idea è adatta?

**Sì.** Copre bene entrambi i corsi:

| Corso | Cosa copre il progetto |
|---|---|
| **IoT Security** | dispositivi vincolati (ESP32), protocollo MQTT, gestione delle chiavi sul nodo, minacce sul canale (injection, replay), modello d'attaccante sulla rete locale |
| **Sicurezza dei dati** | firme digitali (ECDSA P-256), integrità e autenticità, freschezza (nonce/timestamp), strutture autenticate (Merkle tree), ancoraggio immutabile (blockchain), verifica a posteriori |

I due attacchi sono **concreti e facili da dimostrare** dal vivo (basta uno script Python sulla stessa rete), e ogni difesa corrisponde a un controllo preciso nel gateway. La parte Merkle/blockchain aggiunge la verifica a posteriori, cioè la capacità di dimostrare l'integrità di un dato anche mesi dopo.

### Correzioni e aggiunte consigliate all'idea

1. **Solo temperatura.** Il DS18B20 non misura l'umidità e non compriamo altri sensori: le misure contengono solo la temperatura, che per la catena del freddo è il dato rilevante.
2. **Aggiungere un contatore di sequenza (`seq`) per nodo, oltre al nonce.**
   - Contro il replay al gateway basta salvare `last_seq[node]` invece di tutti i nonce già visti.
   - Rende rilevabili le **misure mancanti**: se `seq` salta da 41 a 45, mancano 4 misure. Questo protegge dall'**omissione** (vedi punto 4).
3. **Firmare i byte esatti del payload.** Non conviene ricostruire il JSON lato gateway, perché ordine dei campi e formato dei float cambierebbero il risultato. Il gateway verifica la firma sui byte ricevuti e solo dopo fa il parsing.
4. **Precisare cosa dimostra il Merkle proof.** La frase "anche se il gateway viene compromesso" vale solo in parte:
   - ✅ Una misura **già ancorata** non si può più modificare né cancellare senza che la verifica fallisca.
   - ✅ Un gateway compromesso **non può inventare** misure, perché non ha le chiavi private dei nodi.
   - ❌ Un gateway compromesso **può scartare** misure prima di ancorarle (omissione). Questo caso si rileva con i buchi in `seq`.
   - ❌ Se è compromesso il **nodo stesso** (chiave estratta dalla flash), le misure firmate false sono indistinguibili da quelle vere. È un limite da dichiarare nel threat model. Si può mitigare con flash encryption / NVS encryption dell'ESP32, che è un buon argomento per IoT Security.
5. **Il nonce dell'ECDSA è critico.** Riusare il `k` della firma permette di ricavare la chiave privata (è il caso PS3). Usate la **firma deterministica RFC 6979** (`mbedtls_ecdsa_sign_det_ext`) oppure l'RNG hardware (`esp_random()`, con il Wi-Fi attivo). È un punto molto apprezzabile per Sicurezza dei dati.
6. **Le firme ECDSA sono malleabili** (`s` → `n−s`): la firma non va usata come ID univoco della misura. Come ID si usa la coppia `(node_id, seq)`.
7. **Possibile terzo scenario per la demo:** manomissione del database del gateway. Si modifica una temperatura con un `UPDATE` SQL e la verifica Merkle contro la root on-chain fallisce. Dimostra in pratica il punto 4.
8. **Livello di trasporto (facoltativo ma consigliato):** oggi Mosquitto ha `allow_anonymous true`. Si possono aggiungere username/password o TLS con ACL per topic. È utile spiegare perché la firma end-to-end è comunque più forte del solo TLS: protegge anche se il broker è compromesso.

---

## 2. Architettura

```
 ┌──────────────┐  MQTT (payload firmato)   ┌───────────┐       ┌────────────────────────────┐
 │ ESP32 + DS18B20│ ───────────────────────▶ │ Mosquitto │ ────▶ │ Gateway (Python)           │
 │ chiave privata │  coldchain/<node>/measure │  broker   │       │ 1. verifica firma ECDSA    │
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

Ci sono **due ESP32 con DS18B20** (`esp32-01`, `esp32-02`). Altri nodi si possono simulare in Python, ognuno con una propria coppia di chiavi. La pipeline non cambia.

---

## 3. Formato del messaggio

Il formato si definisce **man mano**, insieme alle versioni della roadmap (sezione 5). Qui sotto c'è quello che è già deciso, poi le decisioni ancora aperte con la versione in cui vanno prese.

### Deciso

- **Serializzazione: JSON.** È leggibile con `mosquitto_sub`, semplice da produrre sull'ESP32 e da leggere in Python.
- **Campo `v`** (versione del formato) in ogni messaggio, così il gateway sa quali campi aspettarsi mentre il progetto evolve.
- **Algoritmo di firma:** ECDSA P-256 su SHA-256 del payload.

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
- Chiave privata in `secrets.h` (già nel `.gitignore`), generata dallo script `tools/keygen.py`.
- Ciclo: lettura → costruzione payload → firma → publish → `seq++` → salvataggio in NVS.

### 4.2 Gateway (`gateway/`, Python)
| Modulo | Compito |
|---|---|
| `listener.py` | iscrizione a `coldchain/+/measure` (paho-mqtt) |
| `verify.py` | verifica ECDSA con la libreria `cryptography`, chiavi pubbliche lette da `keys/registry.json` |
| `freshness.py` | rifiuta se `abs(now − ts) > W` (es. 60 s) o `seq <= last_seq[node]`; controlla che il `node` nel topic sia lo stesso del payload |
| `storage/` | salvataggio delle misure accettate e di quelle rifiutate (con il motivo, utile per la demo). SQLite all'inizio, InfluxDB in seguito: vedi 4.6 |
| `merkle.py` | costruzione dell'albero e generazione/verifica delle proof (scritto da voi, è parte del contenuto didattico) |
| `anchor.py` | ogni N misure o T minuti: calcolo della root → `anchor()` sul contratto (web3.py) |
| `tools/verify_proof.py` | (fuori da `gateway/`) CLI/endpoint Flask: data una misura, ricostruisce la proof e la confronta con la root on-chain. Legge il DB solo tramite `Storage.get_measure()` / `get_batch_leaves()` |

**Ordine dei controlli:** parsing → nodo noto → **firma** → coerenza topic/nodo → **timestamp** → **seq** → salvataggio. La firma va verificata *prima* di aggiornare `last_seq`, altrimenti un attaccante può far avanzare il contatore con messaggi falsi e bloccare il nodo legittimo.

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
| `fdi_inject.py` | pubblica `temp: +12.0` senza firma, con firma casuale o firmata con una chiave non registrata | `rejected: bad_signature` / `unknown_node` |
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

---

## 5. Roadmap incrementale

Si parte da una base **volutamente insicura** e si aggiunge una difesa per volta. Ogni versione è funzionante e dimostrabile. Per ogni attacco conviene mostrare prima che **funziona** sulla versione precedente e poi che viene **bloccato** su quella nuova: è la parte più convincente della presentazione.

| Versione | Cosa si aggiunge | Attacco che si dimostra |
|---|---|---|
| **v0: base** | ESP32 → MQTT (JSON in chiaro) → gateway Python → SQLite. Nessuna sicurezza. | FDI e replay **riescono** |
| **v1: firma** | chiavi (`tools/keygen.py`), firma ECDSA sull'ESP32, verifica sul gateway, tabella `rejected` | FDI **bloccato**, replay ancora **riesce** |
| **v2: freschezza** | `ts` (NTP), `nonce`, `seq` in NVS, controllo sul gateway | replay **bloccato** |
| **v3: Merkle + blockchain** | `merkle.py`, contratto `MeasurementAnchor`, ancoraggio a batch, `verify_proof.py` | manomissione del DB **rilevata** |
| **v4: hardening (facoltativo)** | autenticazione/TLS su Mosquitto, firma RFC 6979, allarme sui buchi di `seq`, flash encryption, InfluxDB + Grafana (sezione 4.6) | a scelta, in base al tempo |

Prima di v0: SSID e password Wi-Fi sono stati spostati da `provarete.ino` a `secrets.h` (modello in `secrets.h.example`). Restano però in chiaro nello storico di git (commit iniziale). Il piano operativo della v0 è in `PIANO_V0.md`. Le dipendenze Python (`cryptography`, `web3`) si aggiungono a `requirements.txt` quando servono.

### Vulnerabilità note (per le slide finali)

Non serve rendere sicuro tutto. Quello che non si implementa va nelle slide come **vulnerabilità nota + come si risolverebbe**:

| Vulnerabilità | Impatto | Soluzione |
|---|---|---|
| MQTT senza TLS e `allow_anonymous true` | chiunque legge e pubblica sul broker | TLS + credenziali per nodo + ACL per topic |
| Chiave privata in chiaro nella flash | chi ha l'ESP32 in mano estrae la chiave e firma misure false | flash encryption + NVS encryption + secure boot |
| Gateway che scarta misure prima dell'ancoraggio | omissione di dati (es. nasconde un guasto) | allarme sui buchi di `seq`; il nodo pubblica anche un riepilogo firmato |
| Dati non ancora ancorati | finestra in cui il DB può essere modificato senza traccia | batch più piccoli/frequenti |
| NTP non autenticato | clock sbagliato → misure rifiutate (disponibilità, non integrità) | NTS, o uso del solo `seq` lato gateway |
| Flooding di messaggi con firme false | il gateway spreca CPU nelle verifiche (DoS) | rate limiting per nodo/topic sul broker o sul gateway |
| Manomissione fisica del sensore | misura vera ma fuorviante (sensore scaldato) | fuori scope: solo controlli di plausibilità |

---

## 6. Cosa mettere nella relazione

- **Threat model:** attaccante sulla rete locale/broker (può leggere, iniettare, ritrasmettere); gateway o DB compromessi *dopo* l'ancoraggio. **Fuori scope:** manomissione fisica del sensore (es. scaldarlo) e estrazione della chiave dal nodo (salvo che facciate la parte facoltativa).
- **Tabella attacco → difesa → evidenza:** log dei rifiuti e screenshot.
- **Misure:** tempo di firma sull'ESP32 (ms), tempo di verifica sul gateway, gas consumato per `anchor()`, confronto tra 1 transazione per misura e 1 per batch.
- **Limiti:** omissione da parte del gateway (rilevata con `seq`, non impedita), latenza dell'ancoraggio (finestra in cui i dati non sono ancora protetti), dipendenza da NTP (un clock sbagliato causa rifiuti, quindi un problema di disponibilità, non di integrità).
