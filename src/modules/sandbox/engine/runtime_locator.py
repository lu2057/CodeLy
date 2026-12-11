"""Individuazione, risoluzione e verifica di integrità degli artefatti CPython WASI.

Questo modulo si occupa di localizzare il binario compilato python.wasm e la
directory della standard library, verificandone l'esistenza e la leggibilità
prima di inizializzare Wasmtime.
"""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .exceptions import RuntimeUnavailableError
from .paths import CARTELLA_MOTORE, get_default_runtime_dir


@dataclass(frozen=True)
class RuntimeInfo:
    """Informazioni e percorsi del runtime WebAssembly individuato."""

    wasm_path: Path
    lib_path: Path
    python_version: str
    wasmtime_version: str
    is_valid: bool


def find_wasi_runtime(custom_dir: Optional[Path] = None) -> RuntimeInfo:
    """Individua e convalida gli artefatti CPython WASI e il pacchetto Wasmtime.

    Ordine di ricerca:
    1. custom_dir se esplicitamente specificato dal chiamante (in quel caso è l'unico).
    2. Variabile d'ambiente CODELY_WASI_RUNTIME_DIR (o il vecchio nome CODELINGO_WASI_RUNTIME_DIR).
    3. Percorso standard: engine/runtimes/cpython-3.13-wasi  <- quello usato in Codely.
    4. Ripiego su una versione precedente: engine/runtimes/cpython-3.12-wasi.
    5. Percorso utente standard: ~/.local/share/codely/runtime.

    Una cartella è valida se contiene un file .wasm più grande di 1 MB (di solito
    python.wasm) e una cartella lib/ (o usr/) con la libreria standard.
    Viene usata la PRIMA cartella valida. Il controllo è solo sui file: wasmtime
    non viene avviato qui.

    Se la cartella è valida, crea anche l'archivio lib/python313.zip se manca
    (vedi ensure_python_zip).

    Solleva RuntimeUnavailableError se non viene individuato un runtime funzionante.
    """
    # 1. Definizione delle cartelle candidate
    if custom_dir:
        candidates = [Path(custom_dir).resolve()]
    else:
        candidates = []
        env_dir = os.environ.get("CODELY_WASI_RUNTIME_DIR") or os.environ.get("CODELINGO_WASI_RUNTIME_DIR")
        if env_dir:
            candidates.append(Path(env_dir).resolve())

        candidates.append(get_default_runtime_dir())
        # [MODIFICA CODELY - struttura piatta] prima: get_project_root() / "runtimes" / ...
        candidates.append(CARTELLA_MOTORE / "runtimes" / "cpython-3.12-wasi")
        try:
            candidates.append(Path.home() / ".local" / "share" / "codely" / "runtime")
        except (RuntimeError, KeyError):
            pass

    # 2. Verifica disponibilità della libreria Python wasmtime
    try:
        import wasmtime

        wasmtime_ver = getattr(wasmtime, "__version__", "installed")
    except ImportError as e:
        raise RuntimeUnavailableError(
            "Il pacchetto Python 'wasmtime' non è installato nell'ambiente corrente. "
            "Installalo tramite: pip install wasmtime>=49.0.0"
        ) from e

    found_dir: Optional[Path] = None
    wasm_file: Optional[Path] = None
    lib_dir: Optional[Path] = None

    # 3. Ispezione dei percorsi candidati
    for candidate in candidates:
        if not candidate.exists() or not candidate.is_dir():
            continue

        # Ricerca del file binario python.wasm o python-*.wasm
        target_wasm = candidate / "python.wasm"
        if not target_wasm.exists():
            matches = list(candidate.glob("*.wasm")) + list((candidate / "bin").glob("*.wasm"))
            if matches:
                target_wasm = matches[0]

        # Ricerca della cartella della standard library ('lib' o 'usr')
        target_lib = candidate / "lib"
        if not target_lib.exists():
            target_usr = candidate / "usr"
            if target_usr.exists():
                target_lib = target_usr

        # Verifica che il binario esista, sia un file regolare e abbia dimensione congrua (> 1 MB)
        if target_wasm.exists() and target_wasm.is_file() and target_wasm.stat().st_size > 1_000_000:
            if target_lib.exists() and target_lib.is_dir():
                found_dir = candidate
                wasm_file = target_wasm
                lib_dir = target_lib
                break

    if not found_dir or not wasm_file or not lib_dir:
        searched = ", ".join(str(c) for c in candidates)
        raise RuntimeUnavailableError(
            f"Nessun runtime CPython WASI valido è stato individuato. Percorsi controllati: {searched}. "
            f"Copiare la cartella cpython-3.13-wasi in engine/runtimes/ (vedi engine/runtimes/LEGGIMI.md)."
        )

    # Rilevamento della versione di CPython a scopo diagnostico
    py_ver = "3.13" if "3.13" in str(found_dir) or "3.13" in str(wasm_file) else "3.12"

    resolved_lib = lib_dir.resolve()
    # Predispone automaticamente python*.zip se mancante (generazione on-demand per cloni leggeri da Git)
    ensure_python_zip(resolved_lib)

    return RuntimeInfo(
        wasm_path=wasm_file.resolve(),
        lib_path=resolved_lib,
        python_version=py_ver,
        wasmtime_version=wasmtime_ver,
        is_valid=True,
    )


def ensure_python_zip(lib_dir: Path) -> None:
    """Verifica e genera on-demand l'archivio ZIP non compresso (ZIP_STORED) della standard library WASI.

    CPython cerca la libreria standard anche dentro lib/python313.zip: leggere un unico
    archivio non compresso è più veloce che aprire centinaia di file .py dentro
    WebAssembly. Lo zip si crea dalla cartella lib/python3.13 ed è escluso da git
    (vedi .gitignore). Ogni errore viene ignorato: senza zip si usa la cartella.

    Questa ottimizzazione permette di mantenere il repository Git compatto (senza archiviare
    il file binario di 20 MB) e di ricostruire l'archivio automaticamente al primo avvio
    su qualsiasi piattaforma (Linux, Windows, macOS).
    """
    try:
        # Cerca cartelle con pattern python3.*
        py_dirs = list(lib_dir.glob("python3.*"))
        if not py_dirs:
            return

        py_dir = py_dirs[0]
        # Determina il nome del file zip (es. python313.zip per python3.13)
        version_suffix = py_dir.name.replace("python", "").replace(".", "")
        zip_path = lib_dir / f"python{version_suffix}.zip"

        if zip_path.exists():
            return

        import compileall
        import stat
        import zipfile

        # Precompila il bytecode .pyc all'interno della cartella se scrivibile
        try:
            compileall.compile_dir(py_dir, force=False, quiet=1)
        except Exception:
            pass

        # Genera l'archivio uncompressed (ZIP_STORED) per accesso a costo zero da CPython
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
            for root, _, files in os.walk(py_dir):
                for file in files:
                    full_path = Path(root) / file
                    # Normalizza i separatori di percorso per compatibilità Windows/POSIX
                    arcname = full_path.relative_to(py_dir).as_posix()
                    zf.write(full_path, arcname)

        if os.name == "posix":
            try:
                zip_path.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
            except Exception:
                pass
    except Exception:
        # Se la cartella è protetta in sola lettura o si verifica un errore I/O, non bloccare l'esecuzione
        pass
