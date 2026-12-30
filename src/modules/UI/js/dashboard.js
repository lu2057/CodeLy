// =====================================================================
//  CodeLy · Dashboard
//
//  Indice:
//   1. Dati                dati della pagina (dal backend) e configurazione AI
//   2. Costanti            valori fissi usati dal disegno e dalle animazioni
//   3. Utilità             piccole funzioni di supporto usate ovunque
//   4. Colonna centrale    elenco delle unità, banner, percorso, profilo
//   5. Colonna destra      pillole, calendario della serie, livello, card "Riprendi", padronanza
//   6. Passaggi            animazioni e passaggio elenco ⇄ percorso
//   7. Profilo             cambio di vista, esci, elimina profilo, easter egg
//   8. Motore AI           stato del motore AI (ai.is_available)
//   9. Aggiornare          funzioni per cambiare i dati, caricamento dal backend
//  10. Eventi              tutti gli addEventListener in un posto solo
//  11. Avvio
// =====================================================================




// ============ 1. DATI ============
// Quello che arriva già dal backend parte vuoto (null) e lo riempie avvio().

const dati = {
    utente: null,   // { livello, xpTotali, serie } ← gamification.get_profile (caricaDatiUtente)

    giorniFatti: [], // giorni del mese con almeno un'attività superata (es. [3, 4, 10]) ← get_activity

    // Unità dell'elenco ← lessons.get_modules + get_lesson (caricaUnita). Ogni unità:
    // { id, numero, corso, titolo, stato, lezioni: [{ id, titolo, dettaglio, fatta }], prova: { id, fatta } }
    unita: null,

    unitaAperta: null, // numero dell'unità aperta; null = si vede l'elenco

    vista: null,       // "profilo" = vista del profilo (voce del menu); null = unità

    // punteggio migliore del quiz di ogni lezione ← get_quiz_scores. Es.: { "py-01-l1": { correct: 4, total: 5 } }
    punteggi: {},
};


// Ogni quanto si ricontrolla se il motore AI risponde
const AI = {
    controlloOgniMs: 30000,
};




// ============ 2. COSTANTI ============
const GIORNI = ["L", "M", "M", "G", "V", "S", "D"];
const MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
              "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"];


// Animazioni
const DURATA = 550;
const EASING = "cubic-bezier(.2, .8, .2, 1)";
const riduciMovimento = matchMedia("(prefers-reduced-motion: reduce)");




// ============ 3. UTILITÀ ============
const $ = (id) => document.getElementById(id);

const main = document.querySelector(".main");
const stats = document.querySelector(".stats");
const sidebar = document.querySelector(".sidebar");
const cardSerie = $("card-serie");
const dialogoElimina = $("dialogo-elimina");
const dialogoPresto = $("dialogo-presto");


// Numero tra 0 e 100, arrotondato (per le barre). NaN (es. 0/0) vale 0
const percentBar = (n) => Math.max(0, Math.min(100, Math.round(n) || 0));

// HTML di un'icona dello sprite
const icona = (nome, classe = "") => `<svg class="icon ${classe}"><use href="#i-${nome}" /></svg>`;

// esc e dataDiOggi sono in comune.js

// "python" → "Python"
const maiuscola = (testo) => testo.charAt(0).toUpperCase() + testo.slice(1);

// Il profilo salvato al login (login.js): { username, ... }
const utenteSalvato = () => JSON.parse(localStorage.getItem("profilo"));


// Colori e ombra di un elemento (punto di partenza delle animazioni)
const stileDi = (el) => {
    const s = getComputedStyle(el);
    return { backgroundColor: s.backgroundColor, color: s.color, boxShadow: s.boxShadow };
};


// Quante lezioni di un'unità sono completate
const lezioniFatte = (u) => u.lezioni.filter((l) => l.fatta).length;


// L'unità aperta in questo momento (null se si vede l'elenco)
const unitaCorrente = () => dati.unita.find((u) => u.numero === dati.unitaAperta) ?? null;


