// =====================================================================
//  CodeLy · Pratica (editor della prova finale)
//  Si apre con pratica.html?id=<id della prova>: il final_challenge_id di un modulo (dal trofeo
//  del percorso) oppure daily-AAAA-MM-GG-utente (dalla voce "Pratica" del menu della dashboard).
//
//  Indice:
//   1. Stato e utilità
//   2. Caricamento         la prova c'è già, oppure la genera l'AI la prima volta
//   3. Problema            titolo, testo, esempio, vincoli
//   4. Editor              textarea + codice colorato sotto, Tab e a capo indentati
//   5. Test                Esegui / Invia: check_challenge, complete, tutor AI
//   6. Eventi e avvio      Esegui/Invia, indizio, genera un'altra prova, salta la prova, avvio
// =====================================================================




// ============ 1. STATO E UTILITÀ ============
const $ = (id) => document.getElementById(id);

// esc, colora e testoLezione sono in comune.js

const stato = {
    api: null,
    id: null,               // l'id della prova, dall'indirizzo della pagina
    profilo: null,
    prova: null,            // la Challenge del backend
    ultimoRisultato: null,  // l'ultimo ChallengeResult, per il tutor
    rigaErrore: null,       // riga da evidenziare in rosso (o null)
};

const maiuscola = (testo) => testo.charAt(0).toUpperCase() + testo.slice(1);

// Un valore JSON scritto come in Python: true → True, null → None
const python = (valore) => JSON.stringify(valore)
    .replace(/\btrue\b/g, "True")
    .replace(/\bfalse\b/g, "False")
    .replace(/\bnull\b/g, "None");


// Messaggio al posto del problema quando qualcosa non va.
// Senza prova si nascondono anche le etichette in alto e il titolo "Vincoli"
function mostraErrore(titolo, testo) {
    $("barra-titolo").textContent = "Pratica";
    $("chip-tipo").hidden = $("chip-linguaggio").hidden = $("vincoli-titolo").hidden = true;
    $("problema-titolo").textContent = titolo;
    $("problema-testo").innerHTML = `<p>${esc(testo)}</p>`;
}




// ============ 2. CARICAMENTO ============
// La prova la genera l'AI la prima volta che si apre, poi resta salvata in lessons:
// get_challenge → (se non c'è) generate_..._challenge → add_challenge.
// Due tipi: la prova finale di un modulo e la prova del giorno (id "daily-AAAA-MM-GG-utente").
async function caricaProva(api, id, profilo, rigenera = false) {
    const salvata = rigenera ? null : await api.lessons.get_challenge(id);
    if (salvata) return salvata;

    const [linguaggio] = await api.lessons.get_languages();
    let nuova;

    if (id.startsWith("daily-")) {
        // prova del giorno: sugli argomenti già visti, insistendo su quelli deboli
        const visti = await api.lessons.get_seen_topics(linguaggio, profilo.completed);
        if (!visti.length) throw new Error("bloccata");     // nessuna lezione fatta: niente su cui fare la prova
        const deboli = await api.gamification.get_weak_topics(profilo.username);
        $("problema-titolo").textContent = "L'AI sta preparando la prova del giorno…";
        nuova = await api.ai.generate_daily_challenge(linguaggio, visti, deboli, profilo.level);
    } else {
        const moduli = await api.lessons.get_modules(linguaggio, profilo.completed);
        const modulo = moduli.find((m) => m.final_challenge_id === id);
        if (!modulo) throw new Error(`Nessun modulo ha la prova "${id}"`);

        $("problema-titolo").textContent = "L'AI sta preparando la prova…";
        nuova = await api.ai.generate_module_challenge(modulo, profilo.level);
    }

    nuova.id = id;
    await api.lessons.add_challenge(nuova);
    return nuova;
}




