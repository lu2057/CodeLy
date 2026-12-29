// =====================================================================
//  CodeLy · Lezione
//  Si apre con lezione.html?id=<id della lezione> (dal percorso della dashboard).
//  Tre viste nella stessa pagina: teoria → quiz (una domanda alla volta) → esito.
//
//  Indice:
//   1. Stato e utilità
//   2. Teoria              testo della lezione (con testoLezione di comune.js)
//   3. Quiz                domande, Controlla / Salta
//   4. Esito               check_quiz, complete o record_failure
//   5. Eventi e avvio
// =====================================================================




// ============ 1. STATO E UTILITÀ ============
const $ = (id) => document.getElementById(id);
const pagina = document.querySelector(".pagina");

const LETTERE = "ABCDEFGH";

const stato = {
    api: null,
    username: null,
    lezione: null,      // la Lesson del backend: { id, title, content, topics, quiz, xp }
    domanda: 0,         // indice della domanda mostrata
    risposte: [],       // indice scelto per ogni domanda (-1 = saltata)
    controllata: false, // true dopo "Controlla": il pulsante diventa "Continua"
};


// Cambia vista, aggiorna la barra e porta il focus sul titolo (per i lettori di schermo)
function mostra(vista, focus) {
    pagina.dataset.vista = vista;
    aggiornaBarra();
    document.querySelector(".contenuto").scrollTop = 0;
    focus?.focus({ preventScroll: true });
}

// Avanzamento: la teoria è il passo 0, poi una domanda per passo, l'esito è il 100%
function aggiornaBarra() {
    const passi = stato.lezione ? stato.lezione.quiz.length + 1 : 1;
    const fatti = {
        lezione: 0,
        quiz: stato.domanda + 1,
        esito: passi,
    }[pagina.dataset.vista];

    const percento = Math.round((fatti / passi) * 100);
    const barra = $("barra-avanzamento");
    barra.setAttribute("aria-valuenow", percento);
    barra.firstElementChild.style.setProperty("--v", `${percento}%`);
}


// Messaggio al posto della lezione quando qualcosa non va
function mostraErrore(titolo, testo) {
    $("lezione-titolo").textContent = titolo;
    $("lezione-testo").innerHTML = `<p>${esc(testo)}</p>`;
    $("btn-quiz").disabled = true;
}




// ============ 2. TEORIA ============
// esc, colora e testoLezione sono in comune.js
function disegnaLezione({ title, content, topics }) {
    const argomento = topics[0] ? ` · ${topics[0].toUpperCase()}` : "";
    $("lezione-badge").textContent = `TEORIA${argomento}`;
    $("quiz-badge").textContent = `QUIZ${argomento}`;
    $("lezione-titolo").textContent = title;
    $("lezione-testo").innerHTML = testoLezione(content);
    document.title = `CodeLy - ${title}`;

    $("btn-quiz").disabled = false;
}




// ============ 3. QUIZ ============
function disegnaDomanda() {
    const q = stato.lezione.quiz[stato.domanda];
    stato.controllata = false;

    $("domanda-testo").textContent = q.text;
    $("opzioni").classList.remove("controllata");
    $("opzioni").innerHTML = q.options.map((opzione, i) => `
        <label class="opzione">
            <input class="sr-only" type="radio" name="risposta" value="${i}">
            <span class="lettera" aria-hidden="true">${LETTERE[i]}</span>
            <span>${esc(opzione)}</span>
        </label>`
    ).join("");
    $("spiegazione").textContent = "";

    $("btn-controlla").textContent = "Controlla";
    $("btn-controlla").disabled = true;     // si attiva quando scegli una risposta
    $("btn-salta").disabled = false;

    mostra("quiz", $("domanda-testo"));
}


// "Controlla": blocca le scelte, colora giusta e sbagliata, mostra la spiegazione
function controlla() {
    const q = stato.lezione.quiz[stato.domanda];
    const scelta = document.querySelector('input[name="risposta"]:checked');
    const indice = Number(scelta.value);
    const giusta = indice === q.correct_index;

    stato.risposte[stato.domanda] = indice;
    stato.controllata = true;

    const opzioni = $("opzioni").querySelectorAll(".opzione");
    opzioni[q.correct_index].classList.add("giusta");
    if (!giusta) opzioni[indice].classList.add("sbagliata");
    $("opzioni").classList.add("controllata");
    $("opzioni").querySelectorAll("input").forEach((input) => { input.disabled = true; });

    $("spiegazione").innerHTML = `<strong>${giusta ? "Giusto!" : "Non proprio."}</strong> ${esc(q.explanation)}`;

    $("btn-controlla").textContent = "Continua";
    $("btn-salta").disabled = true;
}


