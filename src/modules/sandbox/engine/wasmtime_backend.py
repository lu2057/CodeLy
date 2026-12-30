"""Backend di esecuzione WebAssembly basato su Wasmtime e CPython WASI.

Questo modulo implementa il cuore del motore di sandboxing:
1. Inizializza il motore Wasmtime con il supporto al Fuel Metering (conteggio istruzioni).
2. Gestisce la cache precompilata del modulo (.cwasm) per abbattere i tempi di avvio a 27ms.
3. Configura le capabilities WASI al minimo privilegio (solo stdlib in sola lettura).
4. Impone limiti hardware alla memoria lineare WebAssembly.
5. Inietta un harness di valutazione leggero all'interno dell'interprete guest.

Glossario
---------
- host: il nostro processo Python (il worker), che esegue wasmtime.
- guest: il programma che gira DENTRO WebAssembly, cioè CPython compilato in python.wasm.
- Engine / Module / Store / Instance (wasmtime): l'Engine compila, il Module è python.wasm
  compilato, lo Store contiene lo stato di UNA esecuzione (memoria, fuel), l'Instance è
  il modulo "avviato" dentro uno Store.
- WASI: l'interfaccia di sistema di WebAssembly. Il guest vede SOLO le cartelle e i file
  che gli passiamo esplicitamente (preopen_dir, stdin/stdout/stderr): niente rete,
  niente processi, niente altri file.
- harness: il piccolo programma Python (_GUEST_HARNESS) che CPython esegue nel guest:
  legge il codice dello studente, chiama la funzione e stampa il risultato in JSON.
"""

import json
import os
import secrets
import tempfile
import time
from typing import Any, Dict, List, Optional

import wasmtime

from .exceptions import (
    FuelExhaustedError,
    MemoryLimitExceededError,
    OutputLimitExceededError,
    RuntimeExecutionError,
)
from .limits import ExecutionLimits
from .backend_base import GuestExecutionOutput, WasmRuntimeBackend
from .runtime_locator import RuntimeInfo, find_wasi_runtime
from .serialization import sanitize_text