// ============ 3. PROBLEMA ============
function disegnaProblema(prova) {
    const argomento = prova.topics[0] ? ` · ${maiuscola(prova.topics[0])}` : "";
    $("barra-titolo").textContent = `${prova.is_daily ? "Prova del giorno" : "Prova finale"}${argomento}`;
    $("chip-tipo").textContent = `${prova.xp} XP`;
    $("chip-linguaggio").textContent = maiuscola(prova.language);
    document.title = `CodeLy - ${prova.title}`;

    $("problema-titolo").textContent = prova.title;
    $("argomenti").innerHTML = prova.topics.map((t) => `<li>${esc(maiuscola(t))}</li>`).join("");
    $("problema-testo").innerHTML = testoLezione(prova.statement);

    // esempi = i test pubblici, scritti come chiamate Python: somma([1, 2, 3])  # 6
    const pubblici = prova.tests.filter((t) => t.is_public);
    $("esempio").innerHTML = pubblici
        .map((t) => colora(`${prova.function_name}(${t.args.map(python).join(", ")})  # ${python(t.expected)}`))
        .join("\n");
    $("esempio").hidden = $("esempio-titolo").hidden = pubblici.length === 0;

    const nascosti = prova.tests.length - pubblici.length;
    $("vincoli").innerHTML = [
        `<li>Scrivi la funzione <code>${esc(prova.function_name)}</code></li>`,
        ...prova.required.map((r) => `<li>Usa almeno una volta <code>${esc(r)}</code></li>`),
        nascosti
            ? `<li class="nascosti"><svg class="icon"><use href="#i-lock"/></svg>${nascosti} test nascosti verranno eseguiti</li>`
            : "",
    ].join("");
}

// Card "calibrato su di te": gli argomenti deboli dell'utente (se il backend ne ha)
async function disegnaCalibrato(api, username) {
    const deboli = await api.gamification.get_weak_topics(username);
    if (!deboli.length) return;
    $("calibrato-testo").textContent = `Focus: ${deboli.join(", ")}`;
    $("calibrato").hidden = false;
}




// ============ 4. EDITOR ============
const editor = $("codice");
const sotto = document.querySelector("pre.evidenza");   // il <pre> che scorre (id="evidenza" è il <code> dentro)

// Righe guida dell'indentazione, come in VS Code: ogni gruppo di 4 spazi a inizio riga
// diventa uno <span> con una linea sottile a sinistra
const rientri = (riga) => riga.replace(/^(?: {4})+/, (spazi) => '<span class="rientro">    </span>'.repeat(spazi.length / 4));


// Ridisegna il codice colorato e i numeri di riga sotto la textarea
function aggiornaEditor() {
    // si colora tutto il codice insieme (le parentesi aperte su una riga contano anche nelle altre),
    // poi si divide per righe: colora() non mette mai un a capo dentro uno <span>
    const righe = colora(editor.value).split("\n");
    const errore = (n) => (n === stato.rigaErrore ? " errore" : "");

    $("evidenza").innerHTML = righe
        .map((riga, i) => `<span class="riga${errore(i + 1)}">${rientri(riga) || " "}</span>`)
        .join("");
    $("numeri").innerHTML = righe.map((_, i) => `<span class="${errore(i + 1)}">${i + 1}</span>`).join("");
    scorriInsieme();
}

// La textarea scorre: colori e numeri la seguono
function scorriInsieme() {
    sotto.scrollTop = $("numeri").scrollTop = editor.scrollTop;
    sotto.scrollLeft = editor.scrollLeft;
}

// Scrive testo al posto della selezione (come se l'avesse digitato l'utente)
function inserisci(testo) {
    document.execCommand("insertText", false, testo);
}

let esciConTab = false;     // dopo Esc, Tab esce dall'editor (serve a chi usa la tastiera)