// Riporta all'inizio tutto quello che scorre: colonne, elenco, percorso, profilo e, su mobile, la finestra.
function tornaInCima() {
    for (const zona of [main, $("elenco-unita"), $("percorso"), $("profilo-corpo"), stats]) {
        zona.scrollTop = 0;
    }
    window.scrollTo(0, 0);
}




// ============ 4. COLONNA CENTRALE ============
// Etichetta in alto a destra di ogni card dell'elenco
const ETICHETTE_STATO = {
    disponibile: "In corso",
    completata: `${icona("trophy")} Completata`,
    bloccata: `${icona("lock")} Bloccata`,
};


function disegnaElenco({ unita }) {
    $("elenco-unita").innerHTML = unita.map((u) => {
        const totale = u.lezioni.length;
        const fatte = lezioniFatte(u);
        const stato = u.stato;

        return `<li>
                <button class="unit-card ${stato}" type="button" data-numero="${u.numero}"
                ${stato === "bloccata" ? "disabled" : ""}>
                    <span class="unit-card-head">
                        <span class="unit-eyebrow">UNITÀ ${u.numero} · ${esc(u.corso.toUpperCase())}</span>
                        <span class="unit-status">${ETICHETTE_STATO[stato]}</span>
                    </span>
                    <span class="unit-card-title">${esc(u.titolo)}</span>
                    <span class="unit-card-progress">
                        <span class="bar"><span class="bar-fill" style="--v: ${percentBar((fatte / totale) * 100)}%"></span></span>
                        <span>${fatte}/${totale} lezioni</span>
                    </span>
                </button>
            </li>`;
    }).join("");
}


function disegnaBanner(unita) {
    const completata = unita.stato === "completata";
    $("banner").classList.toggle("completata", completata);     // colori della sidebar (CSS)
    $("unita-eyebrow").textContent = `UNITÀ ${unita.numero} · ${unita.corso.toUpperCase()}${completata ? " · COMPLETATA" : ""}`;
    $("unita-titolo").textContent = unita.titolo;
}


function disegnaPercorso(unita) {
    const { lezioni, prova } = unita;
    const corrente = lezioniFatte(unita);

    const stati = {
        completata: { classe: "done", icona: icona("check") },
        corrente: { classe: "current", icona: icona("play", "fill") },
        bloccata: { classe: "locked", icona: icona("lock") },
    };

    // le lezioni, e in fondo la prova finale (si sblocca quando le lezioni sono finite)
    const passi = [
        ...lezioni.map((lezione, i) => ({
            ...lezione,
            stato: i < corrente ? "completata" : i === corrente ? "corrente" : "bloccata",
        })),
        {
            id: prova.id,
            titolo: "Prova finale",
            dettaglio: "Esercizio generato dall'AI",
            finale: true,
            stato: prova.fatta ? "completata" : corrente === lezioni.length ? "corrente" : "bloccata",
        },
    ];

    $("percorso").innerHTML = passi.map((passo, i) => {
        const { classe } = stati[passo.stato];
        // la prova finale ha sempre il trofeo, le lezioni l'icona del loro stato
        const simbolo = passo.finale ? icona("trophy") : stati[passo.stato].icona;

        const x = Math.round(-84 * Math.sin((i * Math.PI) / 4)) || 0; // zig-zag del percorso
        // ogni passo ha la sua etichetta: il CSS mostra quella corrente o quella sotto il mouse
        const etichetta = `<span class="lesson-label">
                                <strong>${esc(passo.titolo)}</strong>
                                <span>${esc(passo.dettaglio)}</span>
                            </span>`;

        return `<li>
                <button class="lesson ${classe} ${passo.finale ? "final" : ""}" style="--x: ${x}px" type="button"
                data-id="${esc(passo.id)}" ${passo.stato === "bloccata" ? "disabled" : ""}
                aria-label="${esc(passo.titolo)} (${passo.stato})">
                ${simbolo}${etichetta}
                </button>
            </li>`;
    }).join("");
}


