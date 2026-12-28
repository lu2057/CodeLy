//=================== COLLEGAMENTO AL BACKEND (pywebview) =====================
//
//USATA DA TUTTE LE PAGINE


function backend() {
    if (window.pywebview?.api) return Promise.resolve(window.pywebview.api);

    return new Promise((pronto, fallito) => {
        window.addEventListener("pywebviewready", () => pronto(window.pywebview.api), { once: true });
        setTimeout(fallito, 3000);
    });
}