# Come funziona `gateway/listener.py` (v0)

La spiegazione segue **l'ordine in cui il codice viene eseguito**: avvio, arrivo di un messaggio, chiusura. Per ogni pezzo c'è cosa fa e perché è fatto così. I numeri di riga si riferiscono alla versione v0 del file.

## Indice
- [L'idea di fondo: il gateway è il "cancello"](#lidea-di-fondo-il-gateway-è-il-cancello)
- [Fase 1: l'avvio del file](#fase-1-lavvio-del-file-righe-140)
- [Fase 2: `main()`, la preparazione](#fase-2-main-la-preparazione-righe-162177)
- [Fase 3: connessione e loop](#fase-3-connessione-e-loop-righe-179185)
- [Fase 4: `on_connect` e `on_disconnect`](#fase-4-on_connect-e-on_disconnect-righe-110126)
- [Fase 5: `on_message`, arriva un messaggio](#fase-5-on_message-arriva-un-messaggio-righe-129155)
- [Fase 6: `parse_v0`, la validazione](#fase-6-parse_v0-la-validazione-righe-76103)
- [Fase 7: la chiusura](#fase-7-la-chiusura-righe-186190)
- [Riassunto: il percorso di un messaggio](#riassunto-il-percorso-di-un-messaggio)
- [Cosa cambierà nelle versioni successive](#cosa-cambierà-nelle-versioni-successive)

---

## L'idea di fondo: il gateway è il "cancello"

Tutto quello che arriva da MQTT è **input non fidato**: chiunque riesca a parlare con il broker può pubblicare su `coldchain/esp32-01/measure`. Il listener è il punto in cui un messaggio che arriva dalla rete diventa un dato nel nostro DB. Per questo il file è diviso in tre parti con ruoli separati:

| Parte | Righe | Ruolo |
|---|---|---|
| Parsing (`parse_v0` e funzioni di supporto) | 47–103 | decide se un messaggio è valido; non sa niente di MQTT né del DB |
| Callback MQTT | 110–150 | ricevono gli eventi dal broker e collegano parsing e storage |
| `main` | 157–185 | prepara tutto e avvia il loop |

Questa separazione conta per le versioni successive: in v1 e v2 cambierà soprattutto il parsing (firma, `ts`, `seq`), mentre callback e `main` resteranno quasi uguali.

---

## Fase 1: l'avvio del file (righe 1–40)

### `from __future__ import annotations` (riga 13)
Dice a Python di non valutare i type hint (`str | None`, `tuple[str, float]`...) quando definisce le funzioni. Su Python 3.11 non è indispensabile. Lo teniamo per uniformità con i file dello storage e perché rende i type hint "gratis" a runtime.

### Il trucco di `sys.path` (righe 26–27)
```python
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
```
Quando lanci `python gateway\listener.py`, Python cerca i moduli importati **nella cartella dello script**, cioè `gateway\`. Lì dentro `from gateway.storage import ...` non si trova, perché `gateway` è la cartella stessa e non una sua sottocartella.

- `__package__` vuoto vuol dire che il file è stato lanciato come script. Allora aggiungiamo in testa al percorso di ricerca la **radice del progetto**, cioè `Path(__file__)` → `.parent` (gateway) → `.parent` (radice).
- Con `python -m gateway.listener`, invece, `__package__` vale `"gateway"`, Python parte già dalla radice e il trucco non serve.

Così funzionano tutti e due i modi di lanciarlo e gli import restano uguali in tutto il progetto. Per questo gli import di `paho` e `gateway` stanno **dopo** questo blocco.

### Le costanti (righe 34–38)
```python
TOPIC = "coldchain/+/measure"
PROTOCOL_VERSION = 0
EXPECTED_KEYS = {"v", "node", "temp"}
LOG_RAW_CHARS = 120
MAX_PAYLOAD_BYTES = 1024
```
- **`+`** nel topic è un wildcard di **un solo livello**: corrisponde a `coldchain/esp32-01/measure` e a `coldchain/sim-01/measure`, ma non a `coldchain/a/b/measure`. Il wildcard `#` invece prenderebbe qualsiasi cosa sotto `coldchain/`, ed è troppo largo.
- Avere questi valori in cima, con un nome, evita i "numeri magici" sparsi nel codice. In v1 si cambia `PROTOCOL_VERSION` e `EXPECTED_KEYS` in un punto solo.

### Il logger (riga 40)
`log = logging.getLogger("listener")` crea un logger con nome. Lo usiamo al posto di `print` perché aggiunge da solo ora e livello (`INFO`, `WARNING`, `ERROR`) e perché in futuro si può mandare l'output su un file senza toccare il resto del codice.

---

## Fase 2: `main()`, la preparazione (righe 162–177)

### Perché `if __name__ == "__main__": main()` (riga 193)
`main()` parte **solo se il file viene lanciato**, non se viene importato. Così si può fare `from gateway.listener import parse_v0` per provare il parsing senza avviare MQTT.

### Logging (righe 163–165)
Imposta il formato `13:15:44 INFO    ACCEPTED ...`. `%(levelname)-7s` allinea il livello su 7 caratteri, così le colonne restano in fila.

### Configurazione da variabili d'ambiente (righe 167–168)
```python
host = os.environ.get("MQTT_HOST", "localhost")
port = int(os.environ.get("MQTT_PORT", "1883"))
```
Il default va bene per lo sviluppo. Se un giorno il gateway girasse in un container o su un altro PC, basta impostare la variabile, senza toccare il codice. In v4, con TLS, la porta diventerà 8883.

### Lo storage (riga 170)
`get_storage()` restituisce il backend scelto (oggi SQLite). Il listener non sa che c'è SQLite sotto: conosce solo i metodi `save_measure` e `save_rejected` dell'interfaccia `Storage`.

### Il client MQTT (righe 171–172)
```python
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                     client_id=f"coldchain-gateway-{os.getpid()}")
```
- **`VERSION2`** dice a paho che usiamo le firme delle callback della 2.x. Senza questo parametro paho dà errore o avvisi.
- **`client_id`**: ogni client collegato a un broker ha un identificativo. **Se due client si collegano con lo stesso id, il broker butta fuori il primo.** Aggiungere il PID (il numero del processo) rende l'id unico anche se per errore lanci due listener, e lo rende riconoscibile nei log di Mosquitto.

### Passare lo storage alle callback (riga 173)
`client.user_data_set(storage)`: tutto ciò che si passa qui, paho lo consegna a **ogni callback** come parametro `userdata`. È il modo previsto da paho per dare alle callback le risorse che servono, senza ricorrere a una variabile globale.

### Registrare le callback (righe 174–176)
```python
client.on_connect = on_connect
client.on_disconnect = on_disconnect
client.on_message = on_message
```
Non chiamiamo noi queste funzioni: le **consegniamo a paho**, che le chiamerà al momento giusto. Per esempio `on_message` viene chiamata a ogni messaggio ricevuto.

### Backoff di riconnessione (riga 177)
`reconnect_delay_set(min_delay=1, max_delay=30)`: se la connessione cade, paho riprova dopo 1 s. Se fallisce ancora aspetta 2 s, poi 4, poi 8... fino a un massimo di 30. Così un broker spento non viene bombardato di tentativi.

---

## Fase 3: connessione e loop (righe 179–185)

```python
client.connect_async(host, port, keepalive=60)
client.loop_forever(retry_first_connection=True)
```

### `connect_async`
Non si connette subito: **memorizza** dove connettersi. La connessione vera la fa il loop.

Con un `connect()` normale, se il broker non è ancora acceso si ha subito un'eccezione e il programma esce. Con `connect_async` più `retry_first_connection=True`, invece, il listener aspetta e riprova. Così l'ordine di avvio non conta: puoi lanciare il listener anche prima di `docker compose up`.

### `keepalive=60`
Se per 60 secondi non passa niente, paho manda al broker un piccolo "ping" (PINGREQ). Se il broker non sente il client per 1,5 × 60 = 90 secondi, lo considera morto. Serve ad accorgersi delle connessioni cadute in silenzio, per esempio quando si stacca il Wi-Fi.

### `loop_forever()`
È il cuore del funzionamento, e **blocca il programma qui finché non premi Ctrl+C**. In un ciclo continuo:
1. legge dalla rete i pacchetti in arrivo;
2. per ognuno chiama la callback giusta (`on_connect`, `on_message`...);
3. manda i ping di keepalive;
4. se la connessione cade, si riconnette, rispettando il backoff.

**Perché `loop_forever` e non `loop_start`?** `loop_forever` esegue tutto questo **nello stesso thread** di `main`. Quindi le callback girano nello stesso thread in cui `get_storage()` ha aperto la connessione SQLite. Nello storage abbiamo lasciato attivo `check_same_thread`, che dà errore se la connessione viene usata da un altro thread. Con `loop_start`, che fa girare il loop in un thread separato, il primo `save_measure` fallirebbe.

---

## Fase 4: `on_connect` e `on_disconnect` (righe 110–126)

### `on_connect`: il broker risponde
```python
if reason_code.is_failure:
    log.error("connessione rifiutata dal broker: %s", reason_code)
    return
client.subscribe(TOPIC, qos=0)
```
- **`reason_code`** è la risposta del broker. Oggi è sempre "successo", perché il broker accetta client anonimi. In v4, con autenticazione, potrebbe essere "non autorizzato" e lo vedremmo nel log.
- **Il `subscribe` sta qui e non in `main`.** È la scelta più importante di questa callback. Quando il broker si riavvia, la nuova connessione parte "pulita" e il broker non ricorda più le iscrizioni. Siccome paho richiama `on_connect` a ogni riconnessione, l'iscrizione viene rifatta ogni volta. Nella prova, dopo `docker compose restart mosquitto` è arrivato `id=2`: è la conferma.
- **`qos=0`** significa "al massimo una volta": il messaggio arriva oppure si perde, senza conferme. È la scelta della v0, la più semplice. I due messaggi mandati quando il listener era collegato al broker di Windows sono infatti andati persi senza traccia.

### `on_disconnect`
Registra soltanto: riconnettersi è compito di `loop_forever`.
- **`is_failure`** distingue una caduta vera (`Unspecified error`, quando il broker si ferma o si riavvia) da una disconnessione voluta (quando premi Ctrl+C e chiamiamo `disconnect()`).
- Per questo la prima è un `WARNING` con `riprovo...` e la seconda è solo un `INFO`.

---

## Fase 5: `on_message`, arriva un messaggio (righe 129–155)

Questa è la parte che lavora davvero.

### Le prime tre righe
```python
storage = userdata
received_at = int(time.time())
payload = bytes(msg.payload)
```
- **`received_at` si prende per primo**, appena il messaggio arriva. È l'ora secondo **l'orologio del gateway**, che è un dato di cui ci fidiamo. In v2 arriverà anche `ts`, l'ora scritta nel payload dal nodo: quella invece è un dato dichiarato dal mittente, quindi non fidato, e servirà confrontarla con `received_at` per scoprire i replay.
- **`payload` sono i byte esatti ricevuti.** Non li ricostruiamo dal JSON parsato. Il motivo: `{"temp":-18.50}` e `{"temp":-18.5}` sono lo stesso JSON ma byte diversi. La firma in v1 e le foglie del Merkle tree in v3 si calcolano sui **byte**, quindi vanno salvati identici a come sono arrivati. `msg.payload` è già di tipo `bytes`; `bytes(...)` serve a garantire il tipo e a dichiarare l'intenzione.

### I due `try` annidati
```python
try:                                   # esterno: errori INATTESI
    try:                               # interno: messaggio NON VALIDO
        node, temp = parse_v0(payload)
    except MalformedMessage as e:
        ... save_rejected ...
        return
    ... save_measure ...
except Exception:
    log.exception(...)
```
Ci sono due `try` perché distinguono **due situazioni molto diverse**:

| Situazione | Chi la gestisce | Cosa succede |
|---|---|---|
| Il messaggio è sbagliato (`ciao`, campi mancanti...) | `try` interno | è un caso **previsto**: si salva in `rejected` con il motivo e si scrive `REJECTED` |
| Qualcosa è andato storto da parte nostra (bug nel codice, DB bloccato, disco pieno) | `try` esterno | è un caso **imprevisto**: `log.exception` stampa l'errore con tutto il traceback, per poterlo correggere |

Se avessimo un solo `except` che mette tutto in `rejected`, un nostro bug verrebbe registrato come "messaggio malformato" e **non ce ne accorgeremmo mai**.

**Perché catturare proprio tutto con `except Exception`?** In paho 2.x, un'eccezione che esce da una callback **ferma `loop_forever`**, e il listener muore. Un attaccante potrebbe allora spegnere il gateway con un solo messaggio costruito apposta: è un attacco di tipo DoS. Il `try` esterno garantisce che, qualunque cosa succeda con un messaggio, il loop continui con il successivo.

**Perché `topic = msg.topic` è la prima riga dentro il `try`?** `msg.topic` non è un semplice campo: ogni volta che lo leggi, paho decodifica in UTF-8 i byte del topic, e con byte non validi solleva `UnicodeDecodeError`. Nella prima versione il topic si leggeva anche dentro l'`except` esterno, per scriverlo nel log: un errore dentro l'`except` sarebbe uscito dalla callback e avrebbe fermato il listener. Ora il topic si legge una volta sola, dentro il `try`, e l'`except` esterno non lo tocca. Mosquitto oggi rifiuta i topic non UTF-8, ma il listener non deve affidarsi al broker per non andare in crash.

### Il ramo REJECTED
```python
rid = storage.save_rejected(topic=topic, reason=Reason.MALFORMED,
                            raw=payload, received_at=received_at)
log.info("REJECTED %s topic=%r id=%d (%s) raw=%r", ...,
         topic, rid, e, payload[:LOG_RAW_CHARS])
```
- I messaggi rifiutati **si salvano, non si scartano**: servono come prova degli attacchi, per l'analisi e per le slide della demo.
- **`%r` (repr) e troncamento a 120 caratteri.** Il topic e il payload li sceglie l'attaccante. Se il payload contenesse `\n13:20:00 INFO    ACCEPTED 'esp32-01' temp=-18.50 id=99`, stampandolo con `%s` comparirebbe nel log una **riga falsa**, identica a una vera: si chiama *log injection*. Con `%r` l'a capo viene mostrato come i due caratteri `\n` e tutto resta su una riga. Il troncamento impedisce che un payload enorme riempia il terminale.
- **I log usano `%s` e argomenti separati, non f-string.** È il modo previsto dal modulo `logging`: il testo viene composto solo se il messaggio viene davvero scritto.

### Il ramo ACCEPTED
```python
mid = storage.save_measure(node=node, temp=temp, p=payload, received_at=received_at)
log.info("ACCEPTED %r temp=%.2f id=%d", node, temp, mid)
```
- Anche `node` viene stampato con `%r`, per lo stesso motivo: lo decide chi manda il messaggio.
- **Il commento alla riga 150 conta.** In v0 **non** controlliamo che il `node` del topic (`coldchain/esp32-01/...`) coincida con quello nel payload. Si potrebbe pubblicare su `coldchain/esp32-01/measure` un payload con `"node":"esp32-02"`. Il piano rimanda questo controllo alla v1, **dopo** la verifica della firma: un controllo sul topic senza firma non proverebbe niente, perché l'attaccante può scegliere liberamente sia il topic sia il payload.

---

## Fase 6: `parse_v0`, la validazione (righe 76–103)

È una **funzione pura**: riceve dei byte e restituisce `(node, temp)` oppure solleva `MalformedMessage`. Non tocca rete né DB, quindi si può provare da sola.

I controlli vanno **dal più economico al più costoso**.

### 1. Dimensione (righe 78–79)
```python
if len(payload) > MAX_PAYLOAD_BYTES:
```
Contare i byte è immediato, mentre parsare il JSON costa tempo e memoria. Un messaggio v0 pesa circa 45 byte: uno da 1 MB è sicuramente sbagliato e non vale la pena parsarlo. Anche questa è una protezione contro il DoS.

### 2. Decodifica e parsing JSON (righe 80–87)
```python
text = payload.decode("utf-8")
data = json.loads(text, object_pairs_hook=_no_duplicate_keys,
                  parse_constant=_reject_constant)
```
- **`decode("utf-8")`**: se i byte non sono testo UTF-8 valido (per esempio `\xff\xfe`), solleva `UnicodeDecodeError`.
- **`object_pairs_hook=_no_duplicate_keys`**: per ogni oggetto `{...}` del JSON, `json.loads` passa alla nostra funzione la lista delle coppie chiave-valore **nell'ordine in cui compaiono**, prima di costruire il dizionario. Noi lo costruiamo a mano e, se una chiave compare due volte, solleviamo l'errore.
  - **Perché:** di default `json.loads('{"temp":-18,"temp":12}')` restituisce `{"temp": 12}` senza dire niente. Altri parser JSON, come quello che useremo sull'ESP32 o in uno strumento di verifica, potrebbero tenere il **primo** valore. In v1 la firma garantirà i byte, ma due programmi potrebbero "leggere" quei byte in modo diverso. Questa differenza tra parser è un attacco noto, e lo chiudiamo alla radice rifiutando i duplicati.
- **`parse_constant=_reject_constant`**: il modulo `json` di Python accetta `NaN`, `Infinity` e `-Infinity`, che **non fanno parte dello standard JSON**. Un `temp: NaN` nel DB romperebbe medie, grafici e confronti. Questa funzione viene chiamata solo quando compare una di queste parole, e solleva l'errore.
- **I tre `except`:**
  - `except MalformedMessage: raise`: gli errori dei nostri due hook passano così come sono. A rigore non sarebbe indispensabile, perché `MalformedMessage` non rientra nei tipi del secondo `except`. È lì per rendere esplicito che quegli errori sono già nel formato giusto.
  - `UnicodeDecodeError`, `JSONDecodeError`: testo non valido o JSON non valido.
  - `RecursionError`: con `[[[[[...` annidati migliaia di volte, il parser di Python supera il limite di profondità.
  - `from None` nasconde l'eccezione originale nel traceback: il messaggio d'errore la riassume già.

### 3. Struttura (righe 89–92)
```python
if not isinstance(data, dict):
if set(data) != EXPECTED_KEYS:
```
- `5`, `"ciao"` e `[1,2]` sono JSON validi, ma non sono oggetti: senza il primo controllo, `data["v"]` darebbe un errore inatteso.
- `set(data)` è l'insieme delle chiavi. Il confronto con `!=` richiede **esattamente** `v`, `node` e `temp`: né una in meno (campo mancante) né una in più. Rifiutare i campi extra rende il formato **rigido**: tutto ciò che non è previsto è sbagliato. È più sicuro che ignorare quello che non si conosce, soprattutto quando poi arriverà la firma.

### 4. Tipi e valori (righe 94–101)
```python
if not isinstance(v, int) or isinstance(v, bool) or v != PROTOCOL_VERSION:
if not isinstance(node, str) or not node or len(node) > MAX_NODE_LEN:
if not _is_number(temp) or not math.isfinite(temp):
```
- **La trappola di `bool`.** In Python `True` e `False` **sono** interi: `isinstance(False, int)` è `True` e `False == 0` è `True`. Senza `isinstance(v, bool)`, `{"v": false}` passerebbe come versione 0 e `{"temp": true}` come temperatura 1. Per questo c'è anche `_is_number`.
- **`node`**: stringa non vuota, al massimo 64 caratteri. È la stessa regola dello storage: limita nomi enormi nei log e nel DB.
- **`math.isfinite(temp)`**: blocca `1e999`, che `json.loads` trasforma in infinito senza passare da `parse_constant`.
- **Non c'è un controllo sul range della temperatura.** È voluto: in v0 il messaggio FDI con `12.00` **deve** essere accettato, per mostrare il "prima" nella demo.

### 5. Il risultato (riga 103)
`return node, float(temp)`: `float()` trasforma un eventuale intero (`"temp":12`) in `12.0`, così nel DB `temp` ha sempre lo stesso tipo.

### Perché alcuni controlli ci sono sia qui sia in `Storage.save_measure`?
È **difesa in profondità**, cioè più livelli di protezione. Lo storage protegge il DB **chiunque lo chiami**, anche gli script futuri come merkle e anchor. Il listener invece deve **decidere e dare il motivo del rifiuto**. Se per un bug un controllo mancasse nel listener, lo storage solleverebbe comunque un'eccezione: il `try` esterno la registrerebbe e nel DB non entrerebbe niente di sbagliato.

### I casi provati
| Payload | Risultato |
|---|---|
| `{"v":0,"node":"esp32-01","temp":-18.50}` | accettato |
| `{"v":0,"node":"x","temp":12}` | accettato (`temp` diventa `12.0`) |
| `ciao` | JSON non valido |
| `{"v":0,"node":"x"}` | chiavi sbagliate (manca `temp`) |
| `5`, `[1]` | non è un oggetto JSON |
| `{"v":false,...}` | versione non supportata |
| `{"v":1,...}` | versione non supportata |
| `{...,"temp":NaN}` | costante non ammessa |
| `{...,"temp":1e999}` | temp non valida (infinito) |
| `{...,"temp":-18,"temp":12}` | chiave duplicata |
| `{"v":0,"node":"","temp":1}` | node non valido |
| `{...,"temp":"1"}`, `{...,"temp":true}` | temp non valida |
| `{...,"extra":2}` | chiavi sbagliate (campo in più) |
| byte `\xff\xfe` | JSON non valido (non è UTF-8) |
| `[` ripetuto 100.000 volte | JSON non valido (troppo annidato) |
| 2000 spazi | payload troppo grande |

---

## Fase 7: la chiusura (righe 186–190)
```python
except KeyboardInterrupt:
    log.info("interrotto dall'utente")
finally:
    client.disconnect()
    storage.close()
```
- **Ctrl+C** solleva `KeyboardInterrupt` dentro `loop_forever`. Lo catturiamo per avere un messaggio pulito al posto di un traceback.
- **`finally`** viene eseguito **sempre**, che si esca per Ctrl+C o per un errore:
  - `disconnect()` avvisa il broker che ce ne andiamo. Il broker non deve aspettare il timeout del keepalive, e infatti nel log compare `disconnesso dal broker` come `INFO`.
  - `storage.close()` chiude bene il DB. In modalità WAL, alla chiusura SQLite riversa il contenuto del file `-wal` nel file `.db` principale.

---

## Riassunto: il percorso di un messaggio

```
mosquitto_pub / ESP32
        │
        ▼
broker (Docker)  ──►  loop_forever riceve il pacchetto
                              │
                              ▼
                        on_message
                  received_at = ora del gateway
                  payload = byte esatti
                              │
                              ▼
                        parse_v0(payload)
          dimensione → UTF-8 → JSON (niente duplicati/NaN)
          → è un oggetto? → chiavi esatte? → tipi e valori
                    │                          │
               valido                    MalformedMessage
                    │                          │
                    ▼                          ▼
            save_measure              save_rejected
            log ACCEPTED              log REJECTED
                    │                          │
                    └──────────┬───────────────┘
                               ▼
         qualsiasi altro errore → log.exception, il loop continua
```

---

## Cosa cambierà nelle versioni successive

| Versione | Cosa cambia nel listener |
|---|---|
| v1 | nuovo formato con firma: verifica della firma sui byte esatti, poi controllo che il `node` del topic coincida con quello firmato. Nuovi motivi di rifiuto: `unknown_node`, `bad_signature`, `topic_mismatch` |
| v2 | nel payload arrivano `ts` e `seq`: `ts` confrontato con `received_at` (`stale_ts`), `seq` deve crescere per ogni nodo (`seq_replay`) |
| v3 | le misure accettate vengono raggruppate in batch per il Merkle tree (`batch_id`, `leaf_index`) |
| v4 | connessione al broker con TLS e autenticazione (porta 8883, `reason_code` di rifiuto nel log) |

La struttura resta la stessa: cambia soprattutto `parse_v0`, che diventerà `parse_v1`/`parse_v2`, e aumentano i motivi di rifiuto.

---

## Nota: il broker Mosquitto di Windows

Durante la prova del 11/12/2026 il listener era connesso ma non riceveva niente. Il motivo: sul PC girava anche un **servizio Mosquitto di Windows**, in ascolto su `127.0.0.1:1883` e `[::1]:1883`. Per `localhost`, Windows sceglie quello, perché è più specifico del `0.0.0.0` di Docker. Così il listener era collegato al broker di Windows, mentre `docker exec ... mosquitto_pub` pubblicava su quello Docker. Sono due broker separati e i messaggi non passano da uno all'altro.

Soluzione: da un cmd come amministratore
```cmd
sc stop mosquitto
sc config mosquitto start= disabled
```
Controllo: `netstat -ano | findstr :1883` deve mostrare solo `0.0.0.0:1883` e `[::]:1883`.

Se i messaggi non arrivano, questa è la prima cosa da controllare, anche sul PC dell'altra persona del gruppo.
