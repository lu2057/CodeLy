"""Analisi statica (AST) del codice dello studente: PRIMA difesa della sandbox.

Cos'è l'AST
-----------
``ast.parse(codice)`` trasforma il testo Python in un albero (Abstract Syntax Tree):
ogni istruzione o espressione diventa un "nodo" con un tipo preciso. Per esempio

    for x in numeri:
        totale += x

diventa un nodo ``ast.For`` che contiene un nodo ``ast.AugAssign``. Ogni nodo sa
anche a che riga si trova (``nodo.lineno``). Analizzare l'albero permette di capire
COSA fa il codice senza eseguirlo.

Cosa fa questo modulo
---------------------
1. Controlla la sintassi (se il codice non è Python valido, si ferma subito).
2. Cerca le cose "proibite e facilmente riconoscibili":
     - import di moduli non ammessi (os, sys, socket, subprocess, ...);
     - chiamate a built-in pericolose (open, eval, exec, __import__, ...);
     - accesso ad attributi "dunder" usati per uscire dalle sandbox Python
       (__class__, __subclasses__, __globals__, ...).
3. Controlla che siano presenti le PAROLE CHIAVE OBBLIGATORIE chieste
   dall'esercizio (``Challenge["required"]``, es. ["for", "def"]). Se ne manca
   una il codice viene bloccato, esattamente come se avesse usato un modulo proibito.
   Se la lista è vuota (o None) questo controllo non viene fatto.

A differenza della policy del motore (``engine/policy.py``), che si ferma al
PRIMO problema sollevando un'eccezione, qui si raccolgono TUTTI i problemi: così
lo studente li vede tutti insieme (è quello che chiede ``ISandbox.check``).

Perché non basta l'AST (difesa in profondità)
---------------------------------------------
Un controllo statico in Python si può aggirare: ad esempio costruendo il nome di
una funzione a runtime con stringhe concatenate. Per questo l'AST serve solo a
rispondere subito ai casi evidenti; il codice che lo supera viene comunque
eseguito dentro WebAssembly (vedi ``sandbox.py``), che è il vero confine di
sicurezza: lì dentro non esistono rete, processi o file dell'host.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Callable, Optional

from .engine.policy import DEFAULT_ALLOWED_MODULES, DEFAULT_DISALLOWED_BUILTINS

# =============================================================================
# Liste di sicurezza
# =============================================================================

# Moduli che lo studente PUÒ importare. Si usa la stessa lista del motore, così
# check() (questo file) e run() (policy del motore) non sono mai in disaccordo.
# Esempi: math, random, itertools, collections, ...
MODULI_AMMESSI: frozenset[str] = frozenset(DEFAULT_ALLOWED_MODULES)

# Built-in vietate. Si parte da quelle del motore (eval, exec, compile,
# __import__, breakpoint, open) e se ne aggiungono altre che negli esercizi
# didattici non servono e possono essere usate per aggirare i controlli:
#   - globals / locals / vars: danno accesso ai dizionari interni dei nomi;
#   - getattr / setattr / delattr: permettono di leggere attributi con un nome
#     costruito a runtime (es. getattr(x, "__cla" + "ss__")), aggirando i controlli sui dunder;
#   - input: il codice gira senza tastiera, l'esercizio riceve i dati come argomenti;
#   - exit / quit: terminerebbero l'interprete invece di restituire un valore.
BUILTIN_VIETATE: frozenset[str] = frozenset(DEFAULT_DISALLOWED_BUILTINS) | frozenset(
    {"globals", "locals", "vars", "getattr", "setattr", "delattr", "input", "exit", "quit"}
)

# Attributi "dunder" (doppio underscore) usati nelle tecniche classiche di evasione
# dalle sandbox Python, per esempio:  ().__class__.__bases__[0].__subclasses__()
# Lista presa dal motore alternativo AST_sandbox di CODELY-sbx (security_policy.py),
# che non è stato copiato in questo modulo.
ATTRIBUTI_DUNDER_VIETATI: frozenset[str] = frozenset(
    {
        "__class__",
        "__bases__",
        "__subclasses__",
        "__mro__",
        "__globals__",
        "__code__",
        "__closure__",
        "__builtins__",
        "__import__",
        "__loader__",
        "__spec__",
        "__dict__",
        "__reduce__",
        "__reduce_ex__",
    }
)

# Nomi speciali che non devono comparire nemmeno come semplice variabile
# (es. __builtins__["open"] darebbe accesso a open senza "chiamarla" per nome).
NOMI_VIETATI: frozenset[str] = frozenset({"__builtins__", "__loader__", "__spec__", "__import__"})

# Dimensione massima del codice (in byte), uguale al limite del motore (64 KB).
MAX_BYTE_CODICE: int = 64 * 1024


# =============================================================================
# Rappresentazione di un problema trovato
# =============================================================================

@dataclass(frozen=True)
class Problema:
    """Un singolo problema trovato nel codice.

    È una dataclass interna: non esce mai da questo modulo così com'è, perché
    l'interfaccia condivisa vuole stringhe (``SafetyReport["problems"]``).
    Tenere la riga separata dal testo serve a ``Sandbox.run()``, che deve
    restituire la riga come numero intero (``RunResult["error_line"]``).
    """

    riga: Optional[int]  # riga del codice in cui si trova il problema (None se non ha senso, es. costrutto mancante)
    messaggio: str       # descrizione leggibile dallo studente

    def testo(self) -> str:
        """Formato richiesto da models.py, es. "riga 1: import di 'os' non consentito"."""
        if self.riga is None:
            return self.messaggio
        return f"riga {self.riga}: {self.messaggio}"


# =============================================================================
# 1) Controlli di sicurezza: visitatore dell'albero
# =============================================================================

class _VisitatoreSicurezza(ast.NodeVisitor):
    """Percorre TUTTO l'albero e annota ogni violazione in ``self.problemi``.

    Come funziona ``ast.NodeVisitor``: chiamando ``visit(albero)`` la classe
    visita ogni nodo; per un nodo di tipo ``X`` chiama il metodo ``visit_X``
    se esiste. ``generic_visit(nodo)`` continua la visita sui nodi figli:
    va chiamato sempre, altrimenti il codice annidato (es. un import dentro
    una funzione) non verrebbe controllato.
    """

    def __init__(self) -> None:
        self.problemi: list[Problema] = []

    # -- import ---------------------------------------------------------------

    def visit_Import(self, nodo: ast.Import) -> None:
        """``import a, b.c``: ogni modulo importato deve essere nella lista dei moduli ammessi."""
        for alias in nodo.names:
            # "os.path" -> si controlla il modulo radice "os"
            radice = alias.name.split(".")[0]
            if radice not in MODULI_AMMESSI:
                self.problemi.append(Problema(nodo.lineno, f"import di '{alias.name}' non consentito"))
        self.generic_visit(nodo)

    def visit_ImportFrom(self, nodo: ast.ImportFrom) -> None:
        """``from a import b``: si controlla il modulo da cui si importa."""
        if nodo.level and nodo.level > 0:
            # "from . import x" (import relativo): non ha senso in un esercizio a file singolo.
            self.problemi.append(Problema(nodo.lineno, "import relativi non consentiti"))
        elif nodo.module:
            radice = nodo.module.split(".")[0]
            if radice not in MODULI_AMMESSI:
                self.problemi.append(Problema(nodo.lineno, f"import da '{nodo.module}' non consentito"))
        self.generic_visit(nodo)

    # -- chiamate a funzioni --------------------------------------------------

    def visit_Call(self, nodo: ast.Call) -> None:
        """Chiamata a funzione: blocca le built-in vietate, es. ``open("f.txt")``."""
        # nodo.func è "ciò che viene chiamato". Se è un semplice nome (ast.Name)
        # come in open(...), il nome è in nodo.func.id.
        if isinstance(nodo.func, ast.Name) and nodo.func.id in BUILTIN_VIETATE:
            self.problemi.append(
                Problema(nodo.lineno, f"uso della funzione '{nodo.func.id}()' non consentito")
            )
        self.generic_visit(nodo)

    # -- nomi e attributi -----------------------------------------------------

    def visit_Name(self, nodo: ast.Name) -> None:
        """Un nome usato da solo, es. ``f = eval`` (assegnare eval per chiamarla dopo con un altro nome)."""
        if nodo.id in NOMI_VIETATI:
            self.problemi.append(Problema(nodo.lineno, f"uso di '{nodo.id}' non consentito"))
        elif nodo.id in BUILTIN_VIETATE and not self._e_chiamata_diretta(nodo):
            # La chiamata diretta (eval(...)) è già segnalata da visit_Call: qui
            # prendiamo solo i "riferimenti" senza chiamata, per non contare due volte.
            self.problemi.append(Problema(nodo.lineno, f"uso di '{nodo.id}' non consentito"))
        self.generic_visit(nodo)

    def visit_Attribute(self, nodo: ast.Attribute) -> None:
        """Accesso ad attributo ``oggetto.nome``: blocca i dunder pericolosi, es. ``x.__class__``."""
        if nodo.attr in ATTRIBUTI_DUNDER_VIETATI:
            self.problemi.append(Problema(nodo.lineno, f"accesso all'attributo '{nodo.attr}' non consentito"))
        self.generic_visit(nodo)

    # -- supporto -------------------------------------------------------------

    def visit(self, nodo: ast.AST) -> None:
        """Come ``NodeVisitor.visit``, ma ricorda il nodo padre di ogni nodo.

        Serve a ``_e_chiamata_diretta``: per sapere se un nome è "quello che
        viene chiamato" bisogna guardare il nodo che lo contiene.
        """
        # Prima di visitare un nodo, si scrive in ogni figlio chi è il padre. Siccome la
        # visita scende dall'alto verso il basso, quando si arriva a un nodo il suo
        # _padre è già stato impostato.
        for figlio in ast.iter_child_nodes(nodo):
            figlio._padre = nodo  # type: ignore[attr-defined]  (attributo aggiunto da noi)
        super().visit(nodo)

    @staticmethod
    def _e_chiamata_diretta(nodo: ast.Name) -> bool:
        """True se ``nodo`` è il nome della funzione in una chiamata, es. ``eval`` in ``eval(x)``."""
        padre = getattr(nodo, "_padre", None)
        return isinstance(padre, ast.Call) and padre.func is nodo


# =============================================================================
# 2) Parole chiave / costrutti obbligatori
# =============================================================================

def _contiene(albero: ast.AST, *tipi: type) -> bool:
    """True se nell'albero esiste almeno un nodo di uno dei tipi indicati."""
    return any(isinstance(nodo, tipi) for nodo in ast.walk(albero))


