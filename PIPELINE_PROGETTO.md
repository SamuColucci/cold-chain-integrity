# Pipeline del progetto: le versioni da v0 a v4

Spiegazione semplice di tutte le versioni: a cosa servono, cosa si aggiunge, cosa si usa e quale attacco si mostra nella demo. I dettagli tecnici sono in `GUIDA_PROGETTO.md`, la divisione del lavoro in `DIVISIONE_LAVORO.md`, il piano operativo della v0 in `PIANO_V0.md`.

---

## v0 – Base senza sicurezza

**Obiettivo:** far arrivare la temperatura dal sensore al database. Tutto in chiaro, senza difese.

**Flusso:**
```
ESP32 (legge DS18B20) → Mosquitto → listener.py → SQLite
```

**Messaggio:** `{"v":0,"node":"esp32-01","temp":-18.50}`

| Cosa | Strumento |
|---|---|
| Sensore | ESP32 + DS18B20, librerie `OneWire` e `DallasTemperature` |
| Rete | Wi-Fi + MQTT con `PubSubClient` (ESP32) e `paho-mqtt` (Python) |
| Broker | Mosquitto in Docker, `allow_anonymous true` |
| Gateway | `listener.py` (validazione del formato) + `storage/` (SQLite) |
| Test | `sim_node.py` (nodi finti) |

**Demo:** `fdi_inject.py` e `replay.py` **riescono**. È il "prima" della presentazione.

---

## v1 – Firma e identità (blocca l'FDI)

**Problema:** chiunque può pubblicare a nome di `esp32-01`.
**Soluzione:** ogni nodo **firma** i messaggi e ha un **certificato X.509** rilasciato dalla CA del progetto. Il gateway accetta solo messaggi con una firma valida di un nodo certificato.

**Messaggio:** il payload va dentro una busta con la firma:
```
{"p":"{\"v\":1,\"node\":\"esp32-01\",\"temp\":-18.50}","sig":"MEUCIQ..."}
```

| Cosa | Strumento |
|---|---|
| CA e certificati | `tools/ca.py` con la libreria Python `cryptography` (X.509, CRL) |
| Firma sull'ESP32 | ECDSA P-256 con **mbedTLS** (già incluso nel core ESP32) |
| Verifica sul gateway | `verify.py` con `cryptography`: 5 controlli (certificato esiste → firmato dalla CA e non scaduto → non revocato → nome = node = topic → firma valida) |
| Audit | tabella `rejected` con i motivi `unknown_node`, `bad_cert`, `revoked_cert`, `topic_mismatch`, `bad_signature` |
| Test comune | vettore di test (chiave + payload + firma attesa), così firmware e gateway si controllano a vicenda |

**Attenzione pratica:** il messaggio cresce, quindi sull'ESP32 serve `client.setBufferSize(512)`.

**Demo:** FDI **bloccato**. Il replay invece **riesce ancora**, perché la firma dice *chi* ha scritto il messaggio, non *quando*.

**Lezioni:** firme digitali (Sicurezza dei dati), X.509 / autenticazione / autorizzazione (IoT lez. 12), end-to-end contro link-by-link (IoT lez. 11).

### La CA spiegata in modo semplice

La CA è un **ufficio anagrafe** che rilascia carte d'identità; il gateway è un **portiere** che conosce solo il timbro dell'anagrafe.

1. **Creare l'anagrafe (una volta):** `python tools/ca.py init` crea `pki/ca.key` (il timbro, segreto, mai su git) e `pki/ca.crt` (il modello del timbro, pubblico, lo ha il gateway).
2. **Rilasciare la carta a ogni nodo:** `python tools/ca.py issue esp32-01` crea la chiave privata del nodo (va in `secrets.h` e in `pki/keys/`) e il certificato `pki/certs/esp32-01.crt` (nome del nodo + chiave pubblica + timbro della CA + scadenza).
3. **L'ESP32 firma:** non sa niente di certificati. Costruisce il messaggio, lo firma con la sua chiave privata e lo pubblica. Il certificato non viaggia: il gateway ce l'ha già.
4. **Il gateway controlla:** ho la carta di questo nodo? Ha il timbro vero e non è scaduta? È nella lista delle carte ritirate? Il nome corrisponde a messaggio e topic? La firma corrisponde alla chiave della carta? Se una risposta è no, il messaggio va in `rejected` con il motivo.
5. **Ritirare una carta:** `python tools/ca.py revoke esp32-01` mette il certificato nella CRL (`pki/crl.pem`). Il gateway la rilegge e da quel momento rifiuta il nodo.

---

## v2 – Freschezza (blocca il replay)

**Problema:** un messaggio vero, copiato e rimandato, ha ancora una firma valida.
**Soluzione:** dentro il payload firmato si mettono **ora**, **contatore** e **numero casuale**. Così un messaggio vecchio si riconosce.

**Payload:**
```
{"v":2,"node":"esp32-01","temp":-18.50,"ts":1765280000,"seq":42,"nonce":"a3f1..."}
```

| Campo | A cosa serve | Strumento |
|---|---|---|
| `ts` | l'ora del messaggio: se è troppo vecchia → `stale_ts` | NTP sull'ESP32 (`configTime()`) |
| `seq` | contatore che cresce sempre: se non è maggiore dell'ultimo visto → `seq_replay` | salvato in **NVS** (`Preferences`), così sopravvive ai riavvii |
| `nonce` | 8 byte casuali, rende unico ogni messaggio | `esp_random()` (dopo la connessione Wi-Fi) |

Sul gateway: `freshness.py`, che tiene `last_seq` per ogni nodo. **Prima** si verifica la firma e **solo dopo** si aggiorna `last_seq`; altrimenti un attaccante potrebbe far avanzare il contatore con messaggi falsi e bloccare il nodo vero.

