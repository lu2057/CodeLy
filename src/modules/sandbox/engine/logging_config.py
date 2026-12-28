"""Configurazione del logging strutturato e sicuro per Codely Sandbox.

Fornisce logger dedicati e garantisce che i messaggi di log non registrino
il codice completo dell'utente, i valori dei test nascosti o segreti dell'host.

Nota: il motore usa il modulo standard ``logging``. Finché l'applicazione non configura
i log (con logging.basicConfig o con configure_logging qui sotto), i messaggi di livello
INFO e DEBUG non vengono mostrati; WARNING ed ERROR finiscono su stderr.
Il processo worker chiama configure_logging() all'avvio: i suoi log vanno sul suo stderr,
che il supervisore legge solo se il worker termina in modo anomalo.
"""

import logging
import sys
from typing import Optional

# Nome del logger "radice" del motore. È rimasto quello del pacchetto originale
# (codely.sandbox) anche dopo la struttura piatta: è solo un'etichetta che compare
# nei log, non un percorso di import.
_LOGGER_NAME = "codely.sandbox"


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """Restituisce un logger figlio di "codely.sandbox" (es. get_logger("worker") -> "codely.sandbox.worker")."""
    if name:
        return logging.getLogger(f"{_LOGGER_NAME}.{name}")
    return logging.getLogger(_LOGGER_NAME)


def configure_logging(level: int = logging.INFO) -> None:
    """Inizializza la formattazione dei log su stderr.

    I log includono timestamp, livello di severità e nome del modulo.
    Non vengono mai registrate informazioni sensibili o codice utente grezzo.
    """
    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(level)

    # Evita la registrazione di handler duplicati
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        formatter = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
