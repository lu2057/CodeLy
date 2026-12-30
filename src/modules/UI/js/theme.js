// =====================================================================
//  CodeLy · Tema chiaro/scuro (pagina di login)    ---- SVILUPPI FUTURI -> DA AGGIUNGERE A TUTTE LE PAGINE ----
//
//  Applica quello salvato e lo cambia al clic sul pulsante.
// =====================================================================

const root = document.documentElement;

// localStorage resta anche chiudendo il browser.
const themeSaved = localStorage.getItem("theme");
if (themeSaved) root.dataset.theme = themeSaved;

document.querySelector("#theme-toggle").addEventListener("click", () => {
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    const apply = () => {
        root.dataset.theme = next;
        localStorage.setItem("theme", next);
    };

    // dissolvenza tra i due temi, nei browser che la supportano
    if (document.startViewTransition) {
        document.startViewTransition(apply);
    } else {
        apply();
    }
});
