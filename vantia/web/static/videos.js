// Panel "Videos": descargar (yt-dlp), dividir y comprimir (FFmpeg). Usa $ y api de app.js.
(function () {
  let trabajo = null;
  let temporizador = null;

  const esc = escaparHtml;  // definida en app.js (se carga antes)

  function opcionesProceso() {
    return {
      partes: Number($("videosPartes").value) || 1,
      tamano_mb: $("videosTamano").value ? Number($("videosTamano").value) : null,
      altura_salida: Number($("videosAltura").value) || 720,
    };
  }

  async function cargar() {
    try {
      const datos = await api("/api/videos");
      $("videosYtdlpTag").textContent = datos.ytdlp_instalado ? "yt-dlp listo" : "yt-dlp sin instalar";
      $("videosYtdlpBtn").textContent = datos.ytdlp_instalado ? "Actualizar yt-dlp" : "Instalar yt-dlp";
      const actual = $("videosArchivo").value;
      $("videosArchivo").innerHTML = '<option value="">Elige un video de la carpeta Videos…</option>' +
        (datos.archivos || []).map((a) =>
          `<option value="${esc(a.ruta)}">${esc((a.carpeta ? a.carpeta + " / " : "") + a.nombre)} · ${a.mb} MB</option>`).join("");
      if ([...$("videosArchivo").options].some((o) => o.value === actual)) $("videosArchivo").value = actual;
      $("videosArchivos").innerHTML = (datos.archivos || []).length
        ? `<table><thead><tr><th>Archivo</th><th>Carpeta</th><th>Tamaño</th><th>Fecha</th></tr></thead><tbody>${
            datos.archivos.slice(0, 15).map((a) =>
              `<tr><td>${esc(a.nombre)}</td><td>${esc(a.carpeta || "Videos")}</td><td>${a.mb} MB</td><td>${esc(a.fecha)}</td></tr>`).join("")
          }</tbody></table>`
        : '<p class="hint">Aún no hay videos en la carpeta.</p>';
      if (!datos.ffmpeg) $("videosEstado").textContent = "Falta FFmpeg";
    } catch (err) {
      $("videosLog").textContent = err.message;
    }
  }

  async function iniciar(accion, payload) {
    try {
      const datos = await api(`/api/videos/${accion}`, {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
      });
      trabajo = datos.job_id;
      $("videosLog").textContent = "Iniciando...";
      bloquear(true);
      seguir();
    } catch (err) {
      $("videosLog").textContent = err.message;
    }
  }

  function bloquear(si) {
    ["videosDescargarBtn", "videosProcesarBtn", "videosYtdlpBtn"].forEach((id) => { $(id).disabled = si; });
  }

  async function seguir() {
    clearTimeout(temporizador);
    if (!trabajo) return;
    try {
      const job = await api(`/api/job?id=${encodeURIComponent(trabajo)}`);
      const lineas = job.logs || [];
      // El progreso de FFmpeg/yt-dlp llega línea a línea: se muestra solo el último.
      const visibles = lineas.filter((l, i) => !(/^ {2}(time=|\d{1,3}(\.\d)?% of)/.test(l) && i < lineas.length - 1));
      $("videosLog").textContent = visibles.slice(-40).join("\n");
      $("videosLog").scrollTop = $("videosLog").scrollHeight;
      const textos = {queued: "En cola", running: "Trabajando…", done: "Terminado", error: "Con error"};
      $("videosEstado").textContent = textos[job.status] || job.status;
      if (job.status === "done" || job.status === "error") {
        bloquear(false);
        trabajo = null;
        cargar();
        return;
      }
    } catch (err) {
      $("videosLog").textContent = err.message;
    }
    temporizador = setTimeout(seguir, 1500);
  }

  $("videosDescargarBtn").addEventListener("click", () => {
    const url = $("videosUrl").value.trim();
    if (!url) { $("videosLog").textContent = "Pega el enlace del video."; return; }
    const [tipo, altura] = $("videosFormato").value.split(":");
    const payload = {url, tipo, altura: Number(altura) || 720};
    if ($("videosDescargarYProcesar").checked) Object.assign(payload, opcionesProceso());
    iniciar("descargar", payload);
  });
  $("videosProcesarBtn").addEventListener("click", () => {
    const ruta = $("videosRuta").value.trim() || $("videosArchivo").value;
    if (!ruta) { $("videosLog").textContent = "Elige un video de la lista o pega su ruta."; return; }
    iniciar("procesar", {ruta, ...opcionesProceso()});
  });
  $("videosYtdlpBtn").addEventListener("click", () => iniciar("instalar", {}));
  $("videosCarpetaBtn").addEventListener("click", () => api("/api/videos/abrir_carpeta", {method: "POST", body: "{}"}).catch(() => {}));
  document.querySelectorAll("[data-jump-panel='videos']").forEach((boton) => boton.addEventListener("click", cargar));
  if (localStorage.getItem("monitoringActivePanel") === "videos") cargar();
})();