// ---------- Vista profilo ----------
function disegnaProfilo({ utente, unita }) {
    if (!utente) return;    // profilo non ancora caricato
    const { username } = utenteSalvato();
    const lezioni = unita.flatMap((u) => u.lezioni);

    $("profilo-iniziale").textContent = username.charAt(0).toUpperCase();
    $("profilo-nome").textContent = username;
    $("profilo-sotto").textContent = `Livello ${utente.livello} · ${utente.xpTotali} XP`;

    // [icona, classe per il colore, numero, totale, etichetta]
    const numeri = [
        [icona("flame", "fill"), "serie", utente.serie, "", utente.serie === 1 ? "giorno di serie" : "giorni di serie"],
        [icona("zap", "fill"), "xp", utente.xpTotali, "", "XP totali"],
        [icona("check"), "", lezioni.filter((l) => l.fatta).length, ` / ${lezioni.length}`, "lezioni completate"],
        [icona("trophy"), "", unita.filter((u) => u.prova.fatta).length, ` / ${unita.length}`, "prove finali superate"],
    ];
    $("profilo-numeri").innerHTML = numeri.map(([svg, classe, numero, totale, etichetta]) => `
        <li class="${classe}">
            ${svg}
            <p class="profilo-numero">${numero}<span>${totale}</span></p>
            <p class="profilo-etichetta">${etichetta}</p>
        </li>`).join("");
}


// Disegna la parte che dipende dalla vista: elenco / banner + percorso / profilo al centro,
// e a destra le card che cambiano con la vista (riprendi, padronanza).
// Il CSS nasconde quello che non serve leggendo data-vista.
function disegnaCentro() {
    if (dati.vista === "profilo") {
        main.dataset.vista = "profilo";
        disegnaProfilo(dati);
        return;
    }

    const aperta = unitaCorrente();

    main.dataset.vista = aperta ? "percorso" : "elenco";

    if (aperta) {
        disegnaBanner(aperta);
        disegnaPercorso(aperta);
        disegnaPadronanza(dati);
    } else {
        disegnaElenco(dati);
        disegnaRiprendi(dati);
    }
}




// ============ 5. COLONNA DESTRA ============
function disegnaPillole({ utente }) {
    if (!utente) return;    // profilo non ancora caricato: restano i "-" dell'HTML

    $("serie").textContent = utente.serie;
    $("xp-totali").textContent = utente.xpTotali.toLocaleString("it-IT", { useGrouping: "always" });
    $("livello").textContent = `Liv. ${utente.livello}`;
}


// ---------- Calendario della serie ----------
// Una casella del calendario
function cellaGiorno(data, { mese, giornoOggi, giorniFatti }) {
    const g = data.getDate();
    const nelMese = data.getMonth() === mese;      // i giorni del mese prima/dopo sono "fuori"
    const èOggi = nelMese && g === giornoOggi;
    // giorno della serie = almeno un'attività superata (regola del backend)
    const fatto = nelMese && giorniFatti.includes(g);
    const futuro = nelMese && g > giornoOggi;

    const classi = ["cal-giorno", !nelMese && "fuori", futuro && "futuro", èOggi && "oggi", fatto && "fatto"]
        .filter(Boolean)
        .join(" ");

    // giorno fatto: fiammella al posto del numero (il numero resta per i lettori di schermo)
    const contenuto = fatto ? `${icona("flame", "fill")}<span class="sr-only">${g}</span>` : g;

    return `<span class="${classi}">${contenuto}</span>`;
}


