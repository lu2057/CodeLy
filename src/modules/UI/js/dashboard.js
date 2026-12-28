// =====================================================================
//  CodeLy · Dashboard
//
//  Indice:
//   1. Dati                dati della pagina (dal backend o di esempio) e configurazione AI
//   2. Costanti            valori fissi usati dal disegno e dalle animazioni
//   3. Utilità             piccole funzioni di supporto usate ovunque
//   4. Colonna centrale    elenco delle unità, banner, percorso, card "Riprendi"
//   5. Colonna destra      pillole, calendario della serie, livello, padronanza
//   6. Passaggi            animazioni e passaggio elenco ⇄ percorso
//   7. Motore AI           stato del motore AI (ai.is_available)
//   8. Aggiornare          funzioni per cambiare i dati, caricamento dal backend
//   9. Eventi              tutti gli addEventListener in un posto solo
//  10. Avvio
// =====================================================================




// ============ 1. DATI ============
// Quello che arriva già dal backend parte vuoto (null) e lo riempie avvio().
// Il resto sono dati di esempio, da sostituire man mano con quelli del backend.

const dati = {
    utente: null,   // { livello, xpTotali, serie } ← gamification.get_profile (caricaDatiUtente)

    giorniFatti: [], // giorni del mese con almeno un'attività superata (es. [3, 4, 10]) ← get_activity

    // Unità dell'elenco ← lessons.get_modules + get_lesson (caricaUnita). Ogni unità:
    // { id, numero, corso, titolo, stato, lezioni: [{ id, titolo, dettaglio, fatta }], prova: { id, fatta } }
    unita: null,

    unitaAperta: null, // numero dell'unità aperta; null = si vede l'elenco

    padronanza: [
        { nome: "Cicli", valore: 0 },
        { nome: "Liste", valore: 0 },
        { nome: "Dizionari", valore: 0 },
        { nome: "OOP", valore: 0 },
    ],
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


// Numero tra 0 e 100, arrotondato (per le barre). NaN (es. 0/0) vale 0
const percentBar = (n) => Math.max(0, Math.min(100, Math.round(n) || 0));

// HTML di un'icona dello sprite
const icona = (nome, classe = "") => `<svg class="icon ${classe}"><use href="#i-${nome}" /></svg>`;

// esc e dataDiOggi sono in comune.js


// Colori e ombra di un elemento (punto di partenza delle animazioni)
const stileDi = (el) => {
    const s = getComputedStyle(el);
    return { backgroundColor: s.backgroundColor, color: s.color, boxShadow: s.boxShadow };
};


//-----------LEZIONI-----------
// Quante lezioni di un'unità sono completate. Partono con indice 0 
const lezioniFatte = (u) => u.lezioni.filter((l) => l.fatta).length;


//-----------UNITA-------------
// L'unità aperta in questo momento (null se si vede l'elenco)
const unitaCorrente = () => dati.unita.find((u) => u.numero === dati.unitaAperta) ?? null;


// Riporta all'inizio tutto quello che scorre: colonne, elenco, percorso e, su mobile, la finestra.
function tornaInCima() {
    for (const zona of [main, $("elenco-unita"), $("percorso"), stats]) {
        zona.scrollTop = 0;
    }
    window.scrollTo(0, 0);
}




// ============ 4. COLONNA CENTRALE ============
// Etichetta in alto a destra di ogni card dell'elenco
const ETICHETTE_STATO = {
    disponibile: "In corso",
    completata: `${icona("check")} Completata`,
    bloccata: `${icona("lock")} Bloccata`,
};


function disegnaElenco({ unita }) {
    $("elenco-unita").innerHTML = unita.map((u) => 
        {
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
    $("unita-eyebrow").textContent = `UNITÀ ${unita.numero} · ${unita.corso.toUpperCase()}`;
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
        const etichetta = passo.stato === "corrente"
            ? `<span class="lesson-label">
                    <strong>${esc(passo.titolo)}</strong>
                    <span>${esc(passo.dettaglio)}</span>
                </span>`
            : "";

        return `<li>
                <button class="lesson ${classe} ${passo.finale ? "final" : ""}" style="--x: ${x}px" type="button"
                data-id="${esc(passo.id)}" ${passo.stato === "bloccata" ? "disabled" : ""}
                aria-label="${esc(passo.titolo)} (${passo.stato})">
                ${simbolo}${etichetta}
                </button>
            </li>`;
    }).join("");
}


//---------------- Card "Riprendi da qui" --------------------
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


// Disegna la schermata: elenco + riprendi / banner + percorso.
// Il CSS nasconde l'altra vista leggendo data-vista.
function disegnaCentro() {
    const aperta = unitaCorrente();

    main.dataset.vista = aperta ? "percorso" : "elenco";

    if (aperta) {
        disegnaBanner(aperta);
        disegnaPercorso(aperta);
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
    // giorno della serie = almeno un'attività superata (regola del backend); l'obiettivo di XP non c'entra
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


function disegnaPadronanza({ padronanza }) {
    $("padronanza").innerHTML = padronanza.map((voce) => `
        <div>
            <div class="mastery-row">
                <span>${esc(voce.nome)}</span>
                <span>${percentBar(voce.valore)}%</span>
            </div>
            <div class="bar">
                <span class="bar-fill" style="--v: ${percentBar(voce.valore)}%"></span>
            </div>
        </div>`
    ).join("");
}


// Tutta la colonna destra (dipende dai dati dell'utente)
function disegnaStatistiche() {
    disegnaPillole(dati);
    disegnaCalendario(dati);
    disegnaLivello(dati);
    disegnaPadronanza(dati);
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




// ============ 7. MOTORE AI ============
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




// ============ 8. AGGIORNARE I DATI ============
// Dati dell'utente → ridisegna la colonna destra.
// Prova dalla console: aggiorna({ utente: { livello: 2, xpTotali: 250, serie: 3 } })
function aggiorna(modifiche) {
    Object.assign(dati, modifiche);
    disegnaStatistiche();
}


//----------------- CARICAMENTO DAL BACKEND -----------------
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
    // Se il backend non ha ancora get_activity, il calendario resta vuoto invece di bloccare la pagina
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


// "python" → "Python"
const maiuscola = (testo) => testo.charAt(0).toUpperCase() + testo.slice(1);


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



// ============ 9. EVENTI ============
// APERTURA UNITA
$("elenco-unita").addEventListener("click", (e) => {
    const card = e.target.closest(".unit-card");
    if (card) apriUnita(Number(card.dataset.numero));
});


// "Continua" nella card Riprendi: apre l'unità come se avessi cliccato la sua card
$("riprendi").addEventListener("click", (e) => {
    const pulsante = e.target.closest(".btn-continua");
    if (pulsante) apriUnita(Number(pulsante.dataset.numero));
});


// APERTURA LEZIONE - la lezione apre lezione.html, il trofeo pratica.html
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


// Menu laterale: la voce cliccata diventa quella attiva.
// Le altre pagine non esistono ancora: per ora cambia solo l'aspetto.
document.querySelector(".nav").addEventListener("click", (e) => {
    const voce = e.target.closest(".nav-item");
    if (!voce) return;
    //e.preventDefault();   // i link hanno href="#": senza questo la pagina salterebbe in cima

    const attiva = document.querySelector(".nav-item.active");
    attiva.classList.remove("active");
    attiva.removeAttribute("aria-current");

    voce.classList.add("active");
    voce.setAttribute("aria-current", "page");
});


// Su mobile la sidebar è una barra fissa in alto: ne misuro l'altezza e la passo al CSS
// (--barra-mobile), così il titolo dell'elenco si ferma subito sotto.
// ResizeObserver la rimisura da solo ogni volta che la barra cambia altezza.
new ResizeObserver(() => {
    document.documentElement.style.setProperty("--barra-mobile", `${sidebar.offsetHeight}px`);
}).observe(sidebar);




// ============ 10. AVVIO ============
// Prima si caricano i dati, poi si disegna
async function avvio() {
    const salvato = JSON.parse(localStorage.getItem("profilo"));    // lo salva login.js
    if (!salvato) return location.replace("index.html");           // nessun login: si torna al login

    // "Pratica" nel menu apre la prova del giorno (stesso id del backend: daily-AAAA-MM-GG)
    $("nav-pratica").href = `pratica.html?id=daily-${dataDiOggi()}`;

    const api = await backend().catch(() => null);      // null = backend non raggiungibile
    const profilo = await caricaDatiUtente(api, salvato);

    await caricaUnita(api, profilo.completed);

    // Padronanza: % di tentativi riusciti per ogni unità (null = nessun tentativo)
    try {
        const tassi = await api.gamification.get_success_rates(profilo.username);
        // shortcut: non sappiamo se arrivano 0-1 o 0-100; se nessun valore supera 1 sono frazioni.
        // Quando il formato è certo, togliere la riga di scala
        const scala = Object.values(tassi).some((v) => v > 1) ? 1 : 100;
        dati.padronanza = dati.unita.map((u) => ({ nome: u.titolo, valore: (tassi[u.id] ?? 0) * scala }));
    } catch (e) {
        console.warn("get_success_rates non disponibile:", e);
    }

    // se prima di aprire una lezione c'era un'unità aperta, si riparte da lì
    dati.unitaAperta = Number(sessionStorage.getItem("unitaAperta")) || null;

    disegnaStatistiche();
    disegnaCentro();
    controllaAI();
}

avvio();
setInterval(controllaAI, AI.controlloOgniMs);
