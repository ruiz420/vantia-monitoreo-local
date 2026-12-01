// Chat de soporte (100 % local): muestra la respuesta del robot con acciones, guías relacionadas y sugerencias.
// Usa los helpers globales de app.js ($, api, activatePanel).
(function () {
  const esc = escaparHtml;  // definida en app.js (se carga antes)

  async function pedir(cuerpo) {
    return api("/api/support_chat", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(cuerpo),
    });
  }

  function chips(lista, clase) {
    return (lista || []).map((x, i) => `<button class="support-chip ${clase}" type="button" data-i="${i}">${esc(x.texto)}</button>`).join("");
  }

  function pintar(datos) {
    const titulo = datos.titulo ? `<strong>${esc(datos.titulo)}</strong>\n` : "";
    $("supportAnswer").innerHTML = `<span style="white-space:pre-wrap">${titulo}${esc(datos.answer || "")}</span>`;
    const acciones = (datos.acciones || []).map((a) => ({texto: a.texto, a}));
    const relacionadas = (datos.relacionadas || []).map((r) => ({texto: r.titulo, r}));
    const sugerencias = (datos.sugerencias || []).map((s) => ({texto: s, s}));
    $("supportExtras").innerHTML =
      (acciones.length ? `<div class="support-chip-row" data-grupo="acciones">${chips(acciones, "accion")}</div>` : "") +
      (relacionadas.length ? `<span class="support-section-label">Guías relacionadas</span><div class="support-chip-row" data-grupo="relacionadas">${chips(relacionadas, "")}</div>` : "") +
      (sugerencias.length ? `<span class="support-section-label">Prueba preguntando</span><div class="support-chip-row" data-grupo="sugerencias">${chips(sugerencias, "")}</div>` : "");
    $("supportExtras").onclick = (ev) => {
      const boton = ev.target.closest("button[data-i]");
      if (!boton) return;
      const i = Number(boton.dataset.i);
      const grupo = boton.parentElement.dataset.grupo;
      if (grupo === "acciones") {
        const a = acciones[i].a;
        if (a.panel) activatePanel(a.panel);
        else if (a.entrada) abrir(a.entrada);
      } else if (grupo === "relacionadas") {
        abrir(relacionadas[i].r.id);
      } else {
        $("supportQuestion").value = sugerencias[i].s;
        window.soporteEnviar();
      }
    };
  }

  async function abrir(id) {
    try { pintar(await pedir({accion: "entrada", id})); } catch (err) { $("supportAnswer").textContent = err.message; }
  }

  window.soporteEnviar = async function () {
    const pregunta = $("supportQuestion").value;
    $("supportAnswer").textContent = "Buscando...";
    try {
      pintar(await pedir({question: pregunta}));
    } catch (err) {
      $("supportAnswer").textContent = `No pude consultar el asistente: ${err.message}`;
    }
  };

  $("supportDiagBtn").addEventListener("click", async () => {
    $("supportAnswer").textContent = "Revisando el último error y la configuración...";
    try { pintar(await pedir({accion: "diagnosticar"})); } catch (err) { $("supportAnswer").textContent = err.message; }
  });

  $("supportCopyBtn").addEventListener("click", async () => {
    try {
      const datos = await pedir({accion: "copiar_diagnostico"});
      try {
        await navigator.clipboard.writeText(datos.texto);
        $("supportAnswer").textContent = "Diagnóstico copiado. Pégalo en tu mensaje a soporte (no incluye claves ni cookies).";
      } catch (_) {
        $("supportAnswer").textContent = datos.texto;  // sin permiso de portapapeles: se muestra para copiarlo a mano
      }
    } catch (err) {
      $("supportAnswer").textContent = err.message;
    }
  });

  $("supportQuestion").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && !ev.shiftKey) {
      ev.preventDefault();
      window.soporteEnviar();
    }
  });
})();