def _contiene_se(albero: ast.AST, condizione: Callable[[ast.AST], bool]) -> bool:
    """True se almeno un nodo dell'albero soddisfa la condizione."""
    return any(condizione(nodo) for nodo in ast.walk(albero))


def _ha_ricorsione(albero: ast.AST) -> bool:
    """True se almeno una funzione chiama sé stessa per nome (ricorsione diretta).

    Per ogni ``def nome(...)`` si cerca, DENTRO il suo corpo, una chiamata ``nome(...)``.
    Limite noto: la ricorsione indiretta (a chiama b che chiama a) non viene riconosciuta.
    """
    for funzione in ast.walk(albero):
        if isinstance(funzione, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for nodo in ast.walk(funzione):
                if (
                    isinstance(nodo, ast.Call)
                    and isinstance(nodo.func, ast.Name)
                    and nodo.func.id == funzione.name
                ):
                    return True
    return False


def _ha_operatore_confronto(albero: ast.AST, *operatori: type) -> bool:
    """True se esiste un confronto (ast.Compare) che usa uno degli operatori indicati (es. ast.In)."""
    return _contiene_se(
        albero,
        lambda n: isinstance(n, ast.Compare) and any(isinstance(op, operatori) for op in n.ops),
    )


def _ha_operatore_booleano(albero: ast.AST, operatore: type) -> bool:
    """True se esiste un'espressione ``a and b`` / ``a or b`` con l'operatore indicato."""
    return _contiene_se(albero, lambda n: isinstance(n, ast.BoolOp) and isinstance(n.op, operatore))


# Il nodo TryStar ("except*") esiste solo da Python 3.11: con getattr evitiamo
# un errore se l'adattatore gira su Python 3.10.
_TIPI_TRY: tuple[type, ...] = tuple(t for t in (ast.Try, getattr(ast, "TryStar", None)) if t is not None)


# Tabella delle parole chiave riconosciute.
# Chiave  -> (descrizione per lo studente, funzione che riceve l'albero e dice se il costrutto c'è).
# Per aggiungere una parola chiave basta aggiungere una riga qui.
COSTRUTTI: dict[str, tuple[str, Callable[[ast.AST], bool]]] = {
    # --- parole chiave Python: cicli e condizioni ---
    "for": ("ciclo for", lambda t: _contiene(t, ast.For, ast.AsyncFor)),
    "while": ("ciclo while", lambda t: _contiene(t, ast.While)),
    # "if" accetta sia l'istruzione if sia l'espressione "a if c else b"
    "if": ("istruzione if", lambda t: _contiene(t, ast.If, ast.IfExp)),
    # Nell'AST "elif" e "else: if" sono identici: si riconosce un If dentro il ramo else di un altro If.
    "elif": (
        "ramo elif",
        lambda t: _contiene_se(
            t, lambda n: isinstance(n, ast.If) and len(n.orelse) == 1 and isinstance(n.orelse[0], ast.If)
        ),
    ),
    # "else" può comparire dopo if, for, while e try: in tutti i casi finisce in "orelse".
    "else": (
        "ramo else",
        lambda t: _contiene_se(t, lambda n: isinstance(n, (ast.If, ast.For, ast.While, *_TIPI_TRY)) and bool(getattr(n, "orelse", None))),
    ),
    "break": ("istruzione break", lambda t: _contiene(t, ast.Break)),
    "continue": ("istruzione continue", lambda t: _contiene(t, ast.Continue)),
    "pass": ("istruzione pass", lambda t: _contiene(t, ast.Pass)),
    # --- funzioni e classi ---
    "def": ("definizione di funzione (def)", lambda t: _contiene(t, ast.FunctionDef, ast.AsyncFunctionDef)),
    "return": ("istruzione return", lambda t: _contiene(t, ast.Return)),
    "lambda": ("funzione lambda", lambda t: _contiene(t, ast.Lambda)),
    "yield": ("istruzione yield", lambda t: _contiene(t, ast.Yield, ast.YieldFrom)),
    "class": ("definizione di classe (class)", lambda t: _contiene(t, ast.ClassDef)),
    "global": ("istruzione global", lambda t: _contiene(t, ast.Global)),
    "nonlocal": ("istruzione nonlocal", lambda t: _contiene(t, ast.Nonlocal)),
    # --- eccezioni ---
    "try": ("blocco try", lambda t: _contiene(t, *_TIPI_TRY)),
    "except": ("blocco except", lambda t: _contiene(t, ast.ExceptHandler)),
    "finally": ("blocco finally", lambda t: _contiene_se(t, lambda n: isinstance(n, _TIPI_TRY) and bool(getattr(n, "finalbody", None)))),
    "raise": ("istruzione raise", lambda t: _contiene(t, ast.Raise)),
    "assert": ("istruzione assert", lambda t: _contiene(t, ast.Assert)),
    # --- altre istruzioni ---
    "import": ("istruzione import", lambda t: _contiene(t, ast.Import, ast.ImportFrom)),
    "with": ("blocco with", lambda t: _contiene(t, ast.With, ast.AsyncWith)),
    "del": ("istruzione del", lambda t: _contiene(t, ast.Delete)),
    # --- operatori ---
    "and": ("operatore and", lambda t: _ha_operatore_booleano(t, ast.And)),
    "or": ("operatore or", lambda t: _ha_operatore_booleano(t, ast.Or)),
    "not": ("operatore not", lambda t: _contiene_se(t, lambda n: isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not))),
    "in": ("operatore in", lambda t: _ha_operatore_confronto(t, ast.In, ast.NotIn)),
    "is": ("operatore is", lambda t: _ha_operatore_confronto(t, ast.Is, ast.IsNot)),
    # --- costrutti che non sono parole chiave Python ma sono utili negli esercizi ---
    "recursion": ("ricorsione (una funzione che chiama sé stessa)", _ha_ricorsione),
    "ricorsione": ("ricorsione (una funzione che chiama sé stessa)", _ha_ricorsione),
    "list_comprehension": ("list comprehension", lambda t: _contiene(t, ast.ListComp)),
    "dict_comprehension": ("dict comprehension", lambda t: _contiene(t, ast.DictComp)),
    "set_comprehension": ("set comprehension", lambda t: _contiene(t, ast.SetComp)),
    "generator": ("generator expression", lambda t: _contiene(t, ast.GeneratorExp)),
    "f-string": ("f-string", lambda t: _contiene(t, ast.JoinedStr)),
}


