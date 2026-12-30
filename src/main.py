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
import sys
import webview  # pip install pywebview
 
# Moduli di backend 
from src.modules.AI_engine.ai_engine import AIEngine
from src.modules.lessons.lessons import Lessons
from src.modules.persistent_data.gamification import Course, SQLiteGamification
from src.modules.sandbox.sandbox import Sandbox 
# Pagina iniziale della UI. Il percorso è calcolato a partire da questo file,
# così funziona da qualunque cartella si lanci il programma.
UI_INDEX = Path(__file__).parent / "modules" / "UI" / "index.html"
# Database degli utenti: cartella data/ del repo, ignorata da git
DB_PATH = Path(__file__).parent.parent / "data" / "codely.db"
 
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
        self._sandbox = Sandbox()
        self.lessons = Lessons(self._sandbox)
        # Creazione del corso basato sui moduli disponibili
        corso: Course = [{"module_id": m["id"], "required_items": [m["final_challenge_id"]]}
                 for m in self.lessons.get_modules("python", [])]
        self.gamification = SQLiteGamification(DB_PATH, course=corso)
        self.ai = AIEngine()
 
def crea_voce_menu() -> None:
    """Su Linux la barra delle applicazioni prende l'icona da un file .desktop.

    Riscritto a ogni avvio dell'eseguibile: resta giusto anche se la cartella viene spostata.
    """
    if sys.platform != "linux" or not getattr(sys, "frozen", False):
        return
    cartella = Path.home() / ".local/share/applications"
    try:
        cartella.mkdir(parents=True, exist_ok=True)
        (cartella / "CodeLy.desktop").write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=CodeLy\n"
            f'Exec="{sys.executable}"\n'
            f"Icon={UI_INDEX.parent / 'icona.png'}\n"
            "StartupWMClass=CodeLy\n"
            "Categories=Education;\n",
            encoding="utf-8",
        )
    except OSError:
        pass  # senza voce di menu l'app funziona lo stesso
 
def main() -> None:
    """Crea la finestra dell'app e avvia pywebview."""
    crea_voce_menu()
    # js_api: l'oggetto i cui metodi la UI può chiamare con window.pywebview.api.
    # width/height: dimensione iniziale della finestra (minimo previsto 1280x720).
    webview.create_window("Codely", str(UI_INDEX), js_api=Backend(), width=1280, height=800)
    # Avvia l'interfaccia grafica; la funzione ritorna solo quando la finestra viene chiusa.
    webview.start(icon=str(UI_INDEX.parent / "icona.ico"))
 
 
# Eseguito solo quando il file viene avviato (python -m src.main),
# non quando viene importato da un altro file (es. nei test).
if __name__ == "__main__":
    # Dentro un eseguibile PyInstaller il supervisore della sandbox rilancia questo
    # stesso programma con "--sandbox-worker": in quel caso qui parte il worker e il
    # processo termina, senza aprire la finestra. Da sorgente non fa nulla.
    from src.modules.sandbox.sandbox import avvia_worker_se_richiesto
    avvia_worker_se_richiesto()
    main()
 