// Tutte le settimane del mese. Da chiuso si vede solo la settimana di oggi;
// aprendo la card compaiono le settimane prima (sopra) e dopo (sotto).
function disegnaCalendario({ giorniFatti }) {
    const adesso = new Date();
    const mese = adesso.getMonth();     // 0 = gennaio … 11 = dicembre
    const anno = adesso.getFullYear();
    const info = { mese, giornoOggi: adesso.getDate(), giorniFatti };

    // Parto dal lunedì della settimana che contiene il 1° del mese.
    // getDay() conta da domenica (0 = domenica … 6 = sabato): +6 e %7 lo fanno partire da lunedì.
    // Se il 1° è un mercoledì torno indietro di 2 giorni: Date passa da sola al mese prima.
    const primo = new Date(anno, mese, 1);
    const giorno = new Date(anno, mese, 1 - (primo.getDay() + 6) % 7);

    const righe = [];   // una riga (stringa HTML) per settimana
    let rigaOggi = 0;   // quale riga contiene oggi

    // una settimana alla volta, finché il lunedì successivo è ancora in questo mese
    do {
        let celle = "";
        for (let i = 0; i < 7; i++) {
            if (giorno.getMonth() === mese && giorno.getDate() === info.giornoOggi) rigaOggi = righe.length;
            celle += cellaGiorno(giorno, info);
            giorno.setDate(giorno.getDate() + 1);   // giorno dopo (Date gestisce da sola i cambi di mese)
        }
        righe.push(`<div class="cal-riga">${celle}</div>`);
    } while (giorno.getMonth() === mese);

    const nomi = GIORNI.map((n) => `<span class="day-name">${n}</span>`).join("");

    // le parti "espandi" sono alte 0 da chiuse e si aprono con la card
    $("calendario").innerHTML = `
        <div class="espandi">
            <div><p class="cal-titolo">${MESI[mese]} ${anno}</p></div>
        </div>
        <div class="cal-riga">${nomi}</div>
        <div class="espandi">
            <div>${righe.slice(0, rigaOggi).join("")}</div>
        </div>
        ${righe[rigaOggi]}
        <div class="espandi">
            <div>${righe.slice(rigaOggi + 1).join("")}</div>
        </div>`;
}


// ---------- Progresso verso il prossimo livello ----------
// passi[i] = XP che servono per passare dal livello i+1 al successivo (xp_for_next_level di gamification)
function disegnaLivello({ utente }) {
    if (!utente) return;    // profilo non ancora caricato
    const { livello, xpTotali, passi } = utente;
    const barra = $("barra-livello");

    $("livello-titolo").textContent = `Livello ${livello}`;
    $("livello-xp").textContent = `${xpTotali} XP`;
    if (!passi) return;     // soglie non disponibili: si mostrano solo gli XP totali

    const prossimo = passi.reduce((somma, xp) => somma + xp, 0);   // XP totali per il livello dopo
    const daFare = passi[livello - 1];                              // XP che vale questo livello
    const fatti = xpTotali - (prossimo - daFare);                   // XP presi in questo livello

    $("livello-xp").textContent = `${xpTotali} / ${prossimo} XP`;
    $("livello-testo").textContent = `Ancora ${prossimo - xpTotali} XP per il livello ${livello + 1}`;

    // la barra parte da zero a ogni livello
    barra.setAttribute("aria-valuenow", fatti);
    barra.setAttribute("aria-valuemax", daFare);
    barra.firstElementChild.style.setProperty("--v", `${percentBar((fatti / daFare) * 100)}%`);
}


// ---------- Card "Riprendi da qui" ----------
function disegnaRiprendi({ unita }) {
    // l'unità in corso è quella "disponibile" (la stessa che nell'elenco è verde)
    const u = unita.find((x) => x.stato === "disponibile");

    // nessuna disponibile = tutte completate
    if (!u) {
        $("riprendi").innerHTML = `<p class="card-sub">Hai completato tutte le unità. Ottimo lavoro!</p>`;
        return;
    }

    const totale = u.lezioni.length;
    const fatte = lezioniFatte(u);
    const prossima = u.lezioni[fatte];   // undefined = lezioni finite: tocca alla prova finale

    $("riprendi").innerHTML = `
        <p class="riprendi-eyebrow">UNITÀ ${u.numero} · ${esc(u.titolo.toUpperCase())}</p>
        <p class="riprendi-titolo">${prossima ? esc(prossima.titolo) : "Prova finale"}</p>
        <p class="card-sub">${prossima ? `Lezione ${fatte + 1} di ${totale}` : "Esercizio generato dall'AI"}</p>

        <div class="riprendi-progresso">
            <div class="bar"><span class="bar-fill" style="--v: ${percentBar((fatte / totale) * 100)}%"></span></div>
            <span>${fatte}/${totale}</span>
        </div>

        <button class="btn-continua" type="button" data-numero="${u.numero}" aria-label="Riprendi">riprendi()</button>`;
}