def _usa_nome(albero: ast.AST, nome: str) -> bool:
    """True se il codice usa ``nome`` come variabile/funzione o come attributo.

    Esempi: "range" trova ``range(10)``; "append" trova ``lista.append(3)``.
    """
    return _contiene_se(
        albero,
        lambda n: (isinstance(n, ast.Name) and n.id == nome) or (isinstance(n, ast.Attribute) and n.attr == nome),
    )


def controlla_obbligatori(albero: ast.AST, required: Optional[list[str]]) -> list[Problema]:
    """Controlla che il codice contenga tutte le parole chiave della lista ``required``.

    Regole per ogni stringa della lista:
    1. Se è nella tabella COSTRUTTI (es. "for", "while", "recursion") si controlla il costrutto.
    2. Altrimenti, se è un nome Python valido (es. "range", "len", "append"), si
       controlla che il codice usi quel nome. Così l'esercizio può chiedere anche
       l'uso di una funzione specifica senza modificare questo file.
    3. Altrimenti (es. "ciclo for", stringa vuota) la parola non è riconosciuta: viene
       segnalata come problema, così l'errore nell'esercizio si nota subito invece
       di far passare il codice senza controllo.

    Se ``required`` è vuota o None non si controlla nulla e si restituisce [].
    """
    if not required:
        return []

    problemi: list[Problema] = []
    for voce in required:
        # Accettiamo solo stringhe: l'esercizio arriva da JSON generato dall'AI e va verificato.
        if not isinstance(voce, str):
            problemi.append(Problema(None, f"parola chiave obbligatoria non valida: {voce!r}"))
            continue

        chiave = voce.strip()
        # Si prova prima la chiave esatta ("True" e "true" sono diversi), poi in minuscolo
        # (così "For" o "RECURSION" funzionano lo stesso).
        costrutto = COSTRUTTI.get(chiave) or COSTRUTTI.get(chiave.lower())

        if costrutto is not None:
            descrizione, presente = costrutto
            if not presente(albero):
                problemi.append(Problema(None, f"costrutto obbligatorio mancante: '{chiave}' ({descrizione})"))
        elif chiave.isidentifier():
            if not _usa_nome(albero, chiave):
                problemi.append(Problema(None, f"costrutto obbligatorio mancante: '{chiave}'"))
        else:
            problemi.append(Problema(None, f"parola chiave obbligatoria non riconosciuta: '{voce}'"))
    return problemi


