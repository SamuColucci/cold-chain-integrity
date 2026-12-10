"""Interfaccia comune di accesso ai dati del gateway.

Tutto il gateway (listener, merkle, anchor, verify_proof) salva e legge
le misure solo tramite la classe Storage. I backend concreti
(sqlite_store.py, in futuro influx_store.py) la implementano.

Regole, valide per ogni backend:
- niente SQL o query fuori dai backend;
- p e raw si salvano come bytes esatti, così come sono arrivati, mai
  ricostruiti (servono identici per le foglie del Merkle tree);
- le misure si inseriscono soltanto: nessun metodo le modifica o le
  cancella (unica eccezione in v3: assign_batch, che compila batch_id
  e leaf_index solo se sono ancora vuoti).
"""
from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum

MAX_RAW_BYTES = 2048  # max byte salvati di un messaggio rifiutato (oltre si tronca): evita che un flood riempia il disco
MAX_NODE_LEN = 64     # lunghezza massima di un node_id: limita nomi enormi nei log, nel DB e come tag InfluxDB


class Reason(str, Enum):
    """Motivi di rifiuto di un messaggio: elenco chiuso, condiviso da gateway, DB e slide."""

    MALFORMED = "malformed"   # JSON non valido, campi mancanti o di tipo sbagliato, v non supportata
    # v1: UNKNOWN_NODE = "unknown_node", BAD_SIGNATURE = "bad_signature", TOPIC_MISMATCH = "topic_mismatch"
    # v2: STALE_TS = "stale_ts", SEQ_REPLAY = "seq_replay"



@dataclass(frozen= True) #rendere immutabile Measure
class Measure:
    id: int
    node: str
    temp: float
    p: bytes
    sig: str | None
    ts: int | None
    seq: int | None
    received_at: int
    batch_id: int | None
    leaf_index: int | None


class Storage(ABC):
    """Contratto che ogni backend di salvataggio deve rispettare."""

    # ---- API pubblica: controlli comuni, poi il backend ----

    def save_measure(self, *, node: str, temp: float, p: bytes, received_at: int,
                     sig: str | None = None, ts: int | None = None,
                     seq: int | None = None) -> int:
        """Valida e salva una misura accettata; restituisce l'id."""
        _check_node(node)
        if isinstance(temp, bool) or not isinstance(temp, (int, float)) or not math.isfinite(temp):
            raise ValueError(f"temp non valida: {temp!r}")
        if not isinstance(p, bytes) or not p:
            raise ValueError("p deve essere bytes non vuoti (byte esatti ricevuti)")
        return self._insert_measure(node=node, temp=float(temp), p=p, sig=sig,
                                    ts=ts, seq=seq, received_at=received_at)

    def save_rejected(self, *, topic: str, reason: Reason, raw: bytes,
                      received_at: int, node: str | None = None) -> int:
        """Salva un messaggio rifiutato (raw troncato a MAX_RAW_BYTES); restituisce l'id.

        Non solleva eccezioni per contenuti strani: deve funzionare proprio
        quando il messaggio è spazzatura.
        """
        if not isinstance(node, str) or not node or len(node) > MAX_NODE_LEN:
            node = None  # il node di un messaggio rifiutato non è affidabile
        return self._insert_rejected(topic=topic[:256], reason=Reason(reason),
                                     raw=bytes(raw[:MAX_RAW_BYTES]), node=node,
                                     received_at=received_at)

    # ---- v3: Merkle (non astratti, così un backend v0 si può già istanziare) ----

    def assign_batch(self, ids: list[int], batch_id: int) -> None:
        """Assegna batch_id e leaf_index (= posizione in ids). Solo su misure senza batch."""
        raise NotImplementedError("v3")

    def get_batch_leaves(self, batch_id: int) -> list[Measure]:
        """Misure del batch, ordinate per leaf_index."""
        raise NotImplementedError("v3")

    def get_measure(self, measure_id: int) -> Measure | None:
        """Una misura per id, oppure None se non esiste."""
        raise NotImplementedError("v3")

    def close(self) -> None:
        """Rilascia le risorse del backend (connessione, file). Di default non fa niente."""

    # ---- da implementare in ogni backend ----

    @abstractmethod
    def _insert_measure(self, *, node: str, temp: float, p: bytes, sig: str | None,
                        ts: int | None, seq: int | None, received_at: int) -> int:
        """Inserisce una misura già validata e ne restituisce l'id."""
        ...

    @abstractmethod
    def _insert_rejected(self, *, topic: str, reason: Reason, raw: bytes,
                         node: str | None, received_at: int) -> int:
        """Inserisce un messaggio rifiutato (già troncato) e ne restituisce l'id."""
        ...


def _check_node(node: object) -> None:
    """Solleva ValueError se node non è una stringa non vuota di al massimo MAX_NODE_LEN caratteri."""
    if not isinstance(node, str) or not node or len(node) > MAX_NODE_LEN:
        raise ValueError(f"node non valido: {node!r}")