editor.addEventListener("keydown", (e) => {
    if (e.key === "Escape") esciConTab = true;

    if (e.key === "Tab" && !e.shiftKey && !esciConTab) {
        e.preventDefault();
        inserisci("    ");
    }

    // a capo: stessa indentazione della riga sopra, +4 spazi dopo i due punti
    if (e.key === "Enter") {
        e.preventDefault();
        const prima = editor.value.slice(0, editor.selectionStart);
        const riga = prima.slice(prima.lastIndexOf("\n") + 1);
        const rientro = riga.match(/^ */)[0] + (riga.trimEnd().endsWith(":") ? "    " : "");
        inserisci(`\n${rientro}`);
    }
});
editor.addEventListener("keyup", (e) => { if (e.key !== "Escape") esciConTab = false; });

// shortcut: salva a ogni modifica dopo 1 s di pausa; se rallenta, salvare solo su Esegui/Invia
let timerSalva;
editor.addEventListener("input", () => {
    stato.rigaErrore = null;    // l'utente sta correggendo: via la riga rossa
    aggiornaEditor();
    clearTimeout(timerSalva);
    timerSalva = setTimeout(salvaCodice, 1000);
});
editor.addEventListener("scroll", scorriInsieme);

function salvaCodice() {
    return stato.api.lessons.save_code(stato.profilo.username, stato.prova.id, editor.value);
}




// ============ 5. TEST ============
const ICONE = { ok: "check", ko: "x", attesa: "meno" };

function rigaTest(classe, nome, dettaglio) {
    return `<li class="test-riga ${classe}">
            <span class="test-stato"><svg class="icon"><use href="#i-${ICONE[classe]}"/></svg></span>
            <span class="test-nome">${nome}</span>
            <span class="test-dettaglio">${dettaglio}</span>
        </li>`;
}

function disegnaRisultati(risultato) {
    const { tests, error } = risultato;

    // codice rifiutato o errore bloccante: nessun test eseguito
    if (!tests.length) {
        $("test").innerHTML = rigaTest("ko", "Codice non eseguito", esc(error ?? "Errore sconosciuto"));
    } else {
        const pubblici = tests.filter((t) => t.is_public);
        const nascosti = tests.filter((t) => !t.is_public);

        const righe = pubblici.map((t, i) => {
            if (t.passed) return rigaTest("ok", `Test ${i + 1}`, "Superato");
            const perche = t.error
                ? esc(t.error)
                : `atteso <code>${esc(python(t.expected))}</code>, ottenuto <code>${esc(python(t.actual))}</code>`;
            return rigaTest("ko", `Test ${i + 1}`, `Fallito · ${perche}`);
        });

        if (nascosti.length) {
            const ok = nascosti.filter((t) => t.passed).length;
            righe.push(rigaTest(ok === nascosti.length ? "ok" : "ko", "Test nascosti", `${ok} su ${nascosti.length} superati`));
        }
        $("test").innerHTML = righe.join("");
    }

    const superati = tests.filter((t) => t.passed).length;
    const percento = tests.length ? Math.round((superati / tests.length) * 100) : 0;
    $("barra-test").setAttribute("aria-valuenow", percento);
    $("barra-test").firstElementChild.style.setProperty("--v", `${percento}%`);

    stato.rigaErrore = risultato.error_line;
    aggiornaEditor();
}


