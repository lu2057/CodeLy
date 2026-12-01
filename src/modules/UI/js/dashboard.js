// =====================================================================
//  CodeLy · Dashboard
//
//  Indice:
//   1. Dati                dati di esempio (in futuro dal backend) e configurazione AI
//   2. Costanti            valori fissi usati dal disegno e dalle animazioni
//   3. Utilità             piccole funzioni di supporto usate ovunque
//   4. Colonna centrale    elenco delle unità, banner, percorso, card "Riprendi"
//   5. Colonna destra      pillole, calendario della serie, obiettivo, padronanza
//   6. Passaggi            animazioni e passaggio elenco ⇄ percorso
//   7. Motore AI           controllo dello stato di Ollama
//   8. Aggiornare          funzioni per cambiare i dati e ridisegnare, profilo dal backend
//   9. Eventi              tutti gli addEventListener in un posto solo
//  10. Avvio
// =====================================================================




// ============ 1. DATI ============
// Quello che arriva già dal backend parte vuoto (null) e lo riempie avvio().
// Il resto sono dati di esempio, da sostituire man mano con quelli del backend.

// Crea le lezioni di un'unità a partire dai titoli (id da 1 in su)
const lezioniDa = (titoli) =>
    titoli.map((titolo, i) => ({ id: i + 1, titolo, dettaglio: "Teoria + quiz + 1 esercizio" }));


const dati = {
    utente: null,   // { livello, xpTotali, serie } ← gamification.get_profile (caricaUtente)

    oggi: {
        xp: 0,
        obiettivo: 50,
    }, // il giorno di oggi lo prendo dalla data vera (new Date)

    giorniFatti: [], // giorni del mese corrente con obiettivo raggiunto (es. [3, 4, 10])

    // Unità mostrate nell'elenco. lezioneCorrente = id della lezione attuale:
    // quelle prima sono completate, quelle dopo bloccate. Il "numero" deve essere unico.
    unita: [
        {
            numero: 1,
            corso: "Python base",
            titolo: "Variabili e tipi",
            descrizione: "Dai un nome ai dati e scopri che forma hanno",
            lezioneCorrente: 1,
            lezioni: lezioniDa(["Cos'è una variabile", "Numeri", "Stringhe", "Booleani", "Input e output"]),
        },
        {
            numero: 2,
            corso: "Python base",
            titolo: "Cicli e liste",
            descrizione: "Ripeti istruzioni e lavora con sequenze",
            lezioneCorrente: 1,
            lezioni: lezioniDa(["Le liste", "Indici e slicing", "Il ciclo for", "Il ciclo while", "Cicli annidati", "Liste e cicli insieme"]),
        },
        {
            numero: 3,
            corso: "Python base",
            titolo: "Funzioni",
            descrizione: "Raccogli il codice in blocchi riutilizzabili",
            lezioneCorrente: 1,
            lezioni: lezioniDa(["Definire una funzione", "Parametri", "Valori di ritorno", "Variabili locali", "Funzioni che chiamano funzioni"]),
        },
        {
            numero: 4,
            corso: "Python base",
            titolo: "Dizionari",
            descrizione: "Associa chiavi e valori per organizzare i dati",
            lezioneCorrente: 1,
            lezioni: lezioniDa(["Creare un dizionario", "Leggere e modificare", "Scorrere un dizionario", "Dizionari e liste insieme"]),
        },
    ],

    unitaAperta: null, // numero dell'unità aperta; null = si vede l'elenco

    padronanza: [
        { nome: "Cicli", valore: 0 },
        { nome: "Liste", valore: 0 },
        { nome: "Dizionari", valore: 0 },
        { nome: "OOP", valore: 0 },
    ],
};


