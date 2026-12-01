//=================== COLLEGAMENTO AL BACKEND (pywebview) =====================
//
//USATA DA:
//1. login.js
//2. dashboard.js



function backend() {
    if (window.pywebview?.api) return Promise.resolve(window.pywebview.api);

    return new Promise((pronto, fallito) => {
        window.addEventListener("pywebviewready", () => pronto(window.pywebview.api), { once: true });
        setTimeout(fallito, 3000);
    });
}