// Esegui (invia = false): corregge e basta. Invia (invia = true): se è tutto giusto consegna la prova.
async function esegui(invia) {
    const { api, profilo, prova } = stato;
    $("btn-esegui").disabled = $("btn-invia").disabled = true;
    $("test").innerHTML = rigaTest("attesa", "Esecuzione…", "");

    try {
        await salvaCodice();
        const risultato = await api.lessons.check_challenge(prova.id, editor.value);
        stato.ultimoRisultato = risultato;
        disegnaRisultati(risultato);

        if (risultato.passed && invia) {
            // complete: segna la prova come superata, dà gli XP e completa il modulo
            const premio = await api.gamification.complete(profilo.username, prova.id, prova.xp, prova.topics);
            $("risultati-titolo").textContent = premio.xp_gained
                ? `Prova superata! +${premio.xp_gained} XP${premio.level_up ? ` · Livello ${premio.profile.level}!` : ""}`
                : "Prova superata! (l'avevi già superata: niente XP)";
            $("tutor-testo").textContent = prova.is_daily
                ? "Ottimo lavoro! Torna domani per una nuova prova del giorno."
                : "Ottimo lavoro! Il modulo è completato: il prossimo ora è sbloccato.";
            $("btn-esegui").hidden = $("btn-invia").hidden = true;
            $("btn-fine").hidden = false;
            return;
        }

        if (risultato.passed) {
            $("tutor-testo").textContent = "Tutti i test sono superati! Premi Invia per consegnare la prova.";
        } else {
            // solo Invia conta come errore: con Esegui lo studente sta ancora provando
            if (invia) await api.gamification.record_failure(profilo.username, prova.id, prova.topics);
            $("tutor-testo").textContent = "Non è ancora giusto. Guarda i test falliti o premi Chiedi un indizio.";
        }
    } catch (e) {
        console.error(e);
        $("test").innerHTML = rigaTest("ko", "Errore", "Il backend non ha risposto. Riprova tra poco.");
    }

    $("btn-esegui").disabled = $("btn-invia").disabled = false;
}




// ============ 6. EVENTI E AVVIO ============
$("btn-esegui").addEventListener("click", () => esegui(false));
$("btn-invia").addEventListener("click", () => esegui(true));


// ---------- Indizio ----------
// Prima di Esegui (o con tutti i test superati) l'indizio fisso della prova,
// dopo un errore quello dell'AI sul codice scritto (se l'AI non risponde, di nuovo quello fisso)
$("btn-indizio").addEventListener("click", async () => {
    const { api, prova, ultimoRisultato } = stato;

    if (!ultimoRisultato || ultimoRisultato.passed) {
        $("tutor-testo").textContent = prova.hint;
        return;
    }

    $("btn-indizio").disabled = true;
    $("tutor-testo").textContent = "Ci penso un attimo…";
    $("tutor-testo").textContent = await api.ai.challenge_feedback(prova, editor.value, ultimoRisultato).catch(() => prova.hint);
    $("btn-indizio").disabled = false;
});


// ---------- Genera un'altra prova ----------
// "Genera un'altra prova": i test li scrive l'AI e possono essere sbagliati, cioè impossibili da superare.
// Funziona anche se la prova non si è caricata (errore dell'AI): basta il profilo.
// Prima chiede conferma con il dialogo della pagina; Esc o Annulla non fanno niente.
const conferma = $("conferma-rigenera");

$("btn-rigenera").addEventListener("click", () => {
    conferma.returnValue = "";      // Esc chiude senza cambiarlo: si riparte da vuoto
    conferma.showModal();
});
conferma.addEventListener("close", () => {
    if (conferma.returnValue === "si") rigenera();
});

// La prova nuova prende il posto di quella salvata, poi la pagina si ricarica
async function rigenera() {
    const { api, id, profilo, prova } = stato;
    const pulsanti = ["btn-esegui", "btn-invia", "btn-indizio", "btn-rigenera"].map($);
    pulsanti.forEach((p) => { p.disabled = true; });

    try {
        const nuova = await caricaProva(api, id, profilo, true);
        clearTimeout(timerSalva);       // un salvataggio in attesa rimetterebbe il codice vecchio
        await api.lessons.save_code(profilo.username, nuova.id, nuova.starter_code);
        location.reload();
    } catch (e) {
        console.error(e);
        contaFallimento();
        $("tutor-testo").textContent = "Non sono riuscito a generare un'altra prova. Riprova tra poco.";
        if (prova) {
            disegnaProblema(prova);     // rimette il titolo: resta la prova di prima
            pulsanti.forEach((p) => { p.disabled = false; });
        } else {
            mostraErrore("Prova non disponibile", "L'AI non è riuscita a generare la prova.");
            $("btn-rigenera").disabled = false;
        }
    }
}


