/* Tema claro / oscuro. Se carga en el <head> para aplicar el tema guardado antes de pintar (sin parpadeo);
   la preferencia vive solo en este navegador (localStorage). */
(function () {
  const raiz = document.documentElement;
  let guardado = "dark";
  try { guardado = localStorage.getItem("vantiaTema") === "light" ? "light" : "dark"; } catch (e) {}
  raiz.setAttribute("data-theme", guardado);

  function aplicar(tema) {
    raiz.setAttribute("data-theme", tema);
    try { localStorage.setItem("vantiaTema", tema); } catch (e) {}
    const boton = document.getElementById("themeToggle");
    if (boton) boton.setAttribute("aria-pressed", String(tema === "light"));
  }

  document.addEventListener("DOMContentLoaded", () => {
    const boton = document.getElementById("themeToggle");
    if (!boton) return;
    boton.setAttribute("aria-pressed", String(raiz.getAttribute("data-theme") === "light"));
    boton.addEventListener("click", () => aplicar(raiz.getAttribute("data-theme") === "light" ? "dark" : "light"));
  });
})();
