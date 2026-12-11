"""Processo worker per il coordinamento dell'esecuzione WebAssembly.

Questo script funge da punto di ingresso (entrypoint) del processo worker figlio.
Viene avviato dal supervisore come sottoprocesso isolato, legge la richiesta
da standard input (stdin) con framing LENGTH, coordina WasmtimeBackend ed emette
la risposta serializzata su standard output (stdout).

Come viene avviato: il supervisore esegue ``python -m engine.worker`` con PYTHONPATH
uguale alla cartella che contiene ``engine/`` (vedi _MODULO_WORKER in supervisor.py).
Con "-m" Python esegue questo file come modulo del pacchetto engine, quindi gli import
relativi qui sotto funzionano; poi esegue il blocco ``if __name__ == "__main__"`` in fondo.

[MODIFICA CODELY - eseguibile] Dentro un eseguibile PyInstaller non c'è un "python" da
lanciare: il supervisore avvia l'eseguibile stesso con ``--sandbox-worker`` e
avvia_worker_se_richiesto() (in sandbox.py) chiama direttamente run_worker(). Il ciclo
qui sotto è lo stesso nei due casi; questo file non è cambiato.

stdin e stdout di questo processo sono il canale con il supervisore: per questo il
codice dello studente non scrive MAI direttamente qui (il suo output viene catturato
dentro WebAssembly e restituito nel JSON).
"""

import sys
from typing import List, Optional

# [MODIFICA CODELY - struttura piatta] import relativi: prima erano
# "from codely.sandbox.<...> import ..." (vedi README, sezione Modifiche al motore).
from .exceptions import (
    FuelExhaustedError,
    MemoryLimitExceededError,
    OutputLimitExceededError,
)
from .limits import ExecutionLimits
from .protocol import (
    WorkerResponse,
    WorkerTestOutput,
    decode_worker_request,
    encode_worker_response,
)
from .wasmtime_backend import WasmtimeBackend
from .logging_config import configure_logging, get_logger

logger = get_logger("worker")


