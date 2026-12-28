"""Validazione sicura dei tipi di dati, serializzazione JSON e sanitizzazione dell'output.

Questo modulo definisce la whitelist dei tipi scambiabili con la sandbox e implementa
le funzioni di pulizia dell'output di testo prima che venga presentato all'utente.
"""

import json
import math
import re
from typing import Any, Dict, List, Optional, Set, Union

from .exceptions import SerializationError

# Espressione regolare per rimuovere le sequenze di escape ANSI (colori del terminale, riposizionamento cursore)
_ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")

# Espressione regolare per rimuovere caratteri di controllo non stampabili e potenzialmente dannosi
# Vengono preservati i caratteri di spaziatura standard: tab (\t), newline (\n), carriage return (\r)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")

AllowedPrimitive = Union[None, bool, int, float, str]
AllowedJson = Union[AllowedPrimitive, List[Any], Dict[str, Any]]


def sanitize_text(text: str, max_bytes: int = 32 * 1024) -> str:
    """Sanitizza e limita le stringhe di output catturate dal guest.

    Operazioni:
    1. Rimuove sequenze di escape ANSI (evita manomissioni visuali nella GUI).
    2. Rimuove byte nulli e caratteri di controllo non stampabili.
    3. Applica un troncamento di sicurezza se la lunghezza in byte supera max_bytes.
    """
    if not isinstance(text, str):
        return ""

    # 1. Rimuove sequenze ANSI
    text = _ANSI_ESCAPE_RE.sub("", text)

    # 2. Rimuove caratteri di controllo dannosi (es. null bytes, campanelli, backspace)
    text = _CONTROL_CHAR_RE.sub("", text)

    # 3. Troncamento sicuro su base byte (con codifica UTF-8 valida)
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) > max_bytes:
        truncated = encoded[:max_bytes].decode("utf-8", errors="ignore")
        return truncated + "\n[OUTPUT TRONCATO: Raggiunto il limite massimo di byte consentiti]"
    return text


def validate_json_value(
    val: Any,
    max_depth: int = 20,
    current_depth: int = 0,
    seen_ids: Optional[Set[int]] = None,
) -> None:
    """Convalida che un valore Python rispetti rigorosamente la whitelist dei tipi JSON consentiti.

    Tipi ammessi:
        - None
        - bool
        - int (con controllo su bit length ragionevoli)
        - float (devono essere finiti: NaN e Inf sono esplicitamente rifiutati)
        - str
        - list (controllo ricorsivo degli elementi)
        - dict (con chiavi che devono essere tassativamente stringhe)

    Solleva SerializationError se viene rilevato un tipo non autorizzato,
    un riferimento circolare o una profondità di annidamento eccessiva.
    """
    if seen_ids is None:
        seen_ids = set()

    # Protezione da stack overflow causato da strutture dati troppo annidate
    if current_depth > max_depth:
        raise SerializationError(
            f"Il valore supera la profondità massima di annidamento consentita ({max_depth})"
        )

    # Tipi primitivi base
    if val is None or isinstance(val, bool):
        return

    if isinstance(val, int):
        # In Python gli interi hanno precisione arbitraria; limitiamo a 2048 bit per evitare DoS
        if val.bit_length() > 2048:
            raise SerializationError("L'intero supera la lunghezza massima supportata (2048 bit)")
        return

    if isinstance(val, float):
        # Rifiuto esplicito di NaN e Infinity, che non hanno rappresentazione standard universale in JSON
        if math.isnan(val) or math.isinf(val):
            raise SerializationError(
                "I valori floating point non finiti (NaN, Infinity, -Infinity) non sono ammessi nel contratto didattico"
            )
        return

    if isinstance(val, str):
        return

    # Rilevamento dei riferimenti circolari (es. una lista che contiene se stessa)
    obj_id = id(val)
    if obj_id in seen_ids:
        raise SerializationError("Rilevato riferimento circolare all'interno della struttura dati")

    if isinstance(val, list):
        seen_ids.add(obj_id)
        try:
            for item in val:
                validate_json_value(item, max_depth, current_depth + 1, seen_ids)
        finally:
            seen_ids.remove(obj_id)
        return

    if isinstance(val, dict):
        seen_ids.add(obj_id)
        try:
            for k, v in val.items():
                if not isinstance(k, str):
                    raise SerializationError(
                        f"Le chiavi dei dizionari devono essere stringhe, trovato: {type(k).__name__}"
                    )
                validate_json_value(v, max_depth, current_depth + 1, seen_ids)
        finally:
            seen_ids.remove(obj_id)
        return

    # Qualsiasi altro tipo (funzioni, classi personalizzate, generatori, moduli) viene rifiutato
    raise SerializationError(
        f"Tipo di dato non supportato per la sandbox: {type(val).__name__}. "
        f"Sono ammessi solo None, bool, int, float, str, list e dict(str -> valore)."
    )


def safe_dumps(val: Any, max_bytes: int = 128 * 1024, max_depth: int = 20) -> str:
    """Serializza in modo sicuro un valore convalidato in una stringa JSON.

    Garantisce allow_nan=False per forzare la conformità allo standard JSON.
    """
    validate_json_value(val, max_depth=max_depth)
    try:
        raw_json = json.dumps(val, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError) as e:
        raise SerializationError(f"Impossibile serializzare il valore in formato JSON: {e}") from e

    # Verifica la dimensione in byte del JSON prodotto
    if len(raw_json.encode("utf-8")) > max_bytes:
        raise SerializationError(
            f"La dimensione del JSON serializzato ({len(raw_json)} byte) supera il limite di {max_bytes} byte"
        )
    return raw_json


def safe_loads(json_str: str, max_bytes: int = 128 * 1024, max_depth: int = 20) -> Any:
    """Deserializza e convalida ricorsivamente una stringa JSON.

    Solleva SerializationError se il JSON è malformato, supera i byte massimi
    o contiene tipi annidati non ammessi.
    """
    if len(json_str.encode("utf-8")) > max_bytes:
        raise SerializationError(f"Il payload JSON supera la dimensione massima di {max_bytes} byte")

    try:
        parsed = json.loads(json_str)
    except json.JSONDecodeError as e:
        raise SerializationError(f"Formato JSON non valido: {e}") from e

    validate_json_value(parsed, max_depth=max_depth)
    return parsed
