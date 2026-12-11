"""Interfaccia pubblica stabile per l'integrazione di Codely Sandbox.

Questo modulo espone le funzioni pubbliche di alto livello del motore.
In Codely l'unico a chiamarle è l'adattatore ``sandbox.py`` (classe ``Sandbox``),
che traduce l'interfaccia del progetto (``ISandbox``) in chiamate a ``execute_code``.
Il resto dell'applicazione non usa mai il motore direttamente.
"""

from typing import Any, Dict, Optional

# [MODIFICA CODELY - struttura piatta] import relativi: prima erano
# "from codely.sandbox.<...> import ..." (vedi README, sezione Modifiche al motore).
from .exceptions import RuntimeUnavailableError
from .limits import ExecutionLimits
from .models import (
    ExecutionResult,
    ExerciseSpec,
)
from .policy import PolicyConfig
from .runtime_locator import find_wasi_runtime
from .supervisor import ProcessSupervisor


def execute_code(
    exercise: ExerciseSpec,
    limits: Optional[ExecutionLimits] = None,
    policy: Optional[PolicyConfig] = None,
) -> ExecutionResult:
    """Esegue e verifica la soluzione di un esercizio all'interno della sandbox WebAssembly.

    Parametri:
        exercise: Oggetto ExerciseSpec contenente il codice sorgente Python,
                  il nome della funzione da invocare e i casi di test con
                  i risultati attesi confidenziali.
        limits:   Limiti di risorse e vincoli di esecuzione opzionali.
                  Se omesso, vengono applicati i limiti di default di ExecutionLimits
                  (5s di timeout, 64MB di memoria, 2 miliardi di istruzioni).
                  Codely passa SEMPRE i suoi limiti (6s, 128MB, 50 miliardi):
                  vedi le costanti all'inizio di sandbox.py.
        policy:   Policy didattica AST opzionale per abilitare/disabilitare regole
                  sui moduli ammessi. Se omesso, viene applicata la policy didattica standard.

    Valore di ritorno:
        ExecutionResult strutturato con l'esito complessivo (SUCCESS, TEST_FAILURE,
        TIMEOUT, MEMORY_LIMIT_EXCEEDED, ecc.), statistiche e risultati dei singoli test.

    Non solleva eccezioni per errori del codice dello studente: ogni problema
    (sintassi, timeout, eccezione, worker caduto) diventa uno stato di ExecutionResult.
    """
    # Un supervisore "usa e getta" per ogni richiesta: è leggero (contiene solo limiti
    # e policy). Le parti costose (pool di worker già avviati) sono globali in supervisor.py
    # e vengono condivise da tutte le richieste.
    supervisor = ProcessSupervisor(limits=limits, policy=policy)
    return supervisor.execute(exercise)


def check_runtime_status() -> Dict[str, Any]:
    """Ispeziona la disponibilità e lo stato di salute del runtime WebAssembly CPython WASI.

    Non esegue codice: controlla solo che wasmtime sia installato e che python.wasm
    e la libreria standard siano al loro posto. Utile per diagnosticare un'installazione
    (Codely non la usa: se il runtime manca, run() restituisce RUNTIME_UNAVAILABLE).

    Restituisce un dizionario contenente:
        - 'available': True se il binario python.wasm e la standard library sono pronti.
        - 'cpython_wasi_version': Versione di CPython compilata per WASI.
        - 'wasmtime_version': Versione del pacchetto Wasmtime installato.
        - 'status': 'OPERATIONAL' o 'UNAVAILABLE'.
    """
    try:
        info = find_wasi_runtime()
        return {
            "available": True,
            "cpython_wasi_version": info.python_version,
            "wasmtime_version": info.wasmtime_version,
            "wasm_path": str(info.wasm_path),
            "lib_path": str(info.lib_path),
            "status": "OPERATIONAL",
        }
    except RuntimeUnavailableError as e:
        return {
            "available": False,
            "error": str(e),
            "status": "UNAVAILABLE",
        }
    except Exception as e:
        return {
            "available": False,
            "error": str(e),
            "status": "ERROR",
        }