// Motore AI locale (Ollama sulla porta di default)
const AI = {
    url: "http://localhost:11434",
    modello: "qwen2.5-coder:7b",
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


// Numero tra 0 e 100, arrotondato (per le barre)
const pct = (n) => Math.max(0, Math.min(100, Math.round(n)));

// HTML di un'icona dello sprite
const icona = (nome, classe = "") => `<svg class="icon ${classe}"><use href="#i-${nome}" /></svg>`;

// Testi che arrivano dall'AI o dal backend: mai nell'HTML senza escape
const esc = (testo) => String(testo).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[c]);


// Colori e ombra di un elemento (punto di partenza delle animazioni)
const stileDi = (el) => {
    const s = getComputedStyle(el);
    return { backgroundColor: s.backgroundColor, color: s.color, boxShadow: s.boxShadow };
};


//-----------LEZIONI-----------
// Posizione della lezione corrente nell'array delle lezioni.
// Il numero di lezione parte da 1 e non è mai zero: 0, negativi o valori non validi -
// - valgono come "prima lezione". Un numero oltre l'ultima lezione = unità finita.
function indiceCorrente(lezioni, numero) {
    const indice = lezioni.findIndex((l) => l.id === numero);
    if (indice !== -1) return indice;

    if (numero > lezioni[lezioni.length - 1]?.id) return lezioni.length;

    console.warn(`lezioneCorrente "${numero}" non valida: parto dalla prima lezione`);
    return 0;
}

// Quante lezioni di un'unità sono completate, e se l'unità è finita
const lezioniFatte = (u) => indiceCorrente(u.lezioni, Number(u.lezioneCorrente));
const unitaFinita = (u) => lezioniFatte(u) >= u.lezioni.length;


//-----------UNITA-------------
// Stato di un'unità nell'elenco, come per le lezioni del percorso:
// la prima è sempre aperta, le altre si sbloccano quando finisci quella prima.
function statoUnita(unita, i) {
    if (unitaFinita(unita[i])) return "completata";
    if (i === 0 || unitaFinita(unita[i - 1])) return "disponibile";
    return "bloccata";
}

// L'unità aperta in questo momento (null se si vede l'elenco)
const unitaCorrente = () => dati.unita.find((u) => u.numero === dati.unitaAperta) ?? null;


// Riporta all'inizio tutto quello che scorre: colonne, elenco, percorso
// e, su mobile, la finestra. Su un elemento che non scorre non fa niente.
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
    $("elenco-unita").innerHTML = unita.map((u, i) => 
        {
            const totale = u.lezioni.length;
            const fatte = lezioniFatte(u);
            const stato = statoUnita(unita, i);

            return `<li>
                    <button class="unit-card ${stato}" type="button" data-numero="${u.numero}"
                    ${stato === "bloccata" ? "disabled" : ""}>
                        <span class="unit-card-head">
                            <span class="unit-eyebrow">UNITÀ ${u.numero} · ${esc(u.corso.toUpperCase())}</span>
                            <span class="unit-status">${ETICHETTE_STATO[stato]}</span>
                        </span>
                        <span class="unit-card-title">${esc(u.titolo)}</span>
                        <span class="unit-desc">${esc(u.descrizione)}</span>
                        <span class="unit-card-progress">
                            <span class="bar"><span class="bar-fill" style="--v: ${pct((fatte / totale) * 100)}%"></span></span>
                            <span>${fatte}/${totale} lezioni</span>
                        </span>
                    </button>
                </li>`;
    }).join("");
}


function disegnaBanner(unita) {
    $("unita-eyebrow").textContent = `UNITÀ ${unita.numero} · ${unita.corso.toUpperCase()}`;
    $("unita-titolo").textContent = unita.titolo;
    $("unita-descrizione").textContent = unita.descrizione;
}


