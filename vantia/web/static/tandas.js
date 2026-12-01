// Panel "Tandas" (Vantia 2.0). Usa los helpers globales de app.js ($, api).
// Es independiente de las demás pantallas: su propio estado, su propio sondeo del trabajo.
(function () {
  const ESTADOS = {
    pendiente: ["•", "Pendiente"], en_curso: ["▶", "En curso"], listo: ["✓", "Listo"],
    error: ["✗", "Con error"], omitido: ["—", "Omitido"], detenido: ["■", "Detenido"],
  };
  const ETIQUETA = {instagram: "Instagram", facebook: "Facebook", youtube: "YouTube", tiktok: "TikTok", linkedin: "LinkedIn"};

  let clientes = [];
  let grupoActual = null; // nombre de la tanda elegida; "" = sin tanda; null = todas
  const tandaDe = (c) => String(c.tanda || "").trim();
  const ordenNatural = (a, b) => a.localeCompare(b, "es", {numeric: true});
  let trabajo = null;
  let temporizador = null;

  const esc = escaparHtml;  // definida en app.js (se carga antes)

  // Redes de la tanda automática, en el orden en que corren.
  const REDES_TANDA = [
    ["instagram", "Historias de Instagram", "cuenta"],
    ["facebook", "Historias de Facebook", "cuenta"],
    ["youtube", "YouTube · videos nuevos + comentarios", "canal"],
    ["tiktok", "TikTok · videos nuevos + comentarios", "cuenta"],
    ["linkedin", "LinkedIn · posts + comentarios (pega los enlaces)", "cuenta"],
  ];
  const cuentasDe = (c, red) => ((c.cuentas || {})[red] || []);

  function tarjetaCliente(c) {
    const filas = REDES_TANDA.map(([red, nombre, unidad]) => {
      const n = cuentasDe(c, red).length;
      if (!n) return "";
      const detalle = `${n} ${unidad}${n === 1 ? "" : "s"}`;
      const lista = cuentasDe(c, red).map((u) => esc(u)).join("<br>");
      return `<div class="tanda-red">
        <label class="check"><input type="checkbox" data-red="${red}" /> ${nombre} <span class="hint">(${detalle})</span></label>
        <details class="tanda-cuentas"><summary class="hint">Ver ${unidad}s</summary><div class="hint">${lista}</div></details>
        ${red === "linkedin" ? `<textarea class="tanda-urls hidden" data-urls="linkedin" rows="3" placeholder="Pega los enlaces de los posts de LinkedIn, uno por línea (la búsqueda automática de LinkedIn llega en la próxima versión)"></textarea>` : ""}
      </div>`;
    }).join("");
    return `<div class="tanda-cliente" data-id="${esc(c.id)}">
      <button type="button" class="tanda-cab" aria-expanded="false">
        <span class="tanda-flecha" aria-hidden="true">▸</span>
        <strong>${esc(c.name || c.id)}</strong>
        ${grupoActual === null ? `<span class="tanda-prio">${esc(tandaDe(c) || "Sin tanda")}</span>` : ""}
        <span class="tanda-resumen"></span>
      </button>
      <div class="tanda-detalle hidden">
        ${filas || '<p class="hint">Este cliente no tiene cuentas configuradas (Configuración → Clientes).</p>'}
      </div>
    </div>`;
  }

  function dibujarClientes() {
    const contenedor = $("tandaClientes");
    if (!clientes.length) {
      contenedor.innerHTML = '<p class="hint">Aún no hay clientes configurados. Créalos en Configuración.</p>';
      return;
    }
    dibujarGrupos();
    contenedor.innerHTML = visibles().map(tarjetaCliente).join("");
    visibles().forEach((c) => marcarCliente(c.id, grupoActual !== null));
    actualizarContador();
    document.querySelectorAll(".tanda-cliente").forEach(resumir);
  }

  function visibles() {
    return grupoActual === null ? clientes : clientes.filter((c) => tandaDe(c) === grupoActual);
  }

  // Botones de grupo: una por tanda con su número de clientes, "Sin tanda" y "Todas".
  function dibujarGrupos() {
    const nombres = [...new Set(clientes.map(tandaDe).filter(Boolean))].sort(ordenNatural);
    if (grupoActual !== null && grupoActual !== "" && !nombres.includes(grupoActual)) grupoActual = null;
    const sinTanda = clientes.filter((c) => !tandaDe(c)).length;
    const boton = (valor, texto, n) => {
      const activo = grupoActual === valor;
      return `<button class="${activo ? "primary-btn" : "secondary"} tanda-chip" type="button" data-grupo="${valor === null ? "*" : esc(valor)}">${esc(texto)} · ${n}</button>`;
    };
    $("tandaGrupos").innerHTML = [
      ...nombres.map((t) => boton(t, t, clientes.filter((c) => tandaDe(c) === t).length)),
      sinTanda ? boton("", "Sin tanda", sinTanda) : "",
      boton(null, "Todas", clientes.length),
    ].join(" ") + (nombres.length ? "" : '<p class="hint">Asigna una tanda a cada cliente en Configuración → Clientes → «Tanda del cliente».</p>');
  }

  function elegirGrupo(valor) {
    grupoActual = valor;
    try { localStorage.setItem("tandaGrupo", valor === null ? "*" : valor); } catch (_) {}
    dibujarClientes();
  }

  function tarjeta(id) {
    return document.querySelector(`.tanda-cliente[data-id="${CSS.escape(id)}"]`);
  }

  // Al elegir una tanda, cada cliente entra con todas sus redes (LinkedIn solo si se pegan enlaces).
  function marcarCliente(id, incluido) {
    const el = tarjeta(id);
    if (!el) return;
    el.querySelectorAll("input[data-red]").forEach((caja) => {
      caja.checked = incluido && caja.dataset.red !== "linkedin";
    });
    el.querySelectorAll("textarea[data-urls]").forEach((area) => area.classList.add("hidden"));
    resumir(el);
  }

  function redesMarcadas(el) {
    return [...el.querySelectorAll("input[data-red]:checked")].map((caja) => caja.dataset.red);
  }

  // Cabecera del acordeón: qué se capturará de este cliente.
  function resumir(el) {
    const corto = {instagram: "IG", facebook: "FB", youtube: "YouTube", tiktok: "TikTok", linkedin: "LinkedIn"};
    const partes = redesMarcadas(el).map((red) => {
      const area = el.querySelector(`textarea[data-urls="${red}"]`);
      if (!area) return corto[red];
      const n = area.value.split(String.fromCharCode(10)).filter((l) => l.trim()).length;
      return `${corto[red]} (${n} enlace${n === 1 ? "" : "s"})`;
    });
    el.classList.toggle("incluido", partes.length > 0);
    el.querySelector(".tanda-resumen").textContent = partes.length ? partes.join(" · ") : "No se captura";
  }

  function abrirCliente(el, abrir) {
    el.querySelector(".tanda-detalle").classList.toggle("hidden", !abrir);
    el.querySelector(".tanda-cab").setAttribute("aria-expanded", String(abrir));
    el.querySelector(".tanda-flecha").textContent = abrir ? "▾" : "▸";
  }

  function actualizarContador() {
    const n = document.querySelectorAll(".tanda-cliente.incluido").length;
    $("tandaContador").textContent = n === 1 ? "1 seleccionado" : `${n} seleccionados`;
  }

  // Modo automático: por cliente, la lista de redes; el servidor arma un paso por cuenta.
  function armarPayload() {
    const seleccion = [];
    document.querySelectorAll(".tanda-cliente").forEach((el) => {
      const redes = redesMarcadas(el);
      if (!redes.length) return;
      const linkedin = el.querySelector('textarea[data-urls="linkedin"]');
      seleccion.push({
        profile_id: el.dataset.id, redes,
        enlaces: {linkedin: redes.includes("linkedin") && linkedin ? linkedin.value.trim() : ""},
      });
    });
    const desde = $("tandaHistoriasDesde");
    return {clientes: seleccion, historias_desde: desde ? desde.value : "instagram", ...(grupoActual ? {tanda: grupoActual} : {})};
  }

  function dibujarPasos(pasos, resumen) {
    if (!pasos || !pasos.length) {
      $("tandaPasos").innerHTML = '<p class="hint">No hay pasos: elige al menos un cliente y una red.</p>';
      return;
    }
    const filas = pasos.map((p) => {
      const [icono, texto] = ESTADOS[p.estado] || ["•", p.estado];
      const que = p.tipo === "historias"
        ? (p.duplicar ? `Historias (se copian a ${ETIQUETA[p.duplicar] || p.duplicar}${p.usuario_duplicado ? " @" + esc(p.usuario_duplicado) : ""})` : "Historias")
        : (p.buscar_nuevos && !(p.urls || []).length ? "posts nuevos (se buscan al correr)" : `${(p.urls || []).length} enlace(s)`);
      const cuenta = p.usuario && !/^https?:/.test(p.usuario) ? ` @${esc(p.usuario)}` : (p.cuenta ? ` ${esc(String(p.cuenta).replace(/^https?:\/\/(www\.)?/, ""))}` : "");
      const enlace = p.resultado && /\.xlsx$/i.test(p.resultado)
        ? ` <a href="${urlDescarga(p.resultado)}">descargar</a>` : "";
      return `<div class="tanda-paso ${esc(p.estado)}">
        <span class="tanda-icono">${icono}</span>
        <div><strong>${esc(p.cliente)}</strong> · ${esc(ETIQUETA[p.red] || p.red)}${cuenta} · ${que}
          <div class="hint">${texto}${p.detalle ? " — " + esc(p.detalle) : ""}${enlace}</div></div>
      </div>`;
    }).join("");
    const r = resumen || {};
    const totales = `<p class="hint">${pasos.length} pasos · ${r.listo || 0} listos · ${r.error || 0} con error · ${r.omitido || 0} omitidos${r.detenido ? " · " + r.detenido + " detenidos" : ""}</p>`;
    $("tandaPasos").innerHTML = totales + filas;
  }

  async function verPlan() {
    try {
      const datos = await api("/api/tanda/plan", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(armarPayload()),
      });
      $("tandaEstado").textContent = "Plan";
      dibujarPasos(datos.pasos, datos.resumen);
    } catch (err) {
      $("tandaPasos").innerHTML = `<p class="hint">${esc(err.message)}</p>`;
    }
  }

  function enEjecucion(activa) {
    $("tandaIniciarBtn").disabled = activa;
    $("tandaPlanBtn").disabled = activa;
    $("tandaDetenerBtn").classList.toggle("hidden", !activa);
  }

  async function iniciar() {
    const payload = armarPayload();
    if (!payload.clientes.length) {
      $("tandaAviso").textContent = "Elige al menos un cliente.";
      return;
    }
    try {
      const datos = await api("/api/run", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({mode: "tanda", max_comments: Number($("tandaMaxComentarios").value) || null, omitir_repetidos: $("tandaOmitirRepetidos").checked, ...payload}),
      });
      trabajo = datos.job_id;
      $("tandaCarpetaBtn").classList.add("hidden");
      $("tandaResultado").textContent = "";
      $("tandaAlertas").innerHTML = "";
      $("tandaLog").classList.remove("hidden");
      $("tandaLog").textContent = "Arrancando tanda...";
      $("tandaResultado").textContent = "";
      enEjecucion(true);
      clearInterval(temporizador);
      temporizador = setInterval(sondear, 1500);
      sondear();
    } catch (err) {
      $("tandaAviso").textContent = err.message;
    }
  }

  function resumenFinal(t) {
    const pasos = t.pasos || [];
    const filas = pasos.reduce((suma, p) => suma + (Number(p.filas) || 0), 0);
    const excels = new Set(pasos.filter((p) => p.resultado).map((p) => p.resultado)).size;
    const fallos = pasos.filter((p) => p.estado === "error").length;
    const conFallos = fallos ? ` ${fallos} paso(s) con error: revisa su detalle arriba.` : "";
    if (!filas) {
      return `No había nada nuevo para capturar en esta tanda.${conFallos}`;
    }
    return `Listo: ${filas} fila(s) nuevas en ${excels} Excel.${conFallos}`;
  }

  async function sondear() {
    if (!trabajo) return;
    try {
      const job = await api(`/api/job?id=${encodeURIComponent(trabajo)}`);
      const t = job.tanda || {};
      $("tandaEstado").textContent = job.status === "running" ? `En curso · ${job.elapsed_display || ""}` :
        (job.status === "done" ? `Terminada · ${job.elapsed_display || ""}` : job.status);
      dibujarPasos(t.pasos, t.resumen);
      const log = (job.logs || []).slice(-40).join("\n");
      $("tandaLog").textContent = log || "Sin mensajes todavía...";
      $("tandaLog").scrollTop = $("tandaLog").scrollHeight;
      if (job.status === "done" || job.status === "error") {
        clearInterval(temporizador);
        enEjecucion(false);
        $("tandaResultado").textContent = job.status === "error"
          ? `La tanda no pudo iniciar: ${job.error || ""}`
          : resumenFinal(t);
        $("tandaAlertas").innerHTML = (t.alertas || []).map((a) => `<p class="tanda-alerta">💡 ${esc(a.mensaje)}</p>`).join("");
        $("tandaCarpetaBtn").classList.toggle("hidden", job.status === "error");
        if (typeof loadFiles === "function") loadFiles();
      }
    } catch (err) {
      $("tandaAviso").textContent = err.message;
    }
  }

  async function detener() {
    if (!trabajo) return;
    try {
      await api("/api/tanda/stop", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({job_id: trabajo}),
      });
      $("tandaAviso").textContent = "Deteniendo: terminará el paso en curso y no iniciará los siguientes.";
    } catch (err) {
      $("tandaAviso").textContent = err.message;
    }
  }

  async function cargarClientes() {
    try {
      const datos = await api("/api/profiles");
      clientes = (datos.profiles || []).slice().sort((a, b) =>
        String(a.name || a.id).localeCompare(String(b.name || b.id), "es"));
      if (grupoActual === null) {
        try {
          const guardado = localStorage.getItem("tandaGrupo");
          if (guardado !== null && guardado !== "*") grupoActual = guardado;
        } catch (_) {}
      }
      dibujarClientes();
    } catch (err) {
      $("tandaClientes").innerHTML = `<p class="hint">${esc(err.message)}</p>`;
    }
  }

  document.addEventListener("change", (ev) => {
    const caja = ev.target;
    if (!caja.closest || !caja.closest("#tandaClientes")) return;
    const el = caja.closest(".tanda-cliente");
    const area = caja.dataset && caja.dataset.red ? el.querySelector(`textarea[data-urls="${caja.dataset.red}"]`) : null;
    if (area) area.classList.toggle("hidden", !caja.checked);
    resumir(el);
    actualizarContador();
  });
  document.addEventListener("input", (ev) => {
    if (ev.target.matches && ev.target.matches("#tandaClientes textarea[data-urls]")) resumir(ev.target.closest(".tanda-cliente"));
  });
  document.addEventListener("click", (ev) => {
    const cab = ev.target.closest && ev.target.closest("#tandaClientes .tanda-cab");
    if (!cab) return;
    const el = cab.closest(".tanda-cliente");
    abrirCliente(el, cab.getAttribute("aria-expanded") !== "true");
  });

  $("tandaTodosBtn").addEventListener("click", () => {
    visibles().forEach((c) => marcarCliente(c.id, true));
    actualizarContador();
  });
  $("tandaNingunoBtn").addEventListener("click", () => {
    visibles().forEach((c) => marcarCliente(c.id, false));
    actualizarContador();
  });
  $("tandaGrupos").addEventListener("click", (ev) => {
    const chip = ev.target.closest("[data-grupo]");
    if (!chip) return;
    elegirGrupo(chip.dataset.grupo === "*" ? null : chip.dataset.grupo);
  });
  $("tandaPlanBtn").addEventListener("click", verPlan);
  $("tandaIniciarBtn").addEventListener("click", iniciar);
  $("tandaDetenerBtn").addEventListener("click", detener);
  $("tandaCarpetaBtn").addEventListener("click", () => api("/api/tanda/abrir_carpeta", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({job_id: trabajo || ""}),
  }).catch((err) => { $("tandaAviso").textContent = err.message; }));
  document.querySelector("[data-nav-panel='tandas']").addEventListener("click", cargarClientes);
  if (localStorage.getItem("monitoringActivePanel") === "tandas") cargarClientes();
})();
