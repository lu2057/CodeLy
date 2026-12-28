"""Definizione e convalida dei limiti di esecuzione e budget di risorse.

Questo modulo definisce la classe ExecutionLimits, che racchiude tutte le soglie
di sicurezza utilizzate per contenere l'esecuzione all'interno della sandbox WASM.
I controlli in __post_init__ impediscono configurazioni pericolose o tentativi di
escalation dei budget di risorse.

I valori scritti qui sotto sono i DEFAULT del motore. Codely non li modifica in questo
file: ``sandbox.py`` crea il proprio ExecutionLimits con timeout 6s, memoria 128MB e
50 miliardi di istruzioni (vedi le costanti all'inizio di sandbox.py).
"""

from dataclasses import dataclass
from typing import Optional

from .exceptions import InvalidRequestError


@dataclass(frozen=True)
class ExecutionLimits:
    """Configurazione immutabile dei vincoli e delle risorse assegnate alla sandbox.

    Ogni parametro è convalidato all'istanziazione per garantire che rimanga
    all'interno di soglie minime e massime ragionevoli.
    """

    # Limite temporale reale (wall-clock): watchdog esterno sul processo worker
    wall_timeout_seconds: float = 5.0

    # Budget di istruzioni WebAssembly (Fuel): blocca loop infiniti in modo deterministico
    # (lo stesso codice consuma sempre lo stesso fuel, su qualsiasi computer).
    # None = nessun limite di istruzioni (resta solo il timeout).
    # Misure fatte per Codely: l'avvio di CPython consuma circa 0,27 miliardi di istruzioni
    # e la velocità è di circa 7 miliardi al secondo, quindi questo default (2 miliardi)
    # ferma il codice dopo circa mezzo secondo. Codely usa 50 miliardi (sandbox.py).
    fuel_limit: Optional[int] = 2_000_000_000

    # Memoria lineare WebAssembly: CPython WASI richiede ~22MB minimi per l'interprete;
    # 64MB offrono ampio spazio per strutture dati didattiche bloccando memory exhaustion.
    # Codely usa 128MB (requisito RS-NF-SBX-1.2, vedi sandbox.py).
    max_guest_memory_bytes: int = 64 * 1024 * 1024

    # Dimensione massima del sorgente Python dell'utente (64 KB)
    max_source_bytes: int = 64 * 1024

    # Dimensione massima dell'intero payload della richiesta JSON (128 KB)
    max_input_bytes: int = 128 * 1024

    # Tetto massimo ai byte catturati su stdout (32 KB): previene attacchi di output flooding
    max_stdout_bytes: int = 32 * 1024

    # Tetto massimo ai byte catturati su stderr (32 KB)
    max_stderr_bytes: int = 32 * 1024

    # Dimensione massima della risposta JSON serializzata (64 KB)
    max_result_bytes: int = 64 * 1024

    # Numero massimo di casi di test per singolo esercizio
    max_test_cases: int = 50

    # Profondità massima di annidamento delle strutture dati JSON (protezione da stack overflow)
    max_nesting_depth: int = 20

    # Spazio disco massimo concesso all'area scratch temporanea isolata (5 MB)
    max_scratch_bytes: int = 5 * 1024 * 1024

    # Numero massimo di esecuzioni contemporanee consentite sull'host.
    # ATTENZIONE: viene validato e inviato al worker, ma il semaforo che limita davvero
    # le esecuzioni contemporanee (_CONCURRENCY_SEMAPHORE in supervisor.py) è fisso a 32
    # e non legge questo valore. In Codely non è un problema: lo studente esegue un
    # codice alla volta.
    max_concurrent_executions: int = 4

    def __post_init__(self) -> None:
        """Convalida difensiva di tutti i limiti numerici."""
        # Timeout reale: non meno di 0.1s né più di 60s
        if not (0.1 <= self.wall_timeout_seconds <= 60.0):
            raise InvalidRequestError(
                f"wall_timeout_seconds deve essere compreso tra 0.1 e 60.0 s, ricevuto: {self.wall_timeout_seconds}"
            )

        # Budget fuel: se attivo, deve essere sufficiente per il boot dell'interprete (almeno 100k)
        if self.fuel_limit is not None and not (100_000 <= self.fuel_limit <= 100_000_000_000):
            raise InvalidRequestError(
                f"fuel_limit deve essere compreso tra 100,000 e 100,000,000,000 o None, ricevuto: {self.fuel_limit}"
            )

        # Memoria lineare WASM: CPython WASI fallisce l'istanziazione se assegnata < 24MB
        min_memory = 24 * 1024 * 1024
        max_memory = 512 * 1024 * 1024
        if not (min_memory <= self.max_guest_memory_bytes <= max_memory):
            raise InvalidRequestError(
                f"max_guest_memory_bytes deve essere compreso tra {min_memory} e {max_memory} byte, "
                f"ricevuto: {self.max_guest_memory_bytes}"
            )

        if not (1 <= self.max_source_bytes <= 1024 * 1024):
            raise InvalidRequestError(
                f"max_source_bytes deve essere compreso tra 1 e 1,048,576 byte, ricevuto: {self.max_source_bytes}"
            )

        if not (1024 <= self.max_input_bytes <= 2 * 1024 * 1024):
            raise InvalidRequestError(
                f"max_input_bytes deve essere compreso tra 1KB e 2MB, ricevuto: {self.max_input_bytes}"
            )

        if not (128 <= self.max_stdout_bytes <= 1024 * 1024):
            raise InvalidRequestError(
                f"max_stdout_bytes deve essere compreso tra 128 e 1,048,576 byte, ricevuto: {self.max_stdout_bytes}"
            )

        if not (128 <= self.max_stderr_bytes <= 1024 * 1024):
            raise InvalidRequestError(
                f"max_stderr_bytes deve essere compreso tra 128 e 1,048,576 byte, ricevuto: {self.max_stderr_bytes}"
            )

        if not (1024 <= self.max_result_bytes <= 2 * 1024 * 1024):
            raise InvalidRequestError(
                f"max_result_bytes deve essere compreso tra 1KB e 2MB, ricevuto: {self.max_result_bytes}"
            )

        if not (1 <= self.max_test_cases <= 200):
            raise InvalidRequestError(
                f"max_test_cases deve essere compreso tra 1 e 200, ricevuto: {self.max_test_cases}"
            )

        if not (1 <= self.max_nesting_depth <= 100):
            raise InvalidRequestError(
                f"max_nesting_depth deve essere compreso tra 1 e 100, ricevuto: {self.max_nesting_depth}"
            )

        if not (0 <= self.max_scratch_bytes <= 50 * 1024 * 1024):
            raise InvalidRequestError(
                f"max_scratch_bytes deve essere compreso tra 0 e 50MB, ricevuto: {self.max_scratch_bytes}"
            )

        if not (1 <= self.max_concurrent_executions <= 32):
            raise InvalidRequestError(
                f"max_concurrent_executions deve essere compreso tra 1 e 32, ricevuto: {self.max_concurrent_executions}"
            )
