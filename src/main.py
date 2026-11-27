"""Avvio di Codely: crea i moduli, li collega e apre la finestra pywebview.
 
Cosa fa questo file
-------------------
1. Crea un oggetto per ogni modulo di backend (sandbox, lessons, gamification, ai).
2. Li collega tra loro passando le dipendenze nel costruttore
   (es. lessons riceve la sandbox: Lessons(sandbox)).
3. Apre la finestra dell'app con pywebview, che carica la UI (HTML/JS) e le
   rende accessibili i moduli tramite window.pywebview.api.
 
Perché è l'unico posto in cui si scelgono le classi vere
--------------------------------------------------------
È l'unico file che sceglie le classi vere. Finché un modulo non è su dev si
usa il suo Fake; quando è pronto si cambia solo la sua riga.
Grazie a questo nessun modulo importa gli altri: per passare da un Fake alla
versione vera (o tornare indietro se qualcosa si rompe) basta modificare una
riga qui, senza toccare il codice dei moduli né quello della UI.
 
Esempio, quando la sandbox vera è pronta:
    from src.modules.sandbox.sandbox import Sandbox
    ...
    self._sandbox = Sandbox()          # al posto di FakeSandbox()
 
Come si avvia
-------------
Avvio dalla cartella principale del repo:  python -m src.main
(serve "pip install -r requirements.txt" ed esiste src/modules/UI/index.html)
"""
 
from pathlib import Path
 
import webview  # pip install pywebview
 
# Versioni finte dei moduli: si sostituiscono una alla volta con quelle vere
# importate da src.modules.<modulo>.
from src.shared.fakes import FakeAIEngine, FakeGamification, FakeLessons, FakeSandbox
 
# Pagina iniziale della UI. Il percorso è calcolato a partire da questo file,
# così funziona da qualunque cartella si lanci il programma.
UI_INDEX = Path(__file__).parent / "modules" / "UI" / "index.html"
 
 
class Backend:
    """Oggetto passato a pywebview. Da JS:
        window.pywebview.api.lessons.<metodo>(...)
        window.pywebview.api.gamification.<metodo>(...)
        window.pywebview.api.ai.<metodo>(...)
    La sandbox resta privata (_sandbox): la usa solo lessons.
 
    pywebview rende visibili a JavaScript tutti gli attributi pubblici di
    questo oggetto (e i loro metodi). Per questo:
    - lessons, gamification e ai sono pubblici: la UI li chiama direttamente;
    - _sandbox inizia con "_" e resta nascosto: non deve essere chiamato dalla UI.
    """
 
    def __init__(self) -> None:
        # L'ordine conta: un modulo va creato prima di chi lo usa
        # (la sandbox prima di lessons, che la riceve nel costruttore).
        self._sandbox = FakeSandbox()                    # -> Sandbox()            da src.modules.sandbox
        self.lessons = FakeLessons(self._sandbox)        # -> Lessons(self._sandbox) da src.modules.lessons
        self.gamification = FakeGamification()          # -> Gamification()       da src.modules.persistent_data
        self.ai = FakeAIEngine()                         # -> AIEngine()           da src.modules.AI_engine
 
 
def main() -> None:
    """Crea la finestra dell'app e avvia pywebview."""
    # js_api: l'oggetto i cui metodi la UI può chiamare con window.pywebview.api.
    # width/height: dimensione iniziale della finestra (minimo previsto 1280x720).
    webview.create_window("Codely", str(UI_INDEX), js_api=Backend(), width=1280, height=800)
    # Avvia l'interfaccia grafica; la funzione ritorna solo quando la finestra viene chiusa.
    webview.start()
 
 
# Eseguito solo quando il file viene avviato (python -m src.main),
# non quando viene importato da un altro file (es. nei test).
if __name__ == "__main__":
    main()
 