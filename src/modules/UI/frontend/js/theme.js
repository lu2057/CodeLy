const root = document.documentElement;

const themeSaved = localStorage.getItem("theme");
//local storage è una memoria del browser, quindi quando si chiude il sito riparte dal tema che era salvato
if (themeSaved) root.dataset.theme = themeSaved;

document.querySelector("#theme-toggle").addEventListener("click", () => {
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    const apply = () => {
        root.dataset.theme = next;
        localStorage.setItem("theme", next);
    };

    if (document.startViewTransition) {
        document.startViewTransition(apply);
    } else {
        apply();
    }
});