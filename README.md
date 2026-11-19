# CodeLy
# Codely - Guida al Flusso di Lavoro Git

Questo repository utilizza una struttura a branch per mantenere il codice stabile e facilitare il lavoro parallelo sui vari moduli.

## Struttura dei Branch

•  *main: Codice stabile e pronto per il rilascio. **Non modificare direttamente.*
•  *dev*: Branch di sviluppo principale in cui convergono tutte le funzionalità completate.
•  *[modulo]*: Branch dedicati allo sviluppo delle singole funzionalità (es. UI, sandbox, ecc.), creati a partire da dev.

---

## 1. Prima di iniziare a lavorare (Sincronizzazione)

Ogni volta che inizi a lavorare, assicurati di avere le ultime modifiche condivise dal team (es. file di interfacce o configurazioni comuni) riallineando il tuo branch [modulo] all'ultimo commit di dev:

```bash
# 1. Aggiorna la copia locale di dev
git checkout dev
git pull origin dev

# 2. Spostati sul tuo branch e riallinea la base con rebase
git checkout [modulo]
git rebase dev
```

*(Nota: se avevi già caricato il tuo branch su GitHub prima del rebase, al successivo push dovrai usare `git push --force-with-lease`).*

---

## 2. Sviluppo quotidiano sul proprio `[modulo]`

Lavora sempre all'interno del branch assegnato al tuo modulo. Controlla in qualsiasi momento su quale branch ti trovi con `git branch`.

```bash
# Salva le modifiche in locale
git add .
git commit -m "Descrizione chiara della modifica"

# Invia le modifiche sul tuo branch remoto
git push origin [modulo]
```

---

## 3. Come inviare a dev SOLO un file condiviso (senza il resto del lavoro)

Se durante lo sviluppo crei o modifichi un file condiviso (es. interfacce, modelli comuni, configurazioni) che serve subito a tutto il team, *non fare PR dal tuo branch [modulo]* altrimenti porteresti su dev anche il tuo codice incompleto. Isola il file creando un mini-branch temporaneo:

```bash
# 1. Parti da dev aggiornato (salva prima eventuali modifiche in corso sul tuo branch)
git checkout dev
git pull origin dev

# 2. Crea un branch temporaneo dedicato solo a questa modifica
git checkout -b shared/nome-file

# 3. Se hai già creato il file su [modulo], copialo qui direttamente con:
git checkout [modulo] -- percorso/del/file

# 4. Salva e carica solo quel file su GitHub
git add percorso/del/file
git commit -m "Aggiunto/Aggiornato file condiviso"
git push -u origin shared/nome-file
```

A questo punto:
1. Vai su GitHub → **Pull requests** → **New pull request**.
2. Imposta **`base: dev`** ← **`compare: shared/nome-file`**.
3. Completa il merge su `dev` ed elimina il branch temporaneo `shared/nome-file`.
4. **Avvisa il team**: tutti (incluso te) dovranno eseguire i passaggi del **punto 1** per ricevere il file aggiornato sul proprio branch `[modulo]`.

---

## 4. Consegna finale di una funzionalità

Quando il tuo `[modulo]` è completo e testato:
1. Esegui un'ultima sincronizzazione con `dev` (**punto 1**).
2. Apri una Pull Request su GitHub con **`base: dev`** ← **`compare: [modulo]`**.
3. Attendi la revisione del codice prima di effettuare il merge.

---

## Regole d'Oro

* **Mai** lavorare o fare push diretti su `main` e `dev`.
* **Mai** eseguire `git rebase` sui branch condivisi (`main` e `dev`), usalo solo sul tuo branch `[modulo]`.
* In caso di conflitti durante un rebase: risolvi i conflitti nell'editor, esegui `git add <file>` e poi `git rebase --continue` (oppure `git rebase --abort` per annullare).
