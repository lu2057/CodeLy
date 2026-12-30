# CodeLy

**Impara Python scrivendo codice, un giorno alla volta.**

CodeLy è un'app desktop con lezioni brevi, quiz e prove pratiche scritte da un'intelligenza artificiale. Il tuo codice viene eseguito in un ambiente isolato, quindi puoi sbagliare senza rischi per il computer.

![Il percorso delle lezioni con serie di giorni, XP e livello](assets/dashboard.png)

## Avvio dal codice

Servono Git e Python 3.13.

```bash
git clone https://github.com/lu2057/CodeLy.git
cd CodeLy
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m src.main
```

Su Windows cambiano solo due righe: `py -3.13 -m venv .venv` per creare l'ambiente e `.venv\Scripts\activate` per attivarlo.

Dalla seconda volta bastano l'attivazione dell'ambiente e `python -m src.main`.

## Avvio con l'eseguibile

Non serve installare Python. L'eseguibile è disponibile dalla versione 1.0, nella pagina [Releases](https://github.com/lu2057/CodeLy/releases).

**Windows:** scarica `CodeLy-windows.zip`, estrai tutto e apri `CodeLy.exe`. Se compare un avviso perché l'app non è firmata, scegli **Ulteriori informazioni** e poi **Esegui comunque**.

**Linux:** scarica `CodeLy-linux.tar.gz`, poi:

```bash
tar -xzf CodeLy-linux.tar.gz
./CodeLy/CodeLy
```

Lascia il programma nella sua cartella: ha bisogno dei file che ha accanto. 
I progressi sono nelle cartelle `data` e `_internal/data` dentro `CodeLy`: quando passi a una versione nuova, copiale entrambe negli stessi posti.

## Che cosa trovi nell'app

- **34 lezioni in 6 unità**, dalle variabili alla programmazione a oggetti. Ogni quiz si supera con il 75%.
- **Una sfida finale per ogni unità** e una prova del giorno, che insiste sugli argomenti in cui sbagli di più.
- **Un tutor AI** che ti dà un indizio, mai la soluzione.
- **XP, livelli e serie di giorni** per tenere il ritmo.

![Una prova pratica: testo, editor, risultati dei test e tutor AI](assets/prova.png)

## Come funziona

| Modulo | Che cosa fa |
|---|---|
| `UI` | Le pagine dell'app, in HTML e JavaScript dentro una finestra pywebview |
| `lessons` | Lezioni, quiz e correzione delle prove |
| `sandbox` | Controlla il codice e lo esegue in WebAssembly, senza rete né accesso ai tuoi file |
| `persistent_data` | Profili, XP, livelli e serie di giorni, in un database SQLite locale |
| `AI_engine` | Genera le prove e gli indizi tramite AnythingLLM |

Hai scritto un `while True` senza uscita? La sandbox lo ferma dopo circa 5 secondi e ti dice che cosa è successo.

**Senza AI** funzionano le lezioni, i quiz e le prove già generate. Per crearne di nuove servono internet e il server AI del progetto acceso.
(Puoi comunque altare le prove pratiche non generate, al costo di non guadagnare punti esperienza!)

**I tuoi progressi** restano sul computer. All'AI arrivano gli argomenti studiati, il livello, il testo della prova e il codice per cui serve un indizio, mai il nome del profilo.