// ---------- Padronanza ----------
// Dell'unità aperta: per ogni lezione, le risposte giuste al tentativo migliore.
// Si vede solo nel percorso (il CSS la nasconde nelle altre viste). null = lezione mai provata
function disegnaPadronanza({ punteggi }) {
    const unita = unitaCorrente();
    if (!unita) return;

    const voci = unita.lezioni.map((lezione) => {
        const p = punteggi[lezione.id];
        return { nome: lezione.titolo, valore: p ? (p.correct / p.total) * 100 : null };
    });

    $("padronanza").innerHTML = voci.map((voce) => `
        <div>
            <div class="mastery-row">
                <span>${esc(voce.nome)}</span>
                <span>${voce.valore === null ? "–" : `${percentBar(voce.valore)}%`}</span>
            </div>
            <div class="bar">
                <span class="bar-fill" style="--v: ${percentBar(voce.valore)}%"></span>
            </div>
        </div>`
    ).join("");
}


// Le card della colonna destra che dipendono dall'utente (riprendi e padronanza le disegna disegnaCentro)
function disegnaStatistiche() {
    disegnaPillole(dati);
    disegnaCalendario(dati);
    disegnaLivello(dati);
}




// ============ 6. PASSAGGI ELENCO ⇄ PERCORSO ============
// Tecnica FLIP: misuro dove si trova un elemento PRIMA del cambio,
// cambio la pagina, e faccio partire l'elemento nuovo da quella posizione.

// Fa scorrere "elemento" dalla posizione "da" (un rettangolo) alla sua posizione attuale,
// sfumando anche colori e ombra dallo stile di partenza.
function scivolaDa(elemento, da, stileDa) {
    const a = elemento.getBoundingClientRect();
    const dy = da.top - a.top;   // quanto è distante dal punto di partenza

    return elemento.animate([
        { transform: `translateY(${dy}px)`, ...stileDa },
        { transform: "none" },
    ], { duration: DURATA, easing: EASING });
}


// Fa comparire gli elementi uno dopo l'altro dal basso
function entrata(elementi, ritardo = 0) {
    Array.from(elementi).forEach((el, i) =>
        el.animate(
            [{ opacity: 0, transform: "translateY(16px)" }, { opacity: 1, transform: "none" }],
            { duration: 380, delay: ritardo + i * 60, easing: "ease-out", fill: "backwards" }
        )
    );
}


function apriUnita(numero) {
    const card = $("elenco-unita").querySelector(`[data-numero="${numero}"]`);
    const banner = $("banner");

    // FIRST: dove si trova la card prima del cambio
    const da = card?.getBoundingClientRect();
    const stileDa = card && stileDi(card);

    dati.unitaAperta = numero;
    sessionStorage.setItem("unitaAperta", numero);

    disegnaCentro();
    tornaInCima();

    $("unita-titolo").focus({ preventScroll: true });

    if (!da || riduciMovimento.matches) return;

    // la card "sale" e diventa il banner, poi arrivano le lezioni
    scivolaDa(banner, da, stileDa);
    $("menu-btn").animate([{ opacity: 0 }, { opacity: 1 }], { duration: 300, delay: DURATA - 200, fill: "backwards" });
    entrata($("percorso").children, DURATA - 200);
}


function tornaAllElenco() {
    const numero = dati.unitaAperta;
    const banner = $("banner");

    // FIRST: dove si trova il banner prima del cambio
    const da = banner.getBoundingClientRect();
    const stileDa = stileDi(banner);

    dati.unitaAperta = null;
    sessionStorage.removeItem("unitaAperta");

    disegnaCentro();
    tornaInCima();

    const card = $("elenco-unita").querySelector(`[data-numero="${numero}"]`);
    if (!card) return;
    card.scrollIntoView({ block: "nearest" });
    card.focus({ preventScroll: true });

    if (riduciMovimento.matches) return;

    // il banner "scende" al suo posto nell'elenco, le altre card compaiono
    scivolaDa(card, da, stileDa);
    const altre = [...$("elenco-unita").children].filter((li) => !li.contains(card));
    entrata(altre, 150);
}




