"""Pacchetto storage: sceglie il backend in base alla variabile d'ambiente STORAGE.

    STORAGE=sqlite   (default)  -> SqliteStore, file in SQLITE_PATH o gateway/coldchain.db
    STORAGE=influx   (v4)       -> InfluxStore, non ancora disponibile

Il resto del gateway usa solo get_storage() e l'interfaccia Storage.
"""
from __future__ import annotations

import os

from .base import Measure, Reason, Storage

__all__ = ["Measure", "Reason", "Storage", "get_storage"]


def get_storage() -> Storage:
    """Crea il backend indicato da STORAGE. Un valore sconosciuto è un errore, non un default."""
    backend = os.environ.get("STORAGE", "sqlite").strip().lower()

    if backend == "sqlite":
        from .sqlite_store import DEFAULT_PATH, SqliteStore
        return SqliteStore(os.environ.get("SQLITE_PATH", DEFAULT_PATH))

    # v4: if backend == "influx": from .influx_store import InfluxStore; return InfluxStore(...)
    raise ValueError(f"STORAGE non supportato: {backend!r} (valori ammessi: 'sqlite')")
