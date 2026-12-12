document.addEventListener("DOMContentLoaded", () => {
    setInterval(() => {
        const activeTag = document.activeElement.tagName;
        if (activeTag !== "INPUT" && activeTag !== "TEXTAREA") {
            window.location.reload();
        }
    }, 15000);
});
