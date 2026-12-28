"""Analisi statica del codice sorgente e applicazione delle policy didattiche tramite AST.

Questo modulo implementa un pre-filtro pedagogico prima di avviare il runtime WebAssembly.

NOTA CRUCIALE SULL'ARCHITETTURA DI SICUREZZA:
L'analisi AST è esclusivamente un supporto didattico per guidare gli studenti ed
evitare errori ovvi o costrutti non conformi all'esercizio.
NON costituisce il confine primario di sicurezza del sistema. La vera separazione
di sicurezza è garantita a livello hardware/runtime da WebAssembly (Wasmtime e WASI).
Anche se un utente aggira i controlli AST con codice dinamico, il runtime WASM
impedisce accessi non autorizzati a file, processi o rete.

RAPPORTO CON ../ast_checker.py (il controllo AST di Codely):
In Codely il codice passa da DUE controlli AST:
1. ast_checker.analizza_codice() nell'adattatore: più severo (vieta anche getattr,
   globals, attributi come __class__, ...), raccoglie TUTTI i problemi e controlla le
   parole chiave obbligatorie. È quello che lo studente vede.
2. validate_source_policy() qui, dentro execute_code(): si ferma al primo problema
   (solleva un'eccezione). Le liste DEFAULT_ALLOWED_MODULES e DEFAULT_DISALLOWED_BUILTINS
   sono le stesse usate da ast_checker, quindi in pratica qui arriva solo codice già
   approvato; questo controllo serve soprattutto a verificare che la funzione richiesta
   sia definita (require_function_definition) prima di avviare WebAssembly.
"""

import ast
from dataclasses import dataclass, field
from typing import Optional, Set

from .exceptions import (
    InvalidRequestError,
    SecurityPolicyError,
)

# Moduli algoritmici standard della libreria standard Python ammessi negli esercizi didattici
DEFAULT_ALLOWED_MODULES: Set[str] = {
    "math",
    "random",
    "statistics",
    "itertools",
    "functools",
    "collections",
    "re",
    "heapq",
    "bisect",
    "string",
    "json",
    "copy",
    "decimal",
    "fractions",
    "operator",
    "typing",
}

# Funzioni built-in non didattiche o pericolose che gli studenti non dovrebbero usare
DEFAULT_DISALLOWED_BUILTINS: Set[str] = {
    "eval",
    "exec",
    "compile",
    "__import__",
    "breakpoint",
    "open",
}


@dataclass(frozen=True)
class PolicyConfig:
    """Configurazione della policy didattica applicata all'Abstract Syntax Tree (AST)."""

    # Se False, i controlli AST vengono disabilitati (utile per test di penetrazione WASM puri)
    enabled: bool = True

    # Insieme dei nomi di modulo che è permesso importare nell'esercizio
    allowed_modules: Set[str] = field(default_factory=lambda: set(DEFAULT_ALLOWED_MODULES))

    # Insieme dei nomi di built-in esplicitamente proibiti
    disallowed_builtins: Set[str] = field(default_factory=lambda: set(DEFAULT_DISALLOWED_BUILTINS))

    # Se True, permette l'uso di eval() ed exec()
    allow_dynamic_exec: bool = False

    # Se True, richiede che il codice definisca obbligatoriamente la funzione richiesta
    require_function_definition: bool = True


