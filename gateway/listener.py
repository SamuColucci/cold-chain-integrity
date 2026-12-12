"""Listener MQTT del gateway (v0): riceve le misure, le valida e le salva.

    python gateway/listener.py              (oppure: python -m gateway.listener)

Variabili d'ambiente:
    MQTT_HOST  (default localhost)   MQTT_PORT  (default 1883)
    STORAGE / SQLITE_PATH            vedi gateway/storage/__init__.py

Flusso: coldchain/+/measure -> parse_v0 -> save_measure oppure save_rejected.
v0 non ha difese: un messaggio ben formato viene accettato chiunque lo mandi.
Il listener non deve mai andare in crash per colpa di un messaggio.
"""
from __future__ import annotations

import json
import logging
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

# Lanciato come script (python gateway/listener.py) Python cerca i moduli in
# gateway/, non nella radice: aggiungiamo la radice per poter scrivere "from gateway...".
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import paho.mqtt.client as mqtt

from gateway.storage import Reason, Storage, get_storage
from gateway.storage.base import MAX_NODE_LEN

TOPIC = "coldchain/+/measure"
PROTOCOL_VERSION = 0
EXPECTED_KEYS = {"v", "node", "temp"}
LOG_RAW_CHARS = 120     # quanti caratteri del payload rifiutato finiscono nel log
MAX_PAYLOAD_BYTES = 1024  # un payload v0 è ~45 byte: oltre il limite non si parsa nemmeno

log = logging.getLogger("listener")


# ---------------------------------------------------------------------------
# Parsing: funzioni pure, nessuna dipendenza da MQTT o dal DB
# ---------------------------------------------------------------------------

class MalformedMessage(ValueError):
    """Il payload non rispetta il formato v0."""


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """object_pairs_hook per json.loads: rifiuta le chiavi ripetute.

    Di default json.loads tiene l'ultimo valore di una chiave ripetuta; un altro
    parser potrebbe tenere il primo. Con la firma (v1) questa differenza diventa
    un attacco, quindi i duplicati si rifiutano fin da subito.
    """
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise MalformedMessage(f"chiave duplicata: {key!r}")
        obj[key] = value
    return obj


def _reject_constant(name: str) -> Any:
    """parse_constant per json.loads: NaN, Infinity e -Infinity non sono JSON standard."""
    raise MalformedMessage(f"costante non ammessa: {name}")


def _is_number(x: object) -> bool:
    """True per int e float; False per bool (in Python bool è una sottoclasse di int)."""
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def parse_v0(payload: bytes) -> tuple[str, float]:
    """Valida un payload v0 e restituisce (node, temp). Solleva MalformedMessage."""
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise MalformedMessage(f"payload troppo grande: {len(payload)} byte")
    try:
        text = payload.decode("utf-8")
        data = json.loads(text, object_pairs_hook=_no_duplicate_keys,
                          parse_constant=_reject_constant)
    except MalformedMessage:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as e:
        raise MalformedMessage(f"JSON non valido: {e}") from None

    if not isinstance(data, dict):
        raise MalformedMessage("il messaggio non è un oggetto JSON")
    if set(data) != EXPECTED_KEYS:
        raise MalformedMessage(f"chiavi attese {sorted(EXPECTED_KEYS)}, ricevute {sorted(data)}")

    v, node, temp = data["v"], data["node"], data["temp"]

    if not isinstance(v, int) or isinstance(v, bool) or v != PROTOCOL_VERSION:
        raise MalformedMessage(f"versione non supportata: {v!r}")
    if not isinstance(node, str) or not node or len(node) > MAX_NODE_LEN:
        raise MalformedMessage("node non valido")
    if not _is_number(temp) or not math.isfinite(temp):
        raise MalformedMessage("temp non valida")

    return node, float(temp)


# ---------------------------------------------------------------------------
# Callback MQTT (firme paho-mqtt 2.x, CallbackAPIVersion.VERSION2)
# ---------------------------------------------------------------------------

def on_connect(client: mqtt.Client, userdata: Storage, flags: Any,
               reason_code: Any, properties: Any) -> None:
    if reason_code.is_failure:
        log.error("connessione rifiutata dal broker: %s", reason_code)
        return
    # Iscrizione qui e non nel main: dopo ogni riconnessione viene rifatta.
    client.subscribe(TOPIC, qos=0)
    log.info("connesso al broker, iscritto a %s", TOPIC)


def on_disconnect(client: mqtt.Client, userdata: Storage, flags: Any,
                  reason_code: Any, properties: Any) -> None:
    # La riconnessione la gestisce loop_forever(): qui si registra soltanto.
    if reason_code.is_failure:
        log.warning("disconnesso dal broker (%s), riprovo...", reason_code)
    else:
        log.info("disconnesso dal broker")  # disconnect() chiamato da noi: nessun nuovo tentativo


def on_message(client: mqtt.Client, userdata: Storage, msg: mqtt.MQTTMessage) -> None:
    storage = userdata
    received_at = int(time.time())
    payload = bytes(msg.payload)  # byte esatti ricevuti, salvati così come sono

    # Qualsiasi eccezione uscita da qui fermerebbe loop_forever(): si catturano tutte.
    # Anche msg.topic sta dentro il try: paho lo decodifica in UTF-8 a ogni accesso
    # e un topic non valido solleverebbe UnicodeDecodeError (Mosquitto oggi li blocca,
    # ma il listener non deve dipendere dal broker per non andare in crash).
    try:
        topic = msg.topic
        try:
            node, temp = parse_v0(payload)
        except MalformedMessage as e:
            rid = storage.save_rejected(topic=topic, reason=Reason.MALFORMED,
                                        raw=payload, received_at=received_at)
            # repr() e troncamento: un payload con "\n" non può creare righe di log false.
            log.info("REJECTED %s topic=%r id=%d (%s) raw=%r", Reason.MALFORMED.value,
                     topic, rid, e, payload[:LOG_RAW_CHARS])
            return

        # v0: il node del topic NON viene confrontato con quello del payload (arriva in v1).
        mid = storage.save_measure(node=node, temp=temp, p=payload, received_at=received_at)
        log.info("ACCEPTED %r temp=%.2f id=%d", node, temp, mid)
    except Exception:
        # Qui non si rilegge msg.topic: potrebbe essere proprio lui la causa dell'errore.
        log.exception("errore inatteso gestendo un messaggio")


# ---------------------------------------------------------------------------
# Avvio
# ---------------------------------------------------------------------------

def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%H:%M:%S")

    host = os.environ.get("MQTT_HOST", "localhost")
    port = int(os.environ.get("MQTT_PORT", "1883"))

    storage = get_storage()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f"coldchain-gateway-{os.getpid()}")
    client.user_data_set(storage)  # arriva alle callback come userdata
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    log.info("connessione a %s:%d ... (se non risponde: è avviato docker compose?)", host, port)
    try:
        # connect_async + retry_first_connection: se il broker non è ancora su,
        # il listener riprova invece di uscire.
        client.connect_async(host, port, keepalive=60)
        # Stesso thread del main: la connessione SQLite si può usare nelle callback.
        client.loop_forever(retry_first_connection=True)
    except KeyboardInterrupt:
        log.info("interrotto dall'utente")
    finally:
        client.disconnect()
        storage.close()


if __name__ == "__main__":
    main()