# -----------------------------------------------------------------------------
# Mini-harness eseguito ALL'INTERNO di WebAssembly (CPython WASI)
# Cattura stdout e stderr dello studente senza inquinare il canale di ritorno,
# ed emette il risultato JSON racchiuso tra marker con nonce casuale a 128 bit.
#
# Viene passato a python.wasm come "python -c <harness>". Passi:
#   1. legge da stdin il JSON con codice, nome della funzione e argomenti;
#   2. esegue il codice dello studente (definisce le funzioni) in un dizionario pulito;
#   3. chiama la funzione con stdout/stderr rediretti su StringIO, così i print() dello
#      studente vengono catturati e restituiti nel JSON;
#   4. stampa il risultato tra "--START_<nonce>--" e "--END_<nonce>--".
# Il nonce è casuale e cambia ad ogni test: lo studente non può conoscerlo, quindi
# non può stampare un finto risultato tra due marker validi.
#
# Note utili:
# - l'output stampato al passo 2 (print fuori dalle funzioni) NON viene catturato:
#   finisce sullo stdout vero prima del marker iniziale e viene scartato (conta però
#   per il limite max_stdout_bytes);
# - json.dumps(ret_val) verifica che il valore sia convertibile in JSON: una tupla
#   diventa una lista, mentre un set o un oggetto danno TypeError (errore dello studente);
# - un'eccezione dello studente NON esce dall'harness: diventa {"status": "ERROR", ...}.
# -----------------------------------------------------------------------------
_GUEST_HARNESS = """
import sys, json, io

nonce = "__NONCE_PLACEHOLDER__"
u_out = io.StringIO()
u_err = io.StringIO()
old_out = sys.stdout
old_err = sys.stderr

# [MODIFICA CODELY - riga errore]
# Nome "finto" del file con cui viene compilato il codice dello studente.
# Serve a riconoscere, nel traceback, quali frame appartengono al codice
# dello studente e quali all'harness (che invece ha nome "<string>").
FILE_STUDENTE = "<studente>"


def riga_errore(ex):
    # [MODIFICA CODELY - riga errore]
    # Restituisce la riga del codice DELLO STUDENTE in cui e' nata l'eccezione,
    # oppure None se l'errore non e' avvenuto dentro il suo codice.
    # 1) SyntaxError: Python salva gia' la riga nell'attributo lineno.
    if isinstance(ex, SyntaxError) and ex.filename == FILE_STUDENTE:
        return ex.lineno
    # 2) Altre eccezioni: si scorre il traceback dal frame piu' esterno a quello
    #    piu' interno e si tiene l'ULTIMO frame che appartiene allo studente,
    #    cioe' quello piu' vicino al punto in cui l'errore e' stato sollevato.
    riga = None
    tb = ex.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == FILE_STUDENTE:
            riga = tb.tb_lineno
        tb = tb.tb_next
    return riga


try:
    raw = sys.stdin.read()
    payload = json.loads(raw)
    code = payload["source_code"]
    fn_name = payload["function_name"]
    args = payload["args"]
    kwargs = payload["kwargs"]

    # Namespace pulito e isolato per l'esecuzione del codice studente
    ns = {"__name__": "__main__"}
    # [MODIFICA CODELY - riga errore]
    # Prima: exec(code, ns). Ora il codice viene prima compilato con il nome
    # file "<studente>", cosi' i numeri di riga del traceback coincidono con
    # quelli dell'editor e sono distinguibili da quelli dell'harness.
    exec(compile(code, FILE_STUDENTE, "exec"), ns)

    if fn_name not in ns or not callable(ns[fn_name]):
        raise NameError(f"La funzione '{fn_name}' non è definita o non è richiamabile")

    target_fn = ns[fn_name]
    # Reindirizza temporaneamente stdout/stderr per catturare print() dello studente
    sys.stdout = u_out
    sys.stderr = u_err
    try:
        ret_val = target_fn(*args, **kwargs)
    finally:
        sys.stdout = old_out
        sys.stderr = old_err

    # Verifica serializzabilità del valore di ritorno
    json.dumps(ret_val, allow_nan=False)
    res = {
        "status": "OK",
        "return_value": ret_val,
        "stdout": u_out.getvalue(),
        "stderr": u_err.getvalue(),
    }
except Exception as ex:
    sys.stdout = old_out
    sys.stderr = old_err
    res = {
        "status": "ERROR",
        "error_type": type(ex).__name__,
        "error_msg": str(ex),
        # [MODIFICA CODELY - riga errore] riga dell'errore nel codice dello studente (None se ignota)
        "error_line": riga_errore(ex),
        "stdout": u_out.getvalue() if "u_out" in locals() else "",
        "stderr": u_err.getvalue() if "u_err" in locals() else "",
    }

# Emissione sicura delimitata dal token univoco non prevedibile
print(f"--START_{nonce}--")
print(json.dumps(res, ensure_ascii=False))
print(f"--END_{nonce}--")
"""