function disegnaPercorso({ lezioni, lezioneCorrente }) {
    const corrente = indiceCorrente(lezioni, Number(lezioneCorrente));

    const stati = {
        completata: { classe: "done", icona: icona("check") },
        corrente: { classe: "current", icona: icona("play", "fill") },
        bloccata: { classe: "locked", icona: icona("lock") },
    };

    $("percorso").innerHTML = lezioni.map((lezione, i) => {
        let nome = "bloccata";
        if (i < corrente) nome = "completata";
        else if (i === corrente) nome = "corrente";

        const x = Math.round(-84 * Math.sin((i * Math.PI) / 4)) || 0; // zig-zag del percorso
        const etichetta = nome === "corrente"
            ? `<span class="lesson-label">
                    <strong>${esc(lezione.titolo)}</strong>
                    <span>${esc(lezione.dettaglio)}</span>
                </span>`
            : "";

        return `<li>
                <button class="lesson ${stati[nome].classe}" style="--x: ${x}px" type="button"
                data-id="${lezione.id}" ${nome === "bloccata" ? "disabled" : ""}
                aria-label="${esc(lezione.titolo)} (${nome})">
                ${stati[nome].icona}${etichetta}
                </button>
            </li>`;
    }).join("");
}


// Card "Riprendi da qui" (colonna destra, ma dipende dalle unità: si disegna con l'elenco)
function disegnaRiprendi({ unita }) {
    // l'unità in corso è quella "disponibile" (la stessa che nell'elenco è verde).
    // _ = parametro che non serve: di findIndex mi interessa solo l'indice
    const i = unita.findIndex((_, indice) => statoUnita(unita, indice) === "disponibile");

    // nessuna disponibile = tutte completate
    if (i === -1) {
        $("riprendi").innerHTML = `<p class="card-sub">Hai completato tutte le unità. Ottimo lavoro!</p>`;
        return;
    }


    const u = unita[i];
    const totale = u.lezioni.length;
    const fatte = lezioniFatte(u);
    const prossima = u.lezioni[fatte];   // le lezioni partono da 0: dopo 2 fatte, la prossima è la [2]

    $("riprendi").innerHTML = `
        <p class="riprendi-eyebrow">UNITÀ ${u.numero} · ${esc(u.titolo.toUpperCase())}</p>
        <p class="riprendi-titolo">${esc(prossima.titolo)}</p>
        <p class="card-sub">Lezione ${fatte + 1} di ${totale}</p>

        <div class="riprendi-progresso">
            <div class="bar"><span class="bar-fill" style="--v: ${pct((fatte / totale) * 100)}%"></span></div>
            <span>${fatte}/${totale}</span>
        </div>

        <button class="btn-continua" type="button" data-numero="${u.numero}">
            Continua ${icona("play", "fill")}
        </button>`;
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
function cellaGiorno(data, { mese, giornoOggi, giorniFatti, oggi }) {
    const g = data.getDate();
    const nelMese = data.getMonth() === mese;      // i giorni del mese prima/dopo sono "fuori"
    const èOggi = nelMese && g === giornoOggi;
    // oggi conta come fatto solo se l'obiettivo è raggiunto
    const fatto = nelMese && (èOggi ? oggi.xp >= oggi.obiettivo : giorniFatti.includes(g));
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
function disegnaCalendario({ giorniFatti, oggi }) {
    const adesso = new Date();
    const mese = adesso.getMonth();     // 0 = gennaio … 11 = dicembre
    const anno = adesso.getFullYear();
    const info = { mese, giornoOggi: adesso.getDate(), giorniFatti, oggi };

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


function disegnaObiettivo({ oggi }) {
    const mancanti = Math.max(0, oggi.obiettivo - oggi.xp);
    const barra = $("barra-obiettivo");

    $("xp-giornalieri").textContent = `${oggi.xp} / ${oggi.obiettivo} XP`;
    $("obiettivo-testo").textContent =
        mancanti > 0 ? `Ancora ${mancanti} XP per mantenere la serie` : "Obiettivo raggiunto: la serie è al sicuro";
    barra.setAttribute("aria-valuenow", Math.min(oggi.xp, oggi.obiettivo));
    barra.setAttribute("aria-valuemax", oggi.obiettivo);
    barra.firstElementChild.style.setProperty("--v", `${pct((oggi.xp / oggi.obiettivo) * 100)}%`);
}


function disegnaPadronanza({ padronanza }) {
    $("padronanza").innerHTML = padronanza.map((voce) => `
        <div>
            <div class="mastery-row">
                <span>${esc(voce.nome)}</span>
                <span>${pct(voce.valore)}%</span>
            </div>
            <div class="bar">
                <span class="bar-fill" style="--v: ${pct(voce.valore)}%"></span>
            </div>
        </div>`
    ).join("");
}


// Tutta la colonna destra (dipende dai dati dell'utente)
function disegnaStatistiche() {
    disegnaPillole(dati);
    disegnaCalendario(dati);
    disegnaObiettivo(dati);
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
    try {
        const risposta = await fetch(`${AI.url}/api/tags`, { signal: AbortSignal.timeout(3000) });
        const { models = [] } = await risposta.json();

        if (models.some((m) => m.name === AI.modello)) {
            mostraAI("", "Motore AI attivo", `Locale · ${AI.modello}`);
        } else {
            mostraAI("warn", "Modello non trovato", `Locale · manca ${AI.modello}`);
        }
    } catch {
        mostraAI("offline", "Motore AI non attivo", "Locale · nessuna risposta");
    }
}




// ============ 8. AGGIORNARE I DATI ============
// Per ora le chiama solo la console (per provare). In futuro le chiamerà il codice
// che riceve i risultati di un esercizio o i dati dal backend.

// Dati dell'utente → ridisegna la colonna destra.
// Prova dalla console: aggiorna({ oggi: { xp: 60, obiettivo: 50 } })
function aggiorna(modifiche) {
    Object.assign(dati, modifiche);
    disegnaStatistiche();
}

// Dati di una singola unità → ridisegna la colonna centrale.
// Prova dalla console: aggiornaUnita(2, { lezioneCorrente: 4 })
function aggiornaUnita(numero, modifiche) {
    const unita = dati.unita.find((u) => u.numero === numero);
    if (!unita) return console.warn(`Unità ${numero} non trovata`);
    Object.assign(unita, modifiche);
    disegnaCentro();
}

// Profilo di chi ha fatto il login (login.js lo salva in localStorage) → dati.utente.
// Chiede al backend i dati aggiornati; se non risponde restano quelli salvati al login.
// Riempie solo i dati: il disegno lo fa avvio(). Restituisce false se non c'è nessun login.
async function caricaUtente() {
    const salvato = JSON.parse(localStorage.getItem("profilo"));
    if (!salvato) {
        location.replace("index.html");     // nessun login: si torna al login
        return false;
    }

    let profilo = salvato;
    try {
        const api = await backend();
        profilo = await api.gamification.get_profile(salvato.username);
    } catch {
        // backend non raggiungibile: si usano i dati salvati
    }

    // i nomi del backend (Python) → quelli usati dalla dashboard
    dati.utente = { livello: profilo.level, xpTotali: profilo.xp, serie: profilo.streak };
    return true;
}



// ============ 9. EVENTI ============
// Clic su una card dell'elenco: apre la sua unità
$("elenco-unita").addEventListener("click", (e) => {
    const card = e.target.closest(".unit-card");
    if (card) apriUnita(Number(card.dataset.numero));
});


// "Continua" nella card Riprendi: apre l'unità come se avessi cliccato la sua card
$("riprendi").addEventListener("click", (e) => {
    const pulsante = e.target.closest(".btn-continua");
    if (pulsante) apriUnita(Number(pulsante.dataset.numero));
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
    e.preventDefault();   // i link hanno href="#": senza questo la pagina salterebbe in cima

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
    if (!await caricaUtente()) return;

    disegnaStatistiche();
    disegnaCentro();
    controllaAI();
}

avvio();
setInterval(controllaAI, AI.controlloOgniMs);