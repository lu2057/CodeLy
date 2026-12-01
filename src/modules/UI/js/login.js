// =====================================================================
//  CodeLingo · Login
//  Controlla il nome con il backend (gamification.login) e apre la dashboard.
//  Funziona solo dentro l'app: python -m src.main
// =====================================================================

const form = document.querySelector(".login-form");
const campo = document.querySelector("#username");
const errore = document.querySelector("#username-errore");
const pulsante = form.querySelector(".btn-primario");

const testoPulsante = pulsante.textContent;



// ============ MESSAGGIO DI ERRORE SOTTO IL CAMPO ============
// aria-invalid colora il campo (CSS) e lo segnala ai lettori di schermo
function mostraErrore(testo) {
    errore.textContent = testo;
    campo.setAttribute("aria-invalid", "true");
    campo.focus();
}

function togliErrore() {
    errore.textContent = "";
    campo.removeAttribute("aria-invalid");
}



// ============ ACCESSO ============
async function accedi(nome) {
    pulsante.disabled = true;
    pulsante.textContent = "Accesso in corso…";


    let api;
    try {
        api = await backend();
    } catch {
        mostraErrore("Backend non raggiungibile. Apri l'app con python -m src.main.");
        return riattivaPulsante();
    }

    try {
        const profilo = await api.gamification.login(nome);
        
        localStorage.setItem("profilo", JSON.stringify(profilo)); // la dashboard leggerà da localStorage chi è entrato
        location.href = "dashboard.html";      
    } catch (e) {
        // un errore Python arriva qui con lo stesso nome: KeyError = utente inesistente
        if (e.name === "KeyError") {
            mostraErrore("Profilo non trovato. Controlla il nome o crea un nuovo profilo.");
        } else {
            mostraErrore("Qualcosa è andato storto. Riprova.");
        }
        riattivaPulsante();
    }
}

function riattivaPulsante() {
    pulsante.disabled = false;
    pulsante.textContent = testoPulsante;
}



// ============ EVENTI ============
form.addEventListener("submit", (e) => {
    e.preventDefault();     // niente invio "classico": ci pensa accedi()

    const nome = campo.value.trim();
    if (!nome) return mostraErrore("Inserisci il tuo nome utente.");

    accedi(nome);
});

// appena si ricomincia a scrivere, l'errore sparisce
campo.addEventListener("input", togliErrore);