// ============ 7. PROFILO ============
// Le voci del menu che cambiano vista senza cambiare pagina
function mostraVista(vista) {
    dati.vista = vista;
    disegnaCentro();
    tornaInCima();
}

// Esci: si dimentica chi è entrato e si torna al login (i dati restano nel backend)
function esci() {
    localStorage.removeItem("profilo");
    sessionStorage.removeItem("unitaAperta");
    location.href = "index.html";
}

// Elimina: prima il dialogo di conferma; "Elimina per sempre" si attiva solo scrivendo il proprio nome
function chiediEliminazione() {
    $("elimina-titolo").textContent = `Eliminare il profilo «${utenteSalvato().username}»?`;
    $("elimina-testo").textContent = `Verranno cancellati per sempre i tuoi ${dati.utente.xpTotali} XP, la serie e tutte le lezioni completate. Non si può annullare.`;
    $("elimina-nome").value = "";
    $("btn-elimina-ok").disabled = true;
    dialogoElimina.returnValue = "";    // Esc chiude senza cambiarlo: si riparte da vuoto
    dialogoElimina.showModal();
}

async function eliminaProfilo() {
    try {
        const api = await backend();
        await api.gamification.delete_user(utenteSalvato().username);
        await api.lessons.delete_codes(utenteSalvato().username);

        esci();
    } catch (e) {
        // il backend non risponde o dà errore: la pagina resta com'è
        console.error(e);
        $("profilo-messaggio").textContent = "Non è stato possibile eliminare il profilo. Riprova più tardi.";
    }
}


// ---------- Easter egg ----------
// Per g.mignogna (lo avvia avvio(), una volta per sessione)
const RIGHE_TERMINALE = [
    '>>> import valutazione',
    '>>> utente = "g.mignogna"',
    '>>> utente.ruolo',
    "'Il Goat™'",
    '>>> progetto.bug',
    'NULL  #giuriamo',
    '>>> voto = max(range(31))',
    '>>> voto',
    '30',
    '>>> voto += "lode"',
    "TypeError: la lode non si somma, si merita",
];

// Scrive le righe una lettera alla volta, come in un terminale vero
function avviaTerminale() {
    const testo = $("terminale-testo");
    const tutto = RIGHE_TERMINALE.join("\n");
    $("terminale").showModal();

    if (riduciMovimento.matches) {      // niente animazione: tutto il testo subito
        testo.textContent = tutto;
        return;
    }
    let i = 0;
    const timer = setInterval(() => {
        testo.textContent = tutto.slice(0, ++i);
        if (i >= tutto.length) clearInterval(timer);
    }, 35);
    $("terminale").addEventListener("close", () => clearInterval(timer), { once: true });
}




// ============ 8. MOTORE AI ============
function mostraAI(stato, titolo, dettaglio) {
    $("ai-dot").className = `dot ${stato}`;
    $("ai-titolo").textContent = titolo;
    $("ai-dettaglio").textContent = dettaglio;
}

async function controllaAI() {
    const api = await backend().catch(() => null);
    const attiva = api ? await api.ai.is_available().catch(() => false) : false;

    if (attiva) mostraAI("", "Motore AI attivo", "AnythingLLM");
    else mostraAI("offline", "Motore AI non attivo", "Nessuna risposta");
}




// ============ 9. AGGIORNARE I DATI ============
// Dati dell'utente → ridisegna la colonna destra.
// Prova dalla console: aggiorna({ utente: { livello: 2, xpTotali: 250, serie: 3 } })
function aggiorna(modifiche) {
    Object.assign(dati, modifiche);
    disegnaStatistiche();
}


// ---------- Caricamento dal backend ----------
// api = window.pywebview.api, oppure null se il backend non risponde.