def run_worker() -> int:
    """Ciclo di esecuzione del sottoprocesso worker WebAssembly.

    Supporta sia la modalità riciclabile (persistent worker pool per abbattere i tempi di bootstrap
    e riutilizzare il backend WebAssembly caldo con modulo .cwasm già caricato) sia la modalità
    singola (one-shot per massima compatibilità).

    Ad ogni giro del ciclo:
    1. legge una richiesta (oppure "QUIT"/EOF, e allora esce);
    2. ricostruisce ExecutionLimits;
    3. crea WasmtimeBackend la prima volta (poi lo riusa);
    4. esegue i test uno alla volta;
    5. scrive la risposta su stdout.

    Restituisce il codice di uscita del processo: 0 = chiusura normale, 1 = errore fatale.
    """
    configure_logging()
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    # Inizializzazione pigra: istanziato una sola volta per l'intero ciclo di vita del worker
    backend: Optional[WasmtimeBackend] = None

    while True:
        try:
            # 1. Lettura delimitata della richiesta inviata dal supervisore su stdin
            header_line = sys.stdin.readline()
            if not header_line:
                # Chiusura stream stdin (EOF) -> terminazione normale del processo worker
                break

            header_clean = header_line.strip()
            if header_clean in ("QUIT", "SHUTDOWN"):
                logger.debug("Ricevuto comando di arresto dal supervisore")
                break

            if not header_clean.startswith("LENGTH:"):
                # Fallback per input non segmentato
                rest = sys.stdin.read(1024 * 1024)
                raw_input = header_line + rest
            else:
                payload_line = sys.stdin.readline()
                raw_input = f"{header_line}{payload_line}"

            if not raw_input.strip():
                break

            request = decode_worker_request(raw_input)
            logger.debug(
                f"Ricevuta richiesta worker {request.request_id} con {len(request.test_inputs)} casi di test"
            )

            # 2. Ricostruzione dell'oggetto ExecutionLimits validato.
            # I limiti arrivano come dizionario JSON; ricreando ExecutionLimits vengono
            # validati di nuovo. I valori dopo la virgola sono usati solo se un campo
            # manca e sono gli stessi default di limits.py.
            lim_dict = request.limits
            limits = ExecutionLimits(
                wall_timeout_seconds=lim_dict.get("wall_timeout_seconds", 5.0),
                fuel_limit=lim_dict.get("fuel_limit", 2_000_000_000),
                max_guest_memory_bytes=lim_dict.get("max_guest_memory_bytes", 64 * 1024 * 1024),
                max_source_bytes=lim_dict.get("max_source_bytes", 64 * 1024),
                max_input_bytes=lim_dict.get("max_input_bytes", 128 * 1024),
                max_stdout_bytes=lim_dict.get("max_stdout_bytes", 32 * 1024),
                max_stderr_bytes=lim_dict.get("max_stderr_bytes", 32 * 1024),
                max_result_bytes=lim_dict.get("max_result_bytes", 64 * 1024),
                max_test_cases=lim_dict.get("max_test_cases", 50),
                max_nesting_depth=lim_dict.get("max_nesting_depth", 20),
                max_scratch_bytes=lim_dict.get("max_scratch_bytes", 5 * 1024 * 1024),
                max_concurrent_executions=lim_dict.get("max_concurrent_executions", 4),
            )

            # 3. Istanziazione lazy del backend Wasmtime (riutilizza il modulo .cwasm già caricato in memoria)
            if backend is None:
                backend = WasmtimeBackend()

            test_outputs: List[WorkerTestOutput] = []
            total_fuel = 0

            # 4. Esecuzione sequenziale dei casi di test all'interno di WebAssembly.
            # Le eccezioni di risorse (fuel, memoria, output) interrompono i test rimanenti
            # (break): il supervisore li segnerà come "ignorati". Un'altra eccezione del
            # backend invece riguarda solo quel test, e si passa al successivo.
            # Le eccezioni del codice dello studente (es. ZeroDivisionError) NON arrivano
            # qui: le cattura l'harness dentro WebAssembly e tornano in guest_res.
            for t_input in request.test_inputs:
                try:
                    guest_res = backend.execute_test(
                        source_code=request.source_code,
                        function_name=request.function_name,
                        args=t_input.args,
                        kwargs=t_input.kwargs,
                        limits=limits,
                    )
                    if guest_res.fuel_consumed:
                        total_fuel += guest_res.fuel_consumed

                    test_outputs.append(
                        WorkerTestOutput(
                            test_index=t_input.test_index,
                            success=guest_res.success,
                            actual_value=guest_res.return_value,
                            error_type=guest_res.error_type,
                            error_message=guest_res.error_message,
                            # [MODIFICA CODELY - riga errore] inoltra la riga dell'errore al supervisore
                            error_line=guest_res.error_line,
                            stdout=guest_res.stdout,
                            stderr=guest_res.stderr,
                            duration_seconds=guest_res.duration_seconds,
                        )
                    )

                except FuelExhaustedError as e:
                    test_outputs.append(
                        WorkerTestOutput(
                            test_index=t_input.test_index,
                            success=False,
                            error_type="FuelExhausted",
                            error_message=str(e),
                        )
                    )
                    break
                except MemoryLimitExceededError as e:
                    test_outputs.append(
                        WorkerTestOutput(
                            test_index=t_input.test_index,
                            success=False,
                            error_type="MemoryLimitExceeded",
                            error_message=str(e),
                        )
                    )
                    break
                except OutputLimitExceededError as e:
                    test_outputs.append(
                        WorkerTestOutput(
                            test_index=t_input.test_index,
                            success=False,
                            error_type="OutputLimitExceeded",
                            error_message=str(e),
                        )
                    )
                    break
                except Exception as e:
                    test_outputs.append(
                        WorkerTestOutput(
                            test_index=t_input.test_index,
                            success=False,
                            error_type=type(e).__name__,
                            error_message=str(e),
                        )
                    )

            backend.cleanup()

            # 5. Costruzione ed emissione della risposta con framing LENGTH su stdout
            response = WorkerResponse(
                request_id=request.request_id,
                status="OK",
                test_outputs=test_outputs,
                fuel_used=total_fuel if total_fuel > 0 else None,
                diagnostics={"backend": "wasmtime"},
            )

            encoded_resp = encode_worker_response(response, max_bytes=limits.max_result_bytes * 2)
            sys.stdout.write(encoded_resp)
            sys.stdout.flush()

        except Exception as e:
            # Errore del worker stesso (richiesta illeggibile, runtime mancante, ...):
            # manda una risposta FATAL_ERROR e termina con codice 1. Il supervisore
            # scarta questo worker e ne avvierà uno nuovo alla prossima richiesta.
            logger.exception("Eccezione fatale non gestita nel processo worker")
            err_resp = WorkerResponse(
                request_id="unknown",
                status="FATAL_ERROR",
                diagnostics={"error": str(e), "error_type": type(e).__name__},
            )
            try:
                sys.stdout.write(encode_worker_response(err_resp))
                sys.stdout.flush()
            except Exception:
                pass
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(run_worker())