class _PedagogicalAstVisitor(ast.NodeVisitor):
    """Visitatore dell'albero sintattico (AST) per verificare le regole didattiche.

    ast.NodeVisitor chiama visit_<TipoNodo> per ogni nodo dell'albero; generic_visit()
    prosegue sui nodi figli. Alla prima violazione solleva SecurityPolicyError, quindi
    la visita si interrompe (a differenza di ast_checker, che raccoglie tutti i problemi).
    Se config.enabled è False i metodi visit_Import/ImportFrom/Call ritornano subito
    senza controllare (e senza visitare i figli).
    """

    def __init__(self, config: PolicyConfig, target_function: str) -> None:
        self.config = config
        self.target_function = target_function
        self.found_target_function = False

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        # Verifica se la funzione definita corrisponde a quella attesa dall'esercizio
        if node.name == self.target_function:
            self.found_target_function = True
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        if node.name == self.target_function:
            self.found_target_function = True
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        # Ispeziona le istruzioni del tipo 'import math, os'
        if not self.config.enabled:
            return
        for alias in node.names:
            root_mod = alias.name.split(".")[0]
            if root_mod not in self.config.allowed_modules:
                raise SecurityPolicyError(
                    f"L'importazione del modulo '{alias.name}' non è consentita in questo esercizio. "
                    f"Moduli ammessi: {', '.join(sorted(self.config.allowed_modules))}"
                )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        # Ispeziona le istruzioni del tipo 'from os import path'
        if not self.config.enabled:
            return
        if node.module:
            root_mod = node.module.split(".")[0]
            if root_mod not in self.config.allowed_modules:
                raise SecurityPolicyError(
                    f"L'importazione dal modulo '{node.module}' non è consentita in questo esercizio. "
                    f"Moduli ammessi: {', '.join(sorted(self.config.allowed_modules))}"
                )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        # Rileva chiamate esplicite a funzioni built-in vietate come eval(), exec() o open()
        if not self.config.enabled:
            return
        if isinstance(node.func, ast.Name):
            func_name = node.func.id
            if not self.config.allow_dynamic_exec and func_name in self.config.disallowed_builtins:
                raise SecurityPolicyError(
                    f"L'uso della funzione built-in '{func_name}()' non è consentito negli esercizi didattici. "
                    f"Risolvi l'esercizio utilizzando la logica algoritmica standard."
                )
        self.generic_visit(node)


def validate_source_policy(
    source_code: str,
    function_name: str,
    config: Optional[PolicyConfig] = None,
    max_source_bytes: int = 64 * 1024,
) -> ast.AST:
    """Esegue la validazione pre-flight completa del sorgente Python.

    Fasi:
    1. Controllo di codifica UTF-8 e lunghezza massima in byte.
    2. Parsing sintattico con ast.parse: errori di sintassi vengono bloccati prima di avviare WASM.
    3. Ispezione dei nodi AST con _PedagogicalAstVisitor (moduli e built-in ammessi).
    4. Verifica della presenza della funzione richiesta.

    Restituisce l'albero AST se tutto è in regola.
    Solleva:
        InvalidRequestError: codice non valido, troppo lungo, con errori di sintassi
            (la riga è in e.details["lineno"]) o senza la funzione richiesta.
            Il supervisore la trasforma nello stato SYNTAX_ERROR.
        SecurityPolicyError: import o built-in vietati -> stato SECURITY_POLICY_REJECTED.
    """
    if config is None:
        config = PolicyConfig()

    # 1. Verifica stringa e codifica UTF-8
    if not isinstance(source_code, str):
        raise InvalidRequestError("Il codice sorgente deve essere una stringa")

    try:
        encoded = source_code.encode("utf-8")
    except UnicodeEncodeError as e:
        raise InvalidRequestError(f"Il codice sorgente non contiene caratteri UTF-8 validi: {e}") from e

    if len(encoded) > max_source_bytes:
        raise InvalidRequestError(
            f"Il codice sorgente supera la dimensione massima consentita di {max_source_bytes} byte "
            f"(dimensione effettiva: {len(encoded)} byte)"
        )

    # 2. Parsing sintattico: rileva SyntaxError senza avviare il runtime
    try:
        tree = ast.parse(source_code, filename="<esercizio>")
    except SyntaxError as e:
        raise InvalidRequestError(
            f"Errore di sintassi alla riga {e.lineno}, colonna {e.offset}: {e.msg}",
            details={"lineno": e.lineno, "offset": e.offset, "text": e.text},
        ) from e

    # 3. Ispezione della policy didattica
    visitor = _PedagogicalAstVisitor(config, function_name)
    visitor.visit(tree)

    # 4. Verifica che la funzione target sia stata effettivamente definita
    if config.require_function_definition and not visitor.found_target_function:
        raise InvalidRequestError(
            f"La funzione richiesta '{function_name}' non è stata definita all'interno del codice inviato"
        )

    return tree