# =============================================================================
# 3) Funzione principale del modulo
# =============================================================================

def analizza_codice(codice: str, required: Optional[list[str]] = None) -> list[Problema]:
    """Esegue TUTTI i controlli statici e restituisce la lista dei problemi.

    Lista vuota = il codice si può eseguire.

    Args:
        codice: codice Python scritto dallo studente.
        required: parole chiave obbligatorie (``Challenge["required"]``); vuota o None = nessun controllo.

    Ordine dei controlli:
        1. tipo e dimensione del codice;
        2. sintassi: se il codice non è valido ci si ferma qui, perché senza albero
           non si può controllare altro;
        3. sicurezza (import, built-in, dunder);
        4. parole chiave obbligatorie.
    """
    # 1. Il codice deve essere una stringa di dimensione ragionevole.
    if not isinstance(codice, str):
        return [Problema(None, "il codice deve essere una stringa")]
    if len(codice.encode("utf-8", errors="replace")) > MAX_BYTE_CODICE:
        return [Problema(None, f"il codice supera la dimensione massima di {MAX_BYTE_CODICE // 1024} KB")]

    # 2. Sintassi. ast.parse NON esegue il codice: lo trasforma soltanto in albero.
    try:
        albero = ast.parse(codice, filename="<studente>")
    except SyntaxError as errore:
        # errore.lineno = riga dell'errore, errore.msg = descrizione di Python (in inglese)
        return [Problema(errore.lineno, f"errore di sintassi: {errore.msg}")]
    except ValueError as errore:
        # Succede per esempio se il codice contiene il carattere nullo "\0".
        return [Problema(None, f"codice non valido: {errore}")]

    # 3. Sicurezza: il visitatore percorre tutto l'albero e raccoglie le violazioni.
    visitatore = _VisitatoreSicurezza()
    visitatore.visit(albero)
    problemi = list(visitatore.problemi)

    # 4. Parole chiave obbligatorie.
    problemi.extend(controlla_obbligatori(albero, required))

    # Ordiniamo per riga (i problemi senza riga, cioè i costrutti mancanti, in fondo)
    # così lo studente li legge nello stesso ordine del suo codice.
    problemi.sort(key=lambda p: (p.riga is None, p.riga or 0))
    return problemi