**Demo:** replay **bloccato**.

**Lezioni:** freschezza / nonce / timestamp (Sicurezza dei dati), replay nel pub/sub (IoT lez. 11).

---

## v3 – Merkle tree + blockchain (rileva la manomissione del database)

**Problema:** i messaggi arrivano integri, ma poi chi ha accesso al DB può modificarli (`UPDATE` su una temperatura).
**Soluzione:** ogni N misure il gateway calcola un'**impronta unica** di tutto il gruppo (la Merkle root) e la scrive sulla **blockchain**, dove non si può più cambiare. Dopo, per ogni misura si può dimostrare che faceva parte di quel gruppo.

| Cosa | Strumento |
|---|---|
| Merkle tree | `merkle.py` (scritto da noi): foglia `H(0x00‖p‖sig)`, nodo interno `H(0x01‖sx‖dx)`, SHA-256 |
| Smart contract | `MeasurementAnchor.sol` in **Solidity**, con **Hardhat** (blockchain locale `npx hardhat node` + test) |
| Ancoraggio | `anchor.py` con **web3.py**: chiama `anchor(root, ...)` sul contratto |
| Autorizzazione on-chain | modifier `onlyGateway`: solo il gateway può ancorare |
| Verifica a posteriori | `tools/verify_proof.py`: prende una misura, ricostruisce la prova e la confronta con la root on-chain |
| DB | si riempiono le colonne `batch_id` e `leaf_index`, già presenti nella tabella |

**Demo:** `db_tamper.py` modifica una temperatura nel DB → `verify_proof.py` dà **FAIL**: manomissione **rilevata**.

**Prima di iniziare**, A e B fissano insieme l'interfaccia del contratto e la regola Merkle, che va implementata identica in Python e in Solidity.

**Lezioni:** Merkle tree, blockchain, smart contract (Sicurezza dei dati, lez. 5–7).

---

## v4 – Accesso al broker (obbligatoria)

**Problema:** fino alla v3 il broker accetta chiunque. Gli attacchi vengono fermati dal gateway, ma un estraneo può ancora connettersi, leggere le temperature e riempire il broker di messaggi.
**Soluzione:** il broker fa entrare solo chi ha le credenziali (**autenticazione**) e ognuno può fare solo le cose permesse (**autorizzazione**). Il broker si chiude solo adesso, così nella demo di v0-v3 si vede bene quale difesa del gateway ferma ogni attacco.

| Cosa | Strumento |
|---|---|
| Autenticazione | `allow_anonymous false` + `password_file` di Mosquitto: username e password per ogni nodo e per il gateway. In alternativa **mTLS** con certificati della stessa CA (facoltativo: cifra anche il traffico, ma serve `WiFiClientSecure` sull'ESP32 e la porta 8883) |
| Autorizzazione | `acl_file` di Mosquitto: `esp32-01` può solo **scrivere** su `coldchain/esp32-01/measure`; solo il gateway può **leggere** `coldchain/+/measure` |
| Firmware e script | ESP32, `sim_node.py` e gli attacchi si connettono con le loro credenziali |

Esempio di file ACL:
```
user gateway
topic read coldchain/+/measure

user esp32-01
topic write coldchain/esp32-01/measure
```

**Demo:** connessione senza credenziali → **rifiutata**; `esp32-02` che prova a scrivere sul topic di `esp32-01` → **bloccato** dal broker.

**Lezioni:** autenticazione, autorizzazione e ACL (IoT lez. 12), comunicazione sicura e mTLS (IoT lez. 11).

### Autenticazione e autorizzazione su tutti i livelli

| Livello | Autenticazione | Autorizzazione | Versione |
|---|---|---|---|
| Messaggio (gateway) | certificato X.509 + CRL + firma | il nodo scrive solo a proprio nome (`CN` = node = topic) | v1 |
| Contratto | indirizzo del chiamante | solo il gateway può chiamare `anchor()` | v3 |
| Broker | username/password o mTLS | ACL per topic | v4 |

---

## Extra (facoltativi, in base al tempo)

| Extra | A cosa serve | Strumento |
|---|---|---|
| Firma deterministica RFC 6979 | evita il riuso del numero segreto `k` dell'ECDSA, che farebbe scoprire la chiave | `mbedtls_ecdsa_sign_det_ext` |
| Allarme sui buchi di `seq` | rileva messaggi persi o scartati (blackhole) | controllo sul gateway |
| InfluxDB + Grafana | grafici delle temperature | `influx_store.py` + Docker |
| Flash/NVS encryption | chi ruba l'ESP32 e copia la flash non trova la chiave privata in chiaro | funzioni di sicurezza dell'ESP32 (chiave AES negli eFuse). **Irreversibile**: va fatta solo su un ESP32 di prova, in modalità sviluppo |

**Fuori scope** (approvato dal professore): PUF, secure element, secure boot. Se la flash encryption non si fa, la chiave privata in chiaro nella flash si cita nelle slide come vulnerabilità nota, con la revoca del certificato tramite CRL come risposta al furto di un nodo.

---

## Visione d'insieme

| Versione | Domanda a cui risponde | Attacco |
|---|---|---|
| v0 | "I dati arrivano?" | FDI e replay riescono |
| v1 | "**Chi** l'ha scritto?" | FDI bloccato |
| v2 | "L'ha scritto **adesso**?" | replay bloccato |
| v3 | "Il DB è stato **modificato dopo**?" | manomissione rilevata |
| v4 | "Chi può **entrare** nel broker e cosa può fare?" | accessi non autorizzati bloccati |