class WasmtimeBackend(WasmRuntimeBackend):
    """Implementazione concreta del backend basata su Wasmtime.

    Il costruttore è la parte costosa (trova il runtime, carica o compila python.wasm)
    e viene eseguito una sola volta per worker. execute_test() invece è veloce e crea
    ogni volta uno Store nuovo, quindi nessun dato passa da un test all'altro.
    """

    def __init__(self, runtime_info: Optional[RuntimeInfo] = None) -> None:
        """Prepara Engine, Module e Linker.

        Args:
            runtime_info: percorsi del runtime; se None li cerca find_wasi_runtime().
        Solleva:
            RuntimeUnavailableError: wasmtime o il runtime non sono installati.
            RuntimeExecutionError: python.wasm non si riesce a compilare.
        """
        if runtime_info is None:
            runtime_info = find_wasi_runtime()
        self._runtime_info = runtime_info

        # 1. Configurazione motore Wasmtime con abilitazione conteggio fuel
        self._config = wasmtime.Config()
        self._config.consume_fuel = True
        self._engine = wasmtime.Engine(self._config)

        # 2. Gestione della cache del modulo precompilato (.cwasm)
        # La compilazione Cranelift di CPython (~29 MB) richiede 2.8 secondi.
        # Deserializzare il binario .cwasm richiede solo 27 millisecondi!
        wasm_file = self._runtime_info.wasm_path
        cwasm_cache = wasm_file.with_suffix(".cwasm")

        self._module: wasmtime.Module
        loaded_from_cache = False

        # Se il file .cwasm esiste ed è aggiornato rispetto al .wasm, caricalo istantaneamente
        if cwasm_cache.exists() and cwasm_cache.stat().st_mtime >= wasm_file.stat().st_mtime:
            try:
                with open(cwasm_cache, "rb") as cf:
                    cached_bytes = cf.read()
                self._module = wasmtime.Module.deserialize(self._engine, cached_bytes)
                loaded_from_cache = True
            except Exception:
                loaded_from_cache = False

        # Altrimenti compila il .wasm originale e salva la cache su disco per i successivi avvii
        if not loaded_from_cache:
            try:
                self._module = wasmtime.Module.from_file(self._engine, str(wasm_file))
                try:
                    serialized_bytes = self._module.serialize()
                    with open(cwasm_cache, "wb") as cf:
                        cf.write(serialized_bytes)
                except Exception:
                    pass  # Il fallimento nel salvataggio della cache non è bloccante
            except Exception as e:
                raise RuntimeExecutionError(
                    f"Impossibile compilare il modulo WebAssembly '{wasm_file}': {e}"
                ) from e

        # Inizializza il Linker e definisce i punti di ingresso WASI
        self._linker = wasmtime.Linker(self._engine)
        self._linker.define_wasi()

    def is_available(self) -> bool:
        """True se il runtime trovato all'avvio è valido e python.wasm esiste ancora."""
        return self._runtime_info.is_valid and self._runtime_info.wasm_path.exists()

    def get_version_info(self) -> Dict[str, Any]:
        """Versioni e percorsi del runtime, per la diagnostica."""
        return {
            "backend": "wasmtime",
            "wasmtime_version": self._runtime_info.wasmtime_version,
            "cpython_wasi_version": self._runtime_info.python_version,
            "wasm_path": str(self._runtime_info.wasm_path),
            "lib_path": str(self._runtime_info.lib_path),
        }

    def execute_test(
        self,
        source_code: str,
        function_name: str,
        args: List[Any],
        kwargs: Dict[str, Any],
        limits: ExecutionLimits,
        scratch_dir: Optional[str] = None,
    ) -> GuestExecutionOutput:
        """Esegue un singolo caso di test in un'istanza WASM isolata e confinata.

        Passi: prepara tre file temporanei (stdin, stdout, stderr del guest), crea uno
        Store nuovo con limiti di memoria e fuel, configura WASI (solo la libreria standard,
        in sola lettura), avvia python.wasm con l'harness e infine legge il JSON tra i marker.

        Restituisce GuestExecutionOutput: success=True con return_value, oppure
        success=False con error_type, error_message ed error_line (eccezione dello studente).

        Solleva (sono errori di RISORSE, non dello studente; il worker li converte):
            FuelExhaustedError: finito il budget di istruzioni (es. ciclo infinito).
            MemoryLimitExceededError: superata la memoria lineare consentita.
            OutputLimitExceededError: stdout o stderr troppo lunghi.
            RuntimeExecutionError: trap WebAssembly inatteso o JSON del guest illeggibile.

        Il parametro scratch_dir non viene passato dal worker, quindi in pratica il guest
        non ha nessuna cartella scrivibile.
        """
        # Genera un nonce crittografico casuale a 128 bit per delimitare l'output JSON
        nonce = secrets.token_hex(16)
        harness = _GUEST_HARNESS.replace("__NONCE_PLACEHOLDER__", nonce)

        # Payload inviato via stdin al guest (NON contiene il valore atteso!)
        guest_payload = {
            "source_code": source_code,
            "function_name": function_name,
            "args": args,
            "kwargs": kwargs,
        }

        # Ottimizzazione I/O cross-platform: su Linux privilegia la RAM disk /dev/shm (tmpfs ad accesso RAM a latenza zero),
        # mentre su Windows o sistemi privi di /dev/shm utilizza la directory temporanea veloce di sistema.
        ram_dir = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None

        with tempfile.NamedTemporaryFile("w+", encoding="utf-8", dir=ram_dir, delete=False) as in_f, \
             tempfile.NamedTemporaryFile("w+", encoding="utf-8", dir=ram_dir, delete=False) as out_f, \
             tempfile.NamedTemporaryFile("w+", encoding="utf-8", dir=ram_dir, delete=False) as err_f:
            json.dump(guest_payload, in_f)
            in_f.flush()
            in_path = in_f.name
            out_path = out_f.name
            err_path = err_f.name

        t0 = time.perf_counter()
        fuel_used: Optional[int] = None

        # Crea uno Store Wasmtime VERGINE per ogni test: zero leak di variabili tra esecuzioni
        store = wasmtime.Store(self._engine)

        try:
            # 1. Applicazione del tetto massimo di memoria lineare (max_guest_memory_bytes;
            #    in Codely 128 MB). Se il guest prova a crescere oltre, l'allocazione fallisce.
            store.set_limits(memory_size=limits.max_guest_memory_bytes)

            # 2. Assegnazione del budget di istruzioni WASM (Fuel Metering): ogni istruzione
            #    consuma fuel; a zero, wasmtime interrompe l'esecuzione con un trap.
            if limits.fuel_limit is not None:
                store.set_fuel(limits.fuel_limit)

            # 3. Configurazione delle capacità WASI (Principio del Minimo Privilegio)
            wasi = wasmtime.WasiConfig()
            wasi.stdin_file = in_path
            wasi.stdout_file = out_path
            wasi.stderr_file = err_path
            wasi.argv = ["python.wasm", "-c", harness]

            # Monta la Standard Library Python in SOLA LETTURA.
            # [MODIFICA CODELY - sola lettura] Prima: preopen_dir(percorso, guest_mount), senza
            # terzo argomento. In wasmtime il default è fs_mutable=True, cioè cartella SCRIVIBILE:
            # il commento diceva "sola lettura" ma non era vero. Un codice che aggirasse l'AST
            # poteva scrivere file nella cartella lib/ del computer (verificato: open('/lib/x', 'w')
            # funzionava) e, per esempio, sostituire python313.zip, cambiando il comportamento
            # di TUTTE le esecuzioni successive. Con fs_mutable=False ogni scrittura fallisce.
            guest_mount = "/lib" if "lib" in self._runtime_info.lib_path.name else "/usr"
            wasi.preopen_dir(str(self._runtime_info.lib_path), guest_mount, fs_mutable=False)

            # Monta la directory scratch temporanea isolata SOLO se configurata
            if scratch_dir and limits.max_scratch_bytes > 0:
                wasi.preopen_dir(scratch_dir, "/scratch")

            # Isolamento ambiente: nessuna variabile host viene passata al guest
            store.set_wasi(wasi)

            # 4. Istanziazione del modulo ed estrazione dell'entrypoint _start
            instance = self._linker.instantiate(store, self._module)
            start_func = instance.exports(store)["_start"]
            assert isinstance(start_func, wasmtime.Func)

            # 5. Esecuzione del programma WebAssembly
            trap_error: Optional[Exception] = None
            try:
                start_func(store)
            except wasmtime.ExitTrap:
                pass  # Uscita normale o con sys.exit()
            except wasmtime.Trap as t:
                trap_error = t
            except Exception as e:
                trap_error = e

            duration = time.perf_counter() - t0

            # Calcolo del consumo effettivo di istruzioni (Fuel)
            if limits.fuel_limit is not None:
                remaining_fuel = store.get_fuel()
                fuel_used = limits.fuel_limit - remaining_fuel

            # Gestione specifica dei trap Wasmtime (Fuel esaurito o Memoria superata)
            if trap_error is not None:
                trap_str = str(trap_error).lower()
                if "all fuel consumed" in trap_str:
                    raise FuelExhaustedError(
                        f"Esecuzione interrotta: consumato l'intero budget di {limits.fuel_limit} istruzioni WebAssembly"
                    )
                if "memory" in trap_str or "out of memory" in trap_str:
                    raise MemoryLimitExceededError(
                        f"Esecuzione interrotta: superato il limite di memoria lineare di {limits.max_guest_memory_bytes} byte"
                    )
                raise RuntimeExecutionError(f"Trap di esecuzione WebAssembly: {trap_error}")

            # 6. Controllo limiti dimensione file di output
            stdout_size = os.path.getsize(out_path)
            stderr_size = os.path.getsize(err_path)

            if stdout_size > limits.max_stdout_bytes:
                raise OutputLimitExceededError(
                    f"Lo standard output prodotto ha superato il limite di {limits.max_stdout_bytes} byte"
                )
            if stderr_size > limits.max_stderr_bytes:
                raise OutputLimitExceededError(
                    f"Lo standard error prodotto ha superato il limite di {limits.max_stderr_bytes} byte"
                )

            with open(out_path, "r", encoding="utf-8", errors="replace") as f:
                raw_out = f.read()
            with open(err_path, "r", encoding="utf-8", errors="replace") as f:
                raw_err = f.read()

            # Se stderr indica un MemoryError del runtime CPython (CPython non è riuscito ad
            # allocare memoria ed è terminato prima che l'harness potesse catturare l'errore)
            if "MemoryError" in raw_err:
                raise MemoryLimitExceededError(
                    f"MemoryError del runtime Python: superato il limite di memoria lineare di {limits.max_guest_memory_bytes} byte"
                )

            # 7. Estrazione del risultato JSON delimitato dal nonce univoco
            start_marker = f"--START_{nonce}--"
            end_marker = f"--END_{nonce}--"
            s_idx = raw_out.find(start_marker)
            e_idx = raw_out.find(end_marker)

            if s_idx == -1 or e_idx == -1 or e_idx <= s_idx:
                # Esecuzione terminata prematuramente senza scrivere il pacchetto finale
                return GuestExecutionOutput(
                    success=False,
                    error_type="RuntimeCrash",
                    error_message=f"Processo terminato senza emettere la busta dei risultati. Stderr: {raw_err.strip()}",
                    stdout=sanitize_text(raw_out, limits.max_stdout_bytes),
                    stderr=sanitize_text(raw_err, limits.max_stderr_bytes),
                    fuel_consumed=fuel_used,
                    duration_seconds=duration,
                )

            json_blob = raw_out[s_idx + len(start_marker) : e_idx].strip()
            try:
                result_dict = json.loads(json_blob)
            except json.JSONDecodeError as jde:
                raise RuntimeExecutionError(f"Risultato JSON malformato dal guest: {jde}") from jde

            status = result_dict.get("status")
            user_stdout = result_dict.get("stdout", "")
            user_stderr = result_dict.get("stderr", "")

            if status == "OK":
                return GuestExecutionOutput(
                    success=True,
                    return_value=result_dict.get("return_value"),
                    stdout=sanitize_text(user_stdout, limits.max_stdout_bytes),
                    stderr=sanitize_text(user_stderr, limits.max_stderr_bytes),
                    fuel_consumed=fuel_used,
                    duration_seconds=duration,
                )
            else:
                return GuestExecutionOutput(
                    success=False,
                    error_type=result_dict.get("error_type", "RuntimeError"),
                    error_message=result_dict.get("error_msg", "Errore sconosciuto"),
                    # [MODIFICA CODELY - riga errore] la riga calcolata dall'harness viene copiata nell'output
                    error_line=result_dict.get("error_line"),
                    stdout=sanitize_text(user_stdout, limits.max_stdout_bytes),
                    stderr=sanitize_text(user_stderr, limits.max_stderr_bytes),
                    fuel_consumed=fuel_used,
                    duration_seconds=duration,
                )

        finally:
            # Rimozione incondizionata dei file temporanei di comunicazione
            for p in (in_path, out_path, err_path):
                try:
                    if os.path.exists(p):
                        os.unlink(p)
                except Exception:
                    pass

    def cleanup(self) -> None:
        """Niente da liberare: i file temporanei sono già rimossi alla fine di ogni execute_test."""
        pass