// Mostra la domanda numero i, oppure l'esito se le domande sono finite.
// Con i = 0 inizia il quiz: se la lezione non ha domande va subito all'esito.
function vaiAllaDomanda(i) {
    if (i === 0) stato.risposte = [];
    stato.domanda = i;

    if (i < stato.lezione.quiz.length) disegnaDomanda();
    else finisci();
}




// ============ 4. ESITO ============
// La correzione ufficiale la fa il backend (check_quiz); se è superato si chiama complete,
// che segna la lezione in "completed", dà gli XP e sblocca la lezione dopo.
async function finisci() {
    const { api, username, lezione } = stato;
    $("esito-titolo").textContent = "Correzione…";
    $("esito-punteggio").textContent = "";
    $("esito-premio").textContent = "";
    $("btn-riprova").hidden = true;
    mostra("esito", $("esito-titolo"));

    try {
        const esito = lezione.quiz.length
            ? await api.lessons.check_quiz(lezione.id, stato.risposte)
            : { correct: 0, total: 0, passed: true };

        // punteggio per la padronanza della dashboard (il backend tiene il migliore).
        // try/catch: se il metodo non risponde, la lezione funziona lo stesso
        if (esito.total) {
            try {
                await api.gamification.save_quiz_score(username, lezione.id, esito.correct, esito.total);
            } catch (e) {
                console.warn("save_quiz_score non disponibile:", e);
            }
        }
            

        if (esito.passed) {
            const premio = await api.gamification.complete(username, lezione.id, lezione.xp, lezione.topics);

            $("esito-titolo").textContent = "Lezione superata!";
            $("esito-premio").textContent = premio.xp_gained
                ? `+${premio.xp_gained} XP${premio.level_up ? ` · Livello ${premio.profile.level}!` : ""}`
                : "";
            if (!premio.xp_gained) $("esito-punteggio").textContent = "L'avevi già superata: questa volta niente XP.";
        } else {
            await api.gamification.record_failure(username, lezione.id, lezione.topics);
            $("esito-titolo").textContent = "Quasi!";
        }

        if (esito.total) {
            const riga = `Risposte giuste: ${esito.correct} su ${esito.total}.`;
            $("esito-punteggio").textContent = `${riga} ${$("esito-punteggio").textContent}`.trim();
        }
        $("btn-riprova").hidden = esito.passed;
    } catch (e) {
        console.error(e);
        $("esito-titolo").textContent = "Qualcosa è andato storto";
        $("esito-punteggio").textContent = "Il backend non ha risposto. Riprova tra poco.";
    }
}




// ============ 5. EVENTI E AVVIO ============
$("btn-quiz").addEventListener("click", () => vaiAllaDomanda(0));
$("btn-riprova").addEventListener("click", () => vaiAllaDomanda(0));

// "Controlla", che dopo il controllo diventa "Continua"
$("btn-controlla").addEventListener("click", () => {
    if (stato.controllata) vaiAllaDomanda(stato.domanda + 1);
    else controlla();
});

// "Salta": la domanda conta come sbagliata
$("btn-salta").addEventListener("click", () => {
    stato.risposte[stato.domanda] = -1;
    vaiAllaDomanda(stato.domanda + 1);
});

// Scegliere una risposta attiva "Controlla"
$("opzioni").addEventListener("change", () => {
    $("btn-controlla").disabled = false;
});


async function avvio() {
    const profilo = JSON.parse(localStorage.getItem("profilo"));    // lo salva login.js
    if (!profilo) return location.replace("index.html");           // nessun login: si torna al login
    stato.username = profilo.username;

    const id = new URLSearchParams(location.search).get("id");
    if (!id) return mostraErrore("Lezione non trovata", "Apri la lezione dal percorso della dashboard.");

    try {
        stato.api = await backend();
    } catch {
        return mostraErrore("Backend non raggiungibile", "Apri l'app con python -m src.main.");
    }

    try {
        stato.lezione = await stato.api.lessons.get_lesson(id);
    } catch {
        return mostraErrore("Lezione non trovata", `Non esiste una lezione con id "${id}".`);
    }

    disegnaLezione(stato.lezione);
    aggiornaBarra();
}

avvio();