// Profilo: dati aggiornati dal backend; senza backend restano quelli salvati al login.
// Restituisce il profilo, che serve anche per le unità (completed).
async function caricaDatiUtente(api, salvato) {
    const profilo = api ? await api.gamification.get_profile(salvato.username) : salvato;

    // i nomi del backend (Python) → quelli usati dalla dashboard
    dati.utente = { livello: profilo.level, xpTotali: profilo.xp, serie: profilo.streak };

    // XP richiesti da ogni livello, dal primo a quello attuale: li calcola gamification
    try {
        dati.utente.passi = await Promise.all(Array.from({ length: profilo.level },
            (_, i) => api.gamification.xp_for_next_level(i + 1)));
    } catch (e) {
        console.warn("xp_for_next_level non disponibile:", e);
    }

    // giorni attivi di questo mese, per il calendario della serie.
    // se get_activity non risponde, il calendario resta vuoto invece di bloccare la pagina
    if (api) {
        try {
            const adesso = new Date();
            const attivita = await api.gamification.get_activity(salvato.username, adesso.getFullYear(), adesso.getMonth() + 1);
            dati.giorniFatti = attivita.active_days.map((giorno) => Number(giorno.slice(8)));   // "2026-12-03" → 3
        } catch (e) {
            console.warn("get_activity non disponibile:", e);
        }
    }
    return profilo;
}


// Stato del modulo (backend) → stato dell'unità (dashboard)
const STATI_MODULO = { locked: "bloccata", unlocked: "disponibile", completed: "completata" };

// Un Module del backend, con le sue Lesson → un'unità della dashboard.
// completati = profilo.completed: gli id di lezioni e prove già superate.
function unitaDaModulo(modulo, lezioni, completati) {
    return {
        id: modulo.id,
        numero: modulo.order,
        corso: maiuscola(modulo.language),
        titolo: modulo.title,
        stato: STATI_MODULO[modulo.status],
        lezioni: lezioni.map((lezione) => ({
            id: lezione.id,
            titolo: lezione.title,
            dettaglio: `Teoria + quiz · ${lezione.xp} XP`,
            fatta: completati.includes(lezione.id),
        })),
        prova: {
            id: modulo.final_challenge_id,
            fatta: completati.includes(modulo.final_challenge_id),
        },
    };
}

// Unità: i moduli del linguaggio e, per ognuno, le sue lezioni.
// Promise.all fa partire tutte le richieste insieme e aspetta che finiscano.
async function caricaUnita(api, completati) {
    if (!api) {
        dati.unita = [];    // senza backend non ci sono unità
        return;
    }

    const [linguaggio] = await api.lessons.get_languages();    // per ora c'è solo "python"
    const moduli = await api.lessons.get_modules(linguaggio, completati);

    dati.unita = await Promise.all(moduli.map(async (modulo) => {
        const lezioni = await Promise.all(modulo.lesson_ids.map((id) => api.lessons.get_lesson(id)));
        return unitaDaModulo(modulo, lezioni, completati);
    }));
}




// ============ 10. EVENTI ============
// Clic su una card dell'elenco: apre l'unità
$("elenco-unita").addEventListener("click", (e) => {
    const card = e.target.closest(".unit-card");
    if (card) apriUnita(Number(card.dataset.numero));
});


// riprendi() nella card Riprendi: apre l'unità come se avessi cliccato la sua card
$("riprendi").addEventListener("click", (e) => {
    const pulsante = e.target.closest(".btn-continua");
    if (pulsante) apriUnita(Number(pulsante.dataset.numero));
});


// Clic su un passo del percorso: la lezione apre lezione.html, il trofeo pratica.html
$("percorso").addEventListener("click", (e) => {
    const passo = e.target.closest(".lesson");
    if (!passo) return;
    const pagina = passo.classList.contains("final") ? "pratica.html" : "lezione.html";
    location.href = `${pagina}?id=${encodeURIComponent(passo.dataset.id)}`;
});


