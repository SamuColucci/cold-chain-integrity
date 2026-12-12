"""Nodo simulato (v0): pubblica una temperatura casuale come farebbe un ESP32.

    python gateway/sim_node.py --node sim-01 --interval 5
    python gateway/sim_node.py --node sim-02 --interval 2 --count 3

Variabili d'ambiente (le stesse del listener):
    MQTT_HOST  (default localhost)   MQTT_PORT  (default 1883)

Topic e payload sono identici a quelli del firmware, byte per byte:
    coldchain/<node>/measure   {"v":0,"node":"<node>","temp":-18.50}
Se il broker non è raggiungibile la misura si salta (come l'ESP32 col sensore
scollegato): niente coda di messaggi arretrati, niente crash.
"""
from __future__ import annotations

import argparse
import logging
import os
import random
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

# Vedi listener.py: lanciato come script, la radice del progetto non è nel path.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import paho.mqtt.client as mqtt

from gateway.storage.base import MAX_NODE_LEN

PROTOCOL_VERSION = 0
TOPIC_TEMPLATE = "coldchain/{node}/measure"
# Solo minuscole, cifre e "-": il nome finisce dentro il JSON e dentro il topic,
# quindi niente virgolette, backslash, "/", "+" o "#".
NODE_RE = re.compile(r"[a-z0-9-]+")
FIRST_CONNECT_WAIT = 10  # secondi di attesa del broker prima della prima misura

log = logging.getLogger("sim_node")


# ---------------------------------------------------------------------------
# Payload: funzioni pure, nessuna dipendenza da MQTT
# ---------------------------------------------------------------------------

def valid_node(node: str) -> bool:
    return 0 < len(node) <= MAX_NODE_LEN and NODE_RE.fullmatch(node) is not None


def build_payload(node: str, temp: float) -> bytes:
    """Stessi byte dello snprintf del firmware: una riga, senza spazi, 2 decimali.

    Non si usa json.dumps: mette gli spazi e non fissa i decimali (-18.5 invece
    di -18.50). Dalla v1 si firmano i byte, quindi il formato deve essere unico.
    Il node è già validato da valid_node, quindi non serve fare escape.
    """
    return f'{{"v":{PROTOCOL_VERSION},"node":"{node}","temp":{temp:.2f}}}'.encode("ascii")


# ---------------------------------------------------------------------------
# Callback MQTT (paho-mqtt 2.x, CallbackAPIVersion.VERSION2)
# userdata è un threading.Event: acceso quando siamo connessi.
# ---------------------------------------------------------------------------

def on_connect(client: mqtt.Client, userdata: threading.Event, flags: Any,
               reason_code: Any, properties: Any) -> None:
    if reason_code.is_failure:
        log.error("connessione rifiutata dal broker: %s", reason_code)
        return
    userdata.set()
    log.info("connesso al broker")


def on_disconnect(client: mqtt.Client, userdata: threading.Event, flags: Any,
                  reason_code: Any, properties: Any) -> None:
    userdata.clear()
    if reason_code.is_failure:
        log.warning("disconnesso dal broker (%s), riprovo...", reason_code)


# ---------------------------------------------------------------------------
# Avvio
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Nodo simulato della catena del freddo (v0)")
    p.add_argument("--node", default="sim-01", help="node_id (default sim-01)")
    p.add_argument("--interval", type=float, default=5.0, help="secondi tra due misure (default 5)")
    p.add_argument("--min", type=float, default=-20.0, dest="tmin", help="temperatura minima (default -20)")
    p.add_argument("--max", type=float, default=-16.0, dest="tmax", help="temperatura massima (default -16)")
    p.add_argument("--count", type=int, default=0, help="misure da pubblicare, poi esce (default 0 = infinite)")
    args = p.parse_args()

    if not valid_node(args.node):
        p.error(f"--node: solo [a-z0-9-], da 1 a {MAX_NODE_LEN} caratteri")
    if args.interval <= 0:
        p.error("--interval deve essere maggiore di 0")
    if args.tmin > args.tmax:
        p.error("--min non può essere maggiore di --max")
    if args.count < 0:
        p.error("--count non può essere negativo")
    return args


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%H:%M:%S")
    args = parse_args()

    host = os.environ.get("MQTT_HOST", "localhost")
    port = int(os.environ.get("MQTT_PORT", "1883"))
    topic = TOPIC_TEMPLATE.format(node=args.node)

    connected = threading.Event()
    # Id unico: due client con lo stesso id si buttano fuori a vicenda dal broker.
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f"coldchain-{args.node}-{os.getpid()}")
    client.user_data_set(connected)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    log.info("nodo %s -> %s:%d, topic %s, ogni %gs", args.node, host, port, topic, args.interval)
    sent = 0
    try:
        client.connect_async(host, port, keepalive=60)
        # Rete in un thread di sottofondo: il main resta libero per il ciclo
        # "misura → pubblica → aspetta". Qui non c'è SQLite, i thread non danno problemi.
        client.loop_start()
        if not connected.wait(timeout=FIRST_CONNECT_WAIT):
            log.warning("broker non raggiungibile (è avviato docker compose?), continuo a provare")

        next_tick = time.monotonic()
        while args.count == 0 or sent < args.count:
            if connected.is_set():
                temp = random.uniform(args.tmin, args.tmax)
                payload = build_payload(args.node, temp)
                info = client.publish(topic, payload, qos=0, retain=False)
                if info.rc == mqtt.MQTT_ERR_SUCCESS:
                    sent += 1
                    log.info("PUBLISHED %s", payload.decode("ascii"))
                else:
                    log.warning("publish fallito (%s), misura saltata", mqtt.error_string(info.rc))
            else:
                log.warning("non connesso, misura saltata")
            if args.count and sent >= args.count:
                break  # con --count non si aspetta un intervallo inutile prima di uscire

            # Scadenze fisse (monotonic): il tempo di publish non fa slittare l'intervallo.
            next_tick += args.interval
            time.sleep(max(0.0, next_tick - time.monotonic()))
    except KeyboardInterrupt:
        log.info("interrotto dall'utente")
    finally:
        client.disconnect()
        client.loop_stop()
        log.info("pubblicate %d misure", sent)


if __name__ == "__main__":
    main()