// ---------- Salta la prova ----------
// Dopo 5 generazioni fallite la prova finale si può saltare (non vale per quella del giorno).
// Il conteggio è per utente e per prova, e dura finché l'app resta aperta
const MAX_FALLIMENTI = 5;

function contaFallimento() {
    if (!stato.profilo || stato.id.startsWith("daily-")) return;
    const chiave = `fallimenti-${stato.profilo.username}-${stato.id}`;
    const n = Number(sessionStorage.getItem(chiave) ?? 0) + 1;
    sessionStorage.setItem(chiave, n);
    if (n >= MAX_FALLIMENTI) $("btn-salta").hidden = false;
}

// Prima chiede conferma: saltando si perdono gli XP della prova
const confermaSalta = $("conferma-salta");

$("btn-salta").addEventListener("click", () => {
    confermaSalta.returnValue = "";     // Esc chiude senza cambiarlo: si riparte da vuoto
    confermaSalta.showModal();
});
confermaSalta.addEventListener("close", () => {
    if (confermaSalta.returnValue === "si") saltaProva();
});

// La segna come completata con 0 XP e nessun argomento debole: l'unità successiva si sblocca
async function saltaProva() {
    try {
        await stato.api.gamification.complete(stato.profilo.username, stato.id, 0, []);
        location.href = "dashboard.html";
    } catch (e) {
        console.error(e);
        $("tutor-testo").textContent = "Non sono riuscito a saltare la prova. Riprova tra poco.";
    }
}


// ---------- Avvio ----------
async function avvio() {
    const salvato = JSON.parse(localStorage.getItem("profilo"));    // lo salva login.js
    if (!salvato) return location.replace("index.html");           // nessun login: si torna al login

    const id = stato.id = new URLSearchParams(location.search).get("id");
    if (!id) return mostraErrore("Prova non trovata", "Apri la prova dal percorso della dashboard.");

    try {
        stato.api = await backend();
    } catch {
        return mostraErrore("Backend non raggiungibile", "Apri l'app con python -m src.main.");
    }

    try {
        const { api } = stato;
        stato.profilo = await api.gamification.get_profile(salvato.username);
        stato.prova = await caricaProva(api, id, stato.profilo);

        // il codice salvato l'ultima volta, altrimenti quello iniziale della prova
        // (se la bozza non contiene la funzione della prova, è di una prova vecchia: si riparte da capo)
        const bozza = await api.lessons.load_code(stato.profilo.username, id);
        editor.value = bozza?.includes(stato.prova.function_name) ? bozza : stato.prova.starter_code;
    } catch (e) {
        console.error(e);
        if (e.message === "bloccata") {
            return mostraErrore("Prova del giorno bloccata",
                "Supera la tua prima lezione: la prova del giorno usa gli argomenti che hai già visto.");
        }
        // errore dell'AI: si può riprovare con "Genera un'altra prova" (serve il profilo)
        $("btn-rigenera").disabled = !stato.profilo;
        contaFallimento();
        return mostraErrore("Prova non disponibile",
            "Non è stato possibile caricare o generare la prova. Controlla che il motore AI sia attivo e premi \"Genera un'altra prova\".");
    }

    disegnaProblema(stato.prova);
    aggiornaEditor();
    $("btn-esegui").disabled = $("btn-invia").disabled = $("btn-indizio").disabled = $("btn-rigenera").disabled = false;

    // "calibrato su di te" è vero solo per la prova del giorno, che l'AI genera dai tuoi argomenti deboli.
    // Non indispensabile: se fallisce, la card resta nascosta
    if (stato.prova.is_daily) disegnaCalibrato(stato.api, stato.profilo.username).catch(console.error);
}

avvio();
