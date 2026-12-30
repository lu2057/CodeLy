// =====================================================================
//  CodeLy · Collegamento al backend (pywebview)
//
//  Lo usano tutte le pagine. backend() dà window.pywebview.api quando è pronta;
//  se dopo 3 s non arriva (pagina aperta fuori dall'app) la Promise fallisce.
// =====================================================================




function backend() {
    if (window.pywebview?.api) return Promise.resolve(window.pywebview.api);

    return new Promise((pronto, fallito) => {
        window.addEventListener("pywebviewready", () => pronto(window.pywebview.api), { once: true });
        setTimeout(fallito, 3000);
    });
}
