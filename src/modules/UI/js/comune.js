// =====================================================================
//  CodeLy · Codice comune a più pagine
//  Lo usano dashboard, lezione e pratica.
//  Va caricato prima dello script della pagina, come backend.js.
//
//   1. esc             testo sicuro nell'HTML
//   2. colora          evidenziazione del codice Python, stile VS Code
//   3. testoLezione    markdown semplice (testi delle lezioni e delle prove)
//   4. Date            dataDiOggi (AAAA-MM-GG, come gli id daily- del backend)
// =====================================================================




// ============ 1. ESC ============
// Testi che arrivano dal backend o dall'AI: mai nell'HTML senza escape
const esc = (testo) => String(testo).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[c]);




// ============ 2. COLORA ============
// Ogni pezzo di codice diventa uno <span class="c-..."> con il colore del suo tipo.
// I colori sono in codice.css. Nessun pezzo contiene un a capo: si può dividere l'HTML per righe.
// shortcut: le stringhe su più righe (""" … """) non vengono riconosciute; basta per gli esercizi

const PAROLE_CHIAVE = new Set([
    "def", "class", "return", "if", "elif", "else", "for", "while", "in", "not", "and", "or",
    "is", "import", "from", "as", "try", "except", "finally", "raise", "with", "pass",
    "break", "continue", "lambda", "yield", "global", "nonlocal", "del", "assert",
]);
const COSTANTI = new Set(["True", "False", "None"]);
const PREDEFINITE = new Set([
    "print", "range", "len", "input", "int", "float", "str", "bool", "list", "dict", "set",
    "tuple", "sum", "min", "max", "abs", "round", "sorted", "enumerate", "zip", "type",
    "isinstance", "map", "filter", "any", "all", "open",
]);

// commento | stringa | numero | parola | parentesi | operatore
const PEZZI = /(#[^\n]*)|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|(\b\d+(?:\.\d+)?\b)|([A-Za-z_]\w*)|([()[\]{}])|([-+*/%=<>!&|^~:.,]+)/g;

// colori delle parentesi in base a quanto sono annidate, come VS Code
const LIVELLI_PARENTESI = 3;

function colora(codice) {
    let html = "";
    let fine = 0;
    let livello = 0;            // quante parentesi sono aperte
    let dopoDef = false;        // la parola dopo def/class è il nome della funzione

    for (const m of codice.matchAll(PEZZI)) {
        html += esc(codice.slice(fine, m.index));
        fine = m.index + m[0].length;
        const [pezzo, commento, stringa, numero, parola, parentesi] = m;

        let classe = "c-operatore";
        if (commento) classe = "c-commento";
        else if (stringa) classe = "c-stringa";
        else if (numero) classe = "c-numero";
        else if (parentesi) {
            const chiude = ")]}".includes(parentesi);
            if (chiude) livello = Math.max(0, livello - 1);
            classe = `c-parentesi-${livello % LIVELLI_PARENTESI}`;
            if (!chiude) livello++;
        } else if (parola) {
            const chiamata = /^\s*\(/.test(codice.slice(fine));    // seguita da "("
            if (dopoDef) classe = "c-definizione";
            else if (PAROLE_CHIAVE.has(parola)) classe = "c-parola";
            else if (COSTANTI.has(parola)) classe = "c-costante";
            else if (parola === "self") classe = "c-self";
            else if (PREDEFINITE.has(parola) || chiamata) classe = "c-funzione";
            else classe = "c-variabile";
            dopoDef = parola === "def" || parola === "class";
        }

        html += `<span class="${classe}">${esc(pezzo)}</span>`;
    }
    return html + esc(codice.slice(fine));
}




// ============ 3. TESTO LEZIONE (markdown minimo) ============
// ```blocchi di codice```, `codice` dentro una frase, riga vuota = nuovo paragrafo.
// shortcut: markdown minimo; se i testi usano titoli, liste o grassetti, va esteso qui
function testoLezione(contenuto) {
    return contenuto
        .split(/```[a-z]*\n?/i)     // pezzi dispari = dentro un blocco di codice
        .map((pezzo, i) => {
            if (i % 2) return `<pre><code>${colora(pezzo.replace(/\n$/, ""))}</code></pre>`;

            return pezzo
                .split(/\n\s*\n/)
                .filter((p) => p.trim())
                .map((p) => `<p>${esc(p.trim()).replace(/`([^`]+)`/g, "<code>$1</code>")}</p>`)
                .join("");
        })
        .join("");
}




// ============ 4. DATE ============
// La data di oggi come AAAA-MM-GG, nell'ora del computer (toISOString userebbe l'ora UTC)
function dataDiOggi() {
    const d = new Date();
    const due = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${due(d.getMonth() + 1)}-${due(d.getDate())}`;
}