// Burger nel banner: torna all'elenco delle unità
$("menu-btn").addEventListener("click", tornaAllElenco);


// Card della serie: apre/chiude il calendario (l'animazione è tutta nel CSS)
cardSerie.addEventListener("click", () => {
    const aperta = cardSerie.classList.toggle("aperta"); // toggle restituisce true se l'ha aggiunta
    $("btn-serie").setAttribute("aria-expanded", aperta);
});


// Menu laterale: la voce cliccata diventa quella attiva (non quelle ancora da fare, con data-presto)
document.querySelector(".nav").addEventListener("click", (e) => {
    const voce = e.target.closest(".nav-item");
    if (!voce || voce.hasAttribute("data-presto")) return;

    const attiva = document.querySelector(".nav-item.active");
    attiva.classList.remove("active");
    attiva.removeAttribute("aria-current");

    voce.classList.add("active");
    voce.setAttribute("aria-current", "page");
});

// Obiettivi e Impostazioni non ci sono ancora: il pop up "Prossimamente!" invece di una pagina vuota
for (const voce of document.querySelectorAll("[data-presto]")) {
    voce.addEventListener("click", (e) => {
        e.preventDefault();
        dialogoPresto.showModal();
    });
}

// Impara / Profilo: cambiano vista, non pagina
$("nav-impara").addEventListener("click", (e) => {
    e.preventDefault();
    mostraVista(null);
});
$("nav-profilo").addEventListener("click", (e) => {
    e.preventDefault();
    mostraVista("profilo");
    $("profilo-titolo").focus({ preventScroll: true });
});


// Profilo: esci ed elimina
$("btn-esci").addEventListener("click", esci);
$("btn-elimina").addEventListener("click", chiediEliminazione);

$("elimina-nome").addEventListener("input", (e) => {
    $("btn-elimina-ok").disabled = e.target.value.trim() !== utenteSalvato().username;
});
dialogoElimina.addEventListener("close", () => {
    if (dialogoElimina.returnValue === "si") eliminaProfilo();
});


// Su mobile la sidebar è una barra fissa in alto: ne misuro l'altezza e la passo al CSS
// (--barra-mobile), così il titolo dell'elenco si ferma subito sotto.
// ResizeObserver la rimisura da solo ogni volta che la barra cambia altezza.
new ResizeObserver(() => {
    document.documentElement.style.setProperty("--barra-mobile", `${sidebar.offsetHeight}px`);
}).observe(sidebar);




// ============ 11. AVVIO ============
// Prima si caricano i dati, poi si disegna
async function avvio() {
    const salvato = utenteSalvato();
    if (!salvato) return location.replace("index.html");           // nessun login: si torna al login

    // "Pratica" nel menu apre la prova del giorno (stesso id del backend: daily-AAAA-MM-GG-utente)
    $("nav-pratica").href = `pratica.html?id=${encodeURIComponent(`daily-${dataDiOggi()}-${salvato.username}`)}`;

    const api = await backend().catch(() => null);      // null = backend non raggiungibile
    const profilo = await caricaDatiUtente(api, salvato);

    await caricaUnita(api, profilo.completed);

    // Padronanza: punteggio migliore del quiz di ogni lezione.
    // Se get_quiz_scores non risponde, la card mostra "–" per tutte le lezioni invece di bloccare la pagina
    try {
        dati.punteggi = await api.gamification.get_quiz_scores(profilo.username);
    } catch (e) {
        console.warn("get_quiz_scores non disponibile:", e);
    }

    // se prima di aprire una lezione c'era un'unità aperta, si riparte da lì
    dati.unitaAperta = Number(sessionStorage.getItem("unitaAperta")) || null;

    disegnaStatistiche();
    disegnaCentro();
    controllaAI();

    // easter egg: una volta per sessione
    if (salvato.username.toLowerCase() === "g.mignogna" && !sessionStorage.getItem("terminaleVisto")) {
        sessionStorage.setItem("terminaleVisto", "1");
        avviaTerminale();
    }
}

avvio();
setInterval(controllaAI, AI.controlloOgniMs);