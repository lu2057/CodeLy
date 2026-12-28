"""Gestione sicura dei percorsi del filesystem e delle directory temporanee effimere.

Questo modulo garantisce che la cartella del runtime venga individuata in modo
portabile (Windows, Linux, macOS) e che ogni processo worker possa disporre di una
directory scratch privata che viene rimossa incondizionatamente al termine.
"""

import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional


CARTELLA_MOTORE: Path = Path(__file__).resolve().parent


def get_default_runtime_dir() -> Path:
    """Restituisce il percorso della cartella contenente il runtime CPython WASI.

    Controlla prima la variabile d'ambiente CODELY_WASI_RUNTIME_DIR, altrimenti
    usa engine/runtimes/cpython-3.13-wasi (la posizione normale in Codely).
    CODELINGO_WASI_RUNTIME_DIR è il nome usato in una versione precedente del motore:
    viene ancora letto per compatibilità, ma non serve impostarlo.
    """
    env_dir = os.environ.get("CODELY_WASI_RUNTIME_DIR") or os.environ.get("CODELINGO_WASI_RUNTIME_DIR")
    if env_dir:
        return Path(env_dir).resolve()
    return CARTELLA_MOTORE / "runtimes" / "cpython-3.13-wasi"


class SecureScratchDirectory:
    """Context manager per una directory temporanea privata ed effimera.

    Garantisce:
    1. Creazione di una cartella univoca (tempfile.mkdtemp).
    2. Assegnazione di permessi ristretti (0700 su sistemi POSIX) visibili solo al proprietario.
    3. Rimozione completa e forzata di tutti i file e sottocartelle nel blocco finally/__exit__.

    Il supervisore la usa come cartella di lavoro (cwd) di ogni processo worker:
    così l'eventuale file creato dal worker finisce in una cartella che poi sparisce.
    Si usa con "with SecureScratchDirectory() as cartella:" oppure, come nel supervisore,
    chiamando __enter__() e poi cleanup() a mano quando il worker viene chiuso.
    """

    def __init__(self, prefix: str = "codely_sandbox_") -> None:
        self.prefix = prefix
        self.path: Optional[Path] = None

    def __enter__(self) -> Path:
        raw_dir = tempfile.mkdtemp(prefix=self.prefix)
        # Su sistemi POSIX/Unix (Linux, macOS), imposta permessi 0700 (rwx------)
        # Su Windows, i permessi sono gestiti dalle ACL dell'utente nel profilo
        if os.name == "posix":
            try:
                os.chmod(raw_dir, 0o700)
            except Exception:
                pass
        self.path = Path(raw_dir).resolve()
        return self.path

    def cleanup(self) -> None:
        """Rimuove completamente la directory temporanea e tutti i file contenuti."""
        if self.path and self.path.exists():
            try:
                shutil.rmtree(self.path, ignore_errors=True)
            except Exception:
                pass

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:  # type: ignore
        # Pulizia garantita anche in caso di eccezioni o crash
        self.cleanup()


def sanitize_filename(filename: str) -> str:
    """Neutralizza tentativi di directory traversal da nomi di file.

    Estrae solo il nome base ed impedisce percorsi come '..', '.', o '/etc/passwd'.
    """
    clean = os.path.basename(filename)
    if clean in ("", ".", ".."):
        raise ValueError(f"Nome di file non valido: {filename}")
    return clean
