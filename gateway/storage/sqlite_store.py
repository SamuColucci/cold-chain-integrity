"""Backend SQLite dello storage.

È l'unico file del progetto che contiene SQL. Regole:
- query sempre parametrizzate (segnaposto ?), mai SQL costruito con stringhe;
- p e raw salvati come BLOB, byte per byte;
- tabelle STRICT: un valore del tipo sbagliato dà errore invece di essere salvato.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .base import Reason, Storage

# gateway/coldchain.db, indipendente dalla cartella da cui si lancia il programma
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "coldchain.db"

# Colonne di v1-v3 già presenti (vuote fino alla loro versione): niente migrazioni.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS measures (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    node        TEXT    NOT NULL,
    temp        REAL    NOT NULL,
    ts          INTEGER,            -- dal payload, da v2
    seq         INTEGER,            -- da v2
    p           BLOB    NOT NULL,   -- byte esatti ricevuti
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
"""


def _row_id(cur: sqlite3.Cursor) -> int:
    """Id della riga appena inserita. lastrowid è tipizzato int | None: dopo un
    INSERT riuscito non è mai None, ma lo si controlla invece di restituire None
    a chi si aspetta un int."""
    if cur.lastrowid is None:
        raise RuntimeError("INSERT senza lastrowid")
    return cur.lastrowid


class SqliteStore(Storage):
    """Storage su un file SQLite (oppure ":memory:" per i test)."""

    def __init__(self, path: str | Path = DEFAULT_PATH) -> None:
        self.path = str(path)
        # check_same_thread resta True (default): usare la connessione da un
        # altro thread dà errore invece di corrompere i dati.
        self.conn = sqlite3.connect(self.path)
        # WAL: chi legge (query manuali, verify_proof, Grafana) non blocca chi scrive.
        self.conn.execute("PRAGMA journal_mode=WAL")
        # Se il DB è occupato, aspetta fino a 5 s invece di fallire subito.
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(_SCHEMA)

    def _insert_measure(self, *, node: str, temp: float, p: bytes, sig: str | None,
                        ts: int | None, seq: int | None, received_at: int) -> int:
        # with self.conn: commit se va tutto bene, rollback se c'è un'eccezione.
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO measures (node, temp, ts, seq, p, sig, received_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (node, temp, ts, seq, p, sig, received_at),
            )
        return _row_id(cur)

    def _insert_rejected(self, *, topic: str, reason: Reason, raw: bytes,
                         node: str | None, received_at: int) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO rejected (topic, node, reason, raw, received_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (topic, node, reason.value, raw, received_at),
            )
        return _row_id(cur)

    def close(self) -> None:
        self.conn.close()
