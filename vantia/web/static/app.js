
    const $ = (id) => document.getElementById(id);
    let activeJob = null;
    let pollTimer = null;
    let allFiles = [];
    let visibleFiles = 7;
    let configuredProfiles = [];

    const guidedFlows = {
      tandas: [
        { panel: "tandas", selector: "[data-nav-panel='tandas']", title: "Paso 1 · Tandas", text: "Entra a Tandas: aquí capturas varios clientes seguidos." },
        { panel: "tandas", selector: "#tandaClientes", title: "Paso 2 · Clientes y redes", text: "Marca los clientes. Por cada uno elige las historias y, en YouTube, TikTok o LinkedIn, pega los enlaces de los posts." },
        { panel: "tandas", selector: "#tandaPlanBtn", title: "Paso 3 · Ver plan", text: "Revisa los pasos y los avisos (por ejemplo, si falta una sesión) antes de empezar." },
        { panel: "tandas", selector: "#tandaIniciarBtn", title: "Paso 4 · Iniciar tanda", text: "Inicia. Al final tendrás un Excel por cliente y una carpeta con los adjuntos de sus historias." }
      ],
      comentarios_fb: [
        { panel: "comments", selector: "[data-nav-panel='comments']", title: "Paso 1 · Comentarios", text: "Entra a la sección Comentarios. Aquí se capturan comentarios de URLs individuales." },
        { panel: "comments", selector: "#commentsPlatform", title: "Paso 2 · Plataforma", text: "Selecciona Facebook comentarios en este menú." },
        { panel: "comments", selector: "#urls", title: "Paso 3 · URL", text: "Pega aquí el enlace directo del post, foto, video o reel. Usa una URL por línea." },
        { panel: "comments", selector: "#scrollAttempts", title: "Paso 4 · Profundidad", text: "Si el post tiene muchos comentarios, aumenta los intentos de scroll." },
        { panel: "comments", selector: "#runBtn", title: "Paso 5 · Ejecutar", text: "Haz clic en Ejecutar extracción y no cierres la ventana de Chrome mientras trabaja." }
      ],
      config_fb: [
        { panel: "config", selector: "[data-nav-panel='config']", title: "Paso 1 · Configuración", text: "Abre Configuración para revisar sesiones y acceso de Facebook." },
        { panel: "config", selector: "#cuentasCard", title: "Paso 2 · Cuentas", text: "En Cuentas conectadas, pulsa Conectar (o Reconectar) en Facebook." },
        { panel: "config", selector: "#cuentasCard", title: "Paso 3 · Iniciar sesión", text: "Se abre Facebook: inicia sesión como siempre. La app lo detecta, guarda la sesión y cierra la ventana sola." }
      ],
      clientes: [
        { panel: "config", selector: "[data-nav-panel='config']", title: "Paso 1 · Configuración", text: "Entra a Configuración. Aquí se guardan accesos y clientes." },
        { panel: "config", selector: "#profileSelector", title: "Paso 2 · Cliente", text: "Si vas a editar uno existente, selecciónalo aquí. Para crear uno nuevo, deja Nuevo cliente." },
        { panel: "config", selector: "#profileId", title: "Paso 3 · ID interno", text: "Escribe un ID corto y estable, por ejemplo banco_ejemplo. Este ID sirve para reconocer la cuenta en la app." },
        { panel: "config", selector: "#profileName", title: "Paso 4 · Nombre", text: "Escribe el nombre visible del cliente o marca. Esto solo ayuda a identificarlo en los menús." },
        { panel: "config", selector: "#profileProjectId", title: "Paso 5 · Project Id", text: "Escribe el Project Id del cliente. Es único y se usa igual para Instagram, Facebook u otra red." },
        { panel: "config", selector: "#profileIgUsername", title: "Paso 6 · Instagram", text: "Completa usuario, Query Id, Query Name, idioma, país y seguidores de respaldo para Instagram." },
        { panel: "config", selector: "#profileFbUsername", title: "Paso 7 · Facebook", text: "Completa usuario/página, Query Id, Query Name, idioma, país y seguidores de respaldo para Facebook." },
        { panel: "config", selector: "#saveProfileBtn", title: "Paso 8 · Guardar cliente", text: "Guarda el cliente. Luego podrás seleccionarlo en Historias, Posts o Comentarios para autocompletar sus datos." }
      ],
      historias: [
        { panel: "stories", selector: "[data-nav-panel='stories']", title: "Paso 1 · Historias", text: "Entra a la sección Historias." },
        { panel: "stories", selector: "#storiesPlatform", title: "Paso 2 · Red social", text: "Selecciona Instagram o Facebook historias." },
        { panel: "stories", selector: "#storyUsername", title: "Paso 3 · Usuario", text: "Escribe el usuario o página sin @ y sin URL." },
        { panel: "stories", selector: "#storyQueryId", title: "Paso 4 · Datos del proyecto", text: "Completa estos campos solo cuando el flujo de tu proyecto los requiera." },
        { panel: "stories", selector: "#runStoriesBtn", title: "Paso 5 · Capturar", text: "Ejecuta la captura. El resultado queda en Extracciones/Historias." }
      ],
      posts: [
        { panel: "posts", selector: "[data-nav-panel='posts']", title: "Paso 1 · Posts", text: "Entra a la sección Posts para capturar publicaciones por perfil." },
        { panel: "posts", selector: "#postsPlatform", title: "Paso 2 · Plataforma", text: "Selecciona Instagram, Facebook o detección automática." },
        { panel: "posts", selector: "#postsUsername", title: "Paso 3 · Perfil", text: "Escribe el usuario/página o pega la URL del perfil." },
        { panel: "posts", selector: "#postsContentType", title: "Paso 4 · Tipo", text: "Elige posts, reels o ambos según lo que necesites exportar." },
        { panel: "posts", selector: "#runPostsBtn", title: "Paso 5 · Capturar", text: "Ejecuta la captura y revisa los archivos generados al finalizar." }
      ],
      excel: [
        { panel: "stories", selector: "#storiesProfile", title: "Paso 1 · Cliente", text: "Selecciona un cliente configurado para cargar automáticamente sus datos según la red." },
        { panel: "stories", selector: "#storyQueryId", title: "Paso 2 · Query Id", text: "Confirma Query Id y Query Name. Si el cliente está configurado, estos campos se autocompletan." },
        { panel: "stories", selector: "#duplicateStoriesMirror", title: "Paso 3 · Duplicación", text: "Si la historia también existe en la otra red, marca duplicar. La app cambia red, URL y query de destino." },
        { panel: "stories", selector: "#refreshBtnStories", title: "Paso 4 · Archivo final", text: "Después de capturar, actualiza archivos y revisa el resultado generado." }
      ]
    };

    let activeGuide = null;
    let activeGuideIndex = 0;

    function removeGuide() {
      document.querySelectorAll(".guide-highlight").forEach((el) => el.classList.remove("guide-highlight"));
      const callout = $("guideCallout");
      if (callout) callout.remove();
      activeGuide = null;
      activeGuideIndex = 0;
    }

    function openConfigAccordion(card) {
      if (!card || !card.classList.contains("accordion-card")) return;
      document.querySelectorAll("[data-panel='config'] .accordion-card").forEach((item) => {
        item.classList.toggle("open", item === card);
      });
    }

    function setupConfigAccordions() {
      const configGrid = document.querySelector("[data-panel='config'] .config-grid");
      if (!configGrid) return;
      configGrid.classList.add("accordion-list");
      const cards = Array.from(configGrid.children).filter((el) => el.classList && el.classList.contains("card"));
      cards.forEach((card, index) => {
        const heading = card.querySelector(":scope > .card-heading");
        if (!heading) return;
        card.classList.add("accordion-card");
        card.classList.toggle("open", index === 0);
        heading.setAttribute("role", "button");
        heading.setAttribute("tabindex", "0");
        heading.addEventListener("click", () => openConfigAccordion(card));
        heading.addEventListener("keydown", (ev) => {
          if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            openConfigAccordion(card);
          }
        });
      });
    }

    function placeGuideCallout(target, step, index, total) {
      const previous = $("guideCallout");
      if (previous) previous.remove();
      const rect = target.getBoundingClientRect();
      const callout = document.createElement("div");
      callout.id = "guideCallout";
      callout.className = "guide-callout";
      callout.innerHTML = `
        <strong>${step.title}</strong>
        <p>${step.text}</p>
        <div class="guide-actions">
          <span>${index + 1}/${total}</span>
          <button type="button" id="guidePrevBtn">Atrás</button>
          <button type="button" id="guideCloseBtn">Cerrar</button>
          <button type="button" class="primary" id="guideNextBtn">${index + 1 >= total ? "Finalizar" : "Siguiente"}</button>
        </div>
      `;
      document.body.appendChild(callout);

      const calloutWidth = 320;
      let left = rect.right + 34;
      let top = Math.max(18, Math.min(rect.top, window.innerHeight - 190));
      if (left + calloutWidth > window.innerWidth - 12) {
        left = Math.max(12, rect.left - calloutWidth - 34);
        callout.classList.add("left-arrow");
      }
      callout.style.left = `${left}px`;
      callout.style.top = `${top}px`;

      $("guidePrevBtn").disabled = index === 0;
      $("guidePrevBtn").onclick = () => showGuideStep(index - 1);
      $("guideCloseBtn").onclick = removeGuide;
      $("guideNextBtn").onclick = () => {
        if (index + 1 >= total) removeGuide();
        else showGuideStep(index + 1);
      };
    }

    function showGuideStep(index) {
      const steps = guidedFlows[activeGuide] || [];
      if (!steps.length || index < 0 || index >= steps.length) return removeGuide();
      activeGuideIndex = index;
      const step = steps[index];
      activatePanel(step.panel);
      setTimeout(() => {
        document.querySelectorAll(".guide-highlight").forEach((el) => el.classList.remove("guide-highlight"));
        const target = document.querySelector(step.selector);
        if (!target) {
          $("supportAnswer").textContent = "No encontré el control de este paso. Revisa si la página cargó completa.";
          return removeGuide();
        }
        openConfigAccordion(target.closest(".accordion-card"));
        target.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" });
        setTimeout(() => {
          target.classList.add("guide-highlight");
          placeGuideCallout(target, step, index, steps.length);
        }, 260);
      }, 120);
    }

    function startGuide(flowName) {
      if (!guidedFlows[flowName]) return;
      $("supportPanel").classList.add("open");
      $("supportAnswer").textContent = "Activé la guía visual. Sigue la flecha amarilla y usa Siguiente para avanzar.";
      activeGuide = flowName;
      showGuideStep(0);
    }

    const panelMetadata = {
      videos: {
        eyebrow: "Herramientas",
        title: "Videos",
        subtitle: "Descarga, divide y comprime videos."
      },
      config: {
        eyebrow: "Administración",
        title: "Configuración y accesos",
        subtitle: "Gestiona llaves, sesiones de cuenta y modelos locales."
      },
      tandas: {
        eyebrow: "Operación diaria",
        title: "Tandas de captura",
        subtitle: "Captura varios clientes seguidos: historias y posts con comentarios."
      },
      comments: {
        eyebrow: "Extracción",
        title: "Extractor de comentarios",
        subtitle: "Captura conversaciones de YouTube, TikTok, Instagram y Facebook."
      },
      posts: {
        eyebrow: "Perfiles",
        title: "Extractor de posts y reels",
        subtitle: "Captura publicaciones recientes por perfil de Instagram o Facebook."
      },
      stories: {
        eyebrow: "Análisis de contenido",
        title: "Extractor de historias",
        subtitle: "Descarga historias de Instagram y genera resúmenes temáticos."
      },
      urls: {
        eyebrow: "Menciones",
        title: "Menciones desde una lista de URLs",
        subtitle: "Genera el Excel de menciones pegando enlaces sueltos, de cualquier sitio."
      },
      future: {
        eyebrow: "Expansión",
        title: "Próximos módulos",
        subtitle: "Nuevas funciones previstas para ampliar el monitoreo."
      }
    };

    function activatePanel(panelName) {
      const panel = panelMetadata[panelName] ? panelName : "comments";
      // Módulos dentro de "Próximos módulos" marcan esa opción en la barra.
      const navActivo = {videos: "future"}[panel] || panel;
      document.querySelectorAll("[data-nav-panel]").forEach((button) => {
        const isActive = button.dataset.navPanel === navActivo;
        button.classList.toggle("active", isActive);
        button.setAttribute("aria-current", isActive ? "page" : "false");
      });
      document.querySelectorAll("[data-panel]").forEach((section) => {
        section.classList.toggle("active", section.dataset.panel === panel);
      });
      const metadata = panelMetadata[panel];
      $("sectionEyebrow").textContent = metadata.eyebrow;
      $("sectionTitle").textContent = metadata.title;
      $("sectionSubtitle").textContent = metadata.subtitle;
      $("activityArea").classList.toggle("hidden", ["config", "future", "tandas", "videos"].includes(panel));
      localStorage.setItem("monitoringActivePanel", panel);
    }

    document.querySelectorAll("[data-nav-panel]").forEach((button) => {
      button.addEventListener("click", () => activatePanel(button.dataset.navPanel));
    });
    document.querySelectorAll("[data-jump-panel]").forEach((button) => {
      button.addEventListener("click", () => activatePanel(button.dataset.jumpPanel));
    });
    setupConfigAccordions();
    activatePanel("comments");

    $("endDate").valueAsDate = new Date();
    $("postsEndDate").valueAsDate = new Date();

    function platformFamily(platform) {
      if ((platform || "").startsWith("instagram")) return "instagram";
      if ((platform || "").startsWith("facebook")) return "facebook";
      return "";
    }

    function profileById(id) {
      return configuredProfiles.find(p => p.id === id) || null;
    }

    function profileData(profileId, platform) {
      const profile = profileById(profileId);
      return profile ? (profile[platformFamily(platform)] || {}) : {};
    }

    function profileOptionsHtml(includeEmptyLabel) {
      const first = `<option value="">${includeEmptyLabel || "Sin cliente configurado"}</option>`;
      return first + configuredProfiles.map(p => `<option value="${p.id}">${p.name || p.id}</option>`).join("");
    }

    function populateProfileSelects() {
      ["storiesProfile", "postsProfile", "commentsProfile", "urlsProfile"].forEach(id => {
        const current = $(id).value;
        $(id).innerHTML = profileOptionsHtml("Sin cliente configurado");
        if (configuredProfiles.some(p => p.id === current)) $(id).value = current;
      });
      const currentConfig = $("profileSelector").value;
      $("profileSelector").innerHTML = profileOptionsHtml("Nuevo cliente...");
      if (configuredProfiles.some(p => p.id === currentConfig)) $("profileSelector").value = currentConfig;
    }

    function fillTandaFields(profile) {
      const redes = (profile && profile.redes_monitoreadas) || [];
      const tanda = (profile && profile.tanda) || "";
      // Una tanda con otro nombre (guardada antes) se conserva como opción.
      if (tanda && ![...$("profileTanda").options].some(o => o.value === tanda)) {
        $("profileTanda").add(new Option(tanda, tanda));
      }
      $("profileTanda").value = tanda;
      [["Yt", "youtube"], ["Tt", "tiktok"], ["Li", "linkedin"]].forEach(([suffix, red]) => {
        $("profile" + suffix + "Enabled").checked = redes.includes(red);
        $("profile" + suffix + "Username").value = cuentasDeRed(profile, red);
        $("profile" + suffix + "QueryId").value = ((profile && profile[red]) || {}).query_id || "";
        $("profile" + suffix + "QueryName").value = ((profile && profile[red]) || {}).query_name || "";
      });
    }

    // Todas las cuentas de una red en un solo campo, separadas por coma (la primera es la principal).
    const CAMPOS_CUENTAS = {instagram: "profileIgUsername", facebook: "profileFbUsername",
      youtube: "profileYtUsername", tiktok: "profileTtUsername", linkedin: "profileLiUsername"};

    function cuentasDeRed(profile, red) {
      const lista = ((profile && profile.cuentas) || {})[red] || [];
      if (lista.length) return lista.join(", ");
      return ((profile && profile[red]) || {}).username || "";
    }

    function cuentasDelEditor() {
      const texto = {};
      Object.entries(CAMPOS_CUENTAS).forEach(([red, id]) => { texto[red] = $(id).value; });
      return texto;
    }

    function clearProfileEditor() {
      fillTandaFields(null);
      [
        "profileId", "profileName", "profileProjectId", "profileIgUsername", "profileIgQueryId", "profileIgQueryName",
        "profileIgCountry", "profileFbUsername", "profileFbQueryId", "profileFbQueryName", "profileFbCountry"
      ].forEach(id => { $(id).value = ""; });
      $("profileIgLanguage").value = "es";
      $("profileFbLanguage").value = "es";
      $("profileIgFollowers").value = 0;
      $("profileFbFollowers").value = 0;
      $("profileSeguidoresCuentas").value = "";
      $("profileSelector").value = "";
    }

    function fillProfileEditor(profile) {
      if (!profile) return clearProfileEditor();
      const ig = profile.instagram || {};
      const fb = profile.facebook || {};
      $("profileId").value = profile.id || "";
      $("profileName").value = profile.name || "";
      $("profileProjectId").value = profile.project_id || ig.project_id || fb.project_id || "";
      $("profileIgUsername").value = cuentasDeRed(profile, "instagram");
      $("profileIgQueryId").value = ig.query_id || "";
      $("profileIgQueryName").value = ig.query_name || "";
      $("profileIgLanguage").value = ig.language || "es";
      $("profileIgCountry").value = ig.country_code || "";
      $("profileIgFollowers").value = ig.followers || 0;
      fillTandaFields(profile);
      $("profileFbUsername").value = cuentasDeRed(profile, "facebook");
      $("profileFbQueryId").value = fb.query_id || "";
      $("profileFbQueryName").value = fb.query_name || "";
      $("profileFbLanguage").value = fb.language || "es";
      $("profileFbCountry").value = fb.country_code || "";
      $("profileFbFollowers").value = fb.followers || 0;
      const seguidoresCuentas = profile.seguidores_cuentas || {};
      $("profileSeguidoresCuentas").value = Object.entries(seguidoresCuentas)
        .flatMap(([red, cuentas]) => Object.entries(cuentas).map(([cuenta, n]) => `${red} ${cuenta} = ${n}`)).join("\n");
    }

    async function loadProfiles() {
      try {
        const data = await api("/api/profiles");
        configuredProfiles = data.profiles || [];
        populateProfileSelects();
      } catch (err) {
        $("profileStatus").textContent = `No pude cargar clientes configurados: ${err.message}`;
      }
    }

    function applyProfileToStories() {
      const meta = profileData($("storiesProfile").value, $("storiesPlatform").value);
      if (!meta) return;
      $("storyUsername").value = meta.username || $("storyUsername").value;
      $("storyQueryId").value = meta.query_id || "";
      $("storyQueryName").value = meta.query_name || "";
    }

    function applyProfileToPosts() {
      let platform = $("postsPlatform").value;
      if (platform === "auto_posts") platform = "instagram_posts";
      const meta = profileData($("postsProfile").value, platform);
      if (!meta) return;
      $("postsUsername").value = meta.username || $("postsUsername").value;
      $("postsQueryId").value = meta.query_id || "";
      $("postsQueryName").value = meta.query_name || "";
    }

    function applyProfileToComments() {
      const meta = profileData($("commentsProfile").value, $("commentsPlatform").value);
      if (!meta) return;
      $("commentsQueryId").value = meta.query_id || "";
      $("commentsQueryName").value = meta.query_name || "";
    }

    function refreshForm() {
      const platform = $("commentsPlatform").value;
      $("platform").value = platform;
      const profileMode = false;
      $("urlBlock").classList.toggle("hidden", profileMode);
      $("profileBlock").classList.toggle("hidden", !profileMode);
      $("orderBlock").classList.toggle("hidden", platform !== "youtube");
      $("scrollAttempts").disabled = !["tiktok", "instagram_comments", "facebook", "linkedin"].includes(platform);
      $("maxComments").disabled = !["youtube", "instagram_comments"].includes(platform);
      const help = {
        youtube: "YouTube usa API Key oficial. Pega una o varias URLs de videos, una por línea.",
        tiktok: "TikTok abre el navegador automático, activa el panel de comentarios, baja la lista e intenta capturar respuestas. No requiere cookies.",
        instagram_comments: "Instagram comentarios usa la sesión guardada en Configuracion/Sesiones/Instagram. Pega URLs de posts o reels.",
        facebook: "Facebook comentarios usa sesión guardada en Configuración. Pega URLs de posts, videos o reels, una por línea. Chrome queda como navegador principal.",
        linkedin: "LinkedIn comentarios usa la sesión guardada en Configuración (recomendado: cuenta secundaria). Pega URLs de publicaciones. Por cada comentarista visita su perfil para leer sus seguidores, así que tarda más que las demás redes."
      };
      $("platformHelp").textContent = help[platform] || "";
    }

    $("commentsPlatform").addEventListener("change", refreshForm);
    $("commentsPlatform").addEventListener("change", applyProfileToComments);
    $("commentsProfile").addEventListener("change", applyProfileToComments);
    refreshForm();

    function refreshPostsForm() {
      const platform = $("postsPlatform").value;
      const help = {
        auto_posts: "Pega una URL de Facebook o Instagram. Si escribes solo usuario, se asumirá Instagram.",
        instagram_posts: "Instagram posts por perfil usa cookies y tokens de Configuración. Escribe el usuario sin @ o pega URL.",
        facebook_posts: "Facebook posts por perfil usa la sesión guardada y Chrome por defecto. Puedes escribir usuario/página o pegar URL."
      };
      $("postsHelp").textContent = help[platform] || "";
    }
    $("postsPlatform").addEventListener("change", refreshPostsForm);
    $("postsPlatform").addEventListener("change", applyProfileToPosts);
    $("postsProfile").addEventListener("change", applyProfileToPosts);
    refreshPostsForm();

    function refreshPostsMode() {
      const combined = $("postsMode").value === "posts_comments";
      $("runPostsBtn").textContent = combined ? "Capturar posts + comentarios" : "Capturar posts/reels";
      $("postsModeHelp").textContent = combined
        ? "Captura los posts del rango de fechas y, automáticamente, los comentarios de esos mismos posts. No hace falta descargar ni pegar URLs a mano."
        : "Captura solo publicaciones y reels, sin comentarios.";
    }
    $("postsMode").addEventListener("change", refreshPostsMode);
    refreshPostsMode();

    function refreshStoriesForm() {
      const platform = $("storiesPlatform").value;
      const help = {
        instagram_stories: "Instagram usa Configuracion/Sesiones/Instagram. Si marcas Duplicar, también crea las filas equivalentes para Facebook sin repetir scraping.",
        facebook_stories: "Facebook usa Configuracion/Sesiones/Facebook. Si marcas Duplicar, también crea las filas equivalentes para Instagram sin repetir scraping."
      };
      $("storiesHelp").textContent = help[platform] || "";
    }
    $("storiesPlatform").addEventListener("change", refreshStoriesForm);
    $("storiesPlatform").addEventListener("change", applyProfileToStories);
    $("storiesProfile").addEventListener("change", applyProfileToStories);
    refreshStoriesForm();

    // Token de esta sesión de Vantia: el servidor local lo exige en cada llamada para que otras páginas
    // abiertas en el navegador no puedan darle órdenes (ver vantia/seguridad_local.py).
    function tokenVantia() {
      const meta = document.querySelector('meta[name="vantia-token"]');
      return meta ? meta.content : "";
    }

    function urlDescarga(ruta) {
      return `/download?path=${encodeURIComponent(ruta)}&t=${encodeURIComponent(tokenVantia())}`;
    }

    async function api(path, options) {
      const opciones = {...(options || {})};
      opciones.headers = {...(opciones.headers || {}), "X-Vantia-Token": tokenVantia()};
      if (opciones.body !== undefined && !opciones.headers["Content-Type"]) opciones.headers["Content-Type"] = "application/json";
      const res = await fetch(path, opciones);
      let data = {};
      try { data = await res.json(); } catch (e) { /* respuesta sin JSON */ }
      if (res.status === 403 && data.codigo === "acceso_denegado") {
        throw new Error("Vantia se reinició o esta página quedó desactualizada: recárgala (F5).");
      }
      if (!res.ok) throw new Error(data.error || "Error inesperado");
      return data;
    }

    function setRunningState(isRunning) {
      $("runBtn").disabled = isRunning;
      $("runStoriesBtn").disabled = isRunning;
      $("runPostsBtn").disabled = isRunning;
      $("runUrlsBtn").disabled = isRunning;
    }

    // Excel de comentarios de Instagram/Facebook (solos o con posts): se pueden completar los seguidores que faltaron.
    function puedeCompletarSeguidores(ruta) {
      return /\.xlsx$/i.test(ruta) && /Comentarios/.test(ruta) && /(Instagram|Facebook|TikTok)/i.test(ruta);
    }

    async function completarSeguidores(ruta) {
      const nombre = ruta.split(/[\\/]/).pop();
      if (!confirm(`Completar los seguidores de quienes comentaron en:\n${nombre}\n\nSe leen en un navegador aparte y sin sesión (tu cuenta no se usa). Con muchos comentaristas puede tardar más de una hora; si hay una captura en curso, espera su turno. El original no se toca: queda una copia «… - seguidores completos.xlsx».`)) return;
      await startExtraction({ruta}, "/api/completar_seguidores");
      $("logs").scrollIntoView({behavior: "smooth", block: "center"});
    }

    async function startExtraction(payload, endpoint = "/api/run") {
      setRunningState(true);
      $("logs").textContent = "Arrancando extracción...";
      $("resultLink").innerHTML = "";
      $("jobTimer").hidden = true;
      $("jobProgress").hidden = true;
      $("jobProgress").textContent = "";
      try {
        const data = await api(endpoint, {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify(endpoint === "/api/run" ? payload : {path: payload.ruta})
        });
        activeJob = data.job_id;
        pollJob();
        clearInterval(pollTimer);
        pollTimer = setInterval(pollJob, 1200);
      } catch (err) {
        $("logs").textContent = err.message;
        setRunningState(false);
      }
    }

    $("runStoriesBtn").addEventListener("click", async () => {
      await startExtraction({
        platform: $("storiesPlatform").value,
        profile_id: $("storiesProfile").value,
        username: $("storyUsername").value,
        query_id: $("storyQueryId").value,
        query_name: $("storyQueryName").value,
        content_type: "stories",
        duplicate_stories: $("duplicateStoriesMirror").checked,
        include_replies: false
      });
    });

    $("runBtn").addEventListener("click", async () => {
      const platform = $("commentsPlatform").value;
      await startExtraction({
        platform,
        profile_id: $("commentsProfile").value,
        urls: $("urls").value,
        username: $("username").value,
        query_id: $("commentsQueryId").value,
        query_name: $("commentsQueryName").value,
        start_date: $("startDate").value,
        end_date: $("endDate").value,
        content_type: $("contentType").value,
        order: $("order").value,
        max_comments: $("maxComments").value,
        timeout_seconds: $("timeoutSeconds").value,
        scroll_attempts: $("scrollAttempts").value,
        include_replies: $("includeReplies").checked
      });
    });

    $("runUrlsBtn").addEventListener("click", async () => {
      await startExtraction({
        platform: "web_mentions",
        profile_id: $("urlsProfile").value,
        urls: $("urlsListInput").value,
        query_id: $("urlsQueryId").value,
        query_name: $("urlsQueryName").value
      });
    });

    $("runPostsBtn").addEventListener("click", async () => {
      const rawProfile = $("postsUsername").value.trim();
      let postsPlatform = $("postsPlatform").value;
      if (postsPlatform === "auto_posts") {
        postsPlatform = /facebook\\.com|fb\\.watch/i.test(rawProfile) ? "facebook_posts" : "instagram_posts";
      }
      await startExtraction({
        platform: postsPlatform,
        mode: $("postsMode").value === "posts_comments" ? "posts_comments" : "posts_only",
        profile_id: $("postsProfile").value,
        username: rawProfile,
        start_date: $("postsStartDate").value,
        end_date: $("postsEndDate").value,
        content_type: $("postsContentType").value,
        query_id: $("postsQueryId").value,
        query_name: $("postsQueryName").value,
        scroll_attempts: $("scrollAttempts").value,
        include_replies: false
      });
    });

    function renderJobProgress(job) {
      const progressEl = $("jobProgress");
      if (job.mode !== "posts_comments") {
        progressEl.hidden = true;
        progressEl.textContent = "";
        return;
      }
      const phaseLabels = {
        posts: "Capturando posts",
        comments: "Capturando comentarios",
        done: "Finalizado"
      };
      const phase = phaseLabels[job.phase] || job.phase || "";
      const postsFound = job.posts_found || 0;
      const postsProcessed = job.posts_processed || 0;
      const commentsFound = job.comments_found || 0;
      progressEl.hidden = false;
      progressEl.textContent =
        `Posts + Comentarios · Estado: ${phase} · ` +
        `Posts encontrados: ${postsFound} · ` +
        `Posts procesados: ${postsProcessed} / ${postsFound} · ` +
        `Comentarios encontrados: ${commentsFound}`;
    }

    async function pollJob() {
      if (!activeJob) return;
      const job = await api(`/api/job?id=${encodeURIComponent(activeJob)}`);
      $("dot").className = `dot ${job.status}`;
      $("statusText").textContent = job.status;
      const timerEl = $("jobTimer");
      if (job.elapsed_display) {
        const label = job.status === "running" || job.status === "queued" ? "Tiempo" : "Duración";
        timerEl.textContent = `${label}: ${job.elapsed_display}`;
        timerEl.hidden = false;
      } else {
        timerEl.hidden = true;
      }
      renderJobProgress(job);
      $("logs").textContent = (job.logs || []).join("\n") || "Sin logs todavía...";
      $("logs").scrollTop = $("logs").scrollHeight;
      if (job.result) {
        $("resultLink").innerHTML = `<p class="hint">Resultado: <a href="${urlDescarga(job.result)}">descargar resultado</a></p>`;
      }
      if (job.status === "done" || job.status === "error") {
        clearInterval(pollTimer);
        setRunningState(false);
        loadFiles();
      }
    }

    $("refreshBtn").addEventListener("click", loadFiles);
    $("refreshBtnStories").addEventListener("click", loadFiles);
    $("refreshBtnPosts").addEventListener("click", loadFiles);
    $("refreshBtnUrls").addEventListener("click", loadFiles);

    $("supportBotBtn").addEventListener("click", () => {
      $("supportPanel").classList.toggle("open");
    });
    $("supportCloseBtn").addEventListener("click", () => {
      $("supportPanel").classList.remove("open");
    });
    $("supportAskBtn").addEventListener("click", () => window.soporteEnviar());
    document.querySelectorAll("[data-guide]").forEach((button) => {
      button.addEventListener("click", () => startGuide(button.dataset.guide));
    });
    window.addEventListener("resize", () => {
      if (activeGuide) showGuideStep(activeGuideIndex);
    });

    // --- Cuentas conectadas: Conectar abre la red, la app detecta el login y guarda sola ---
    const cuentasSociales = [
      {id: "instagram", icono: "IG", nombre: "Instagram", detalle: "Comentarios, historias y posts por perfil."},
      {id: "facebook", icono: "FB", nombre: "Facebook", detalle: "Comentarios, historias y posts."},
      {id: "linkedin", icono: "IN", nombre: "LinkedIn", detalle: "Usa una cuenta secundaria, no tu cuenta personal."},
      {id: "tiktok", icono: "TT", nombre: "TikTok", detalle: "Opcional: solo si aparecen captchas o bloqueos."}
    ];
    const procesoActivo = new Set(["abriendo", "esperando_login", "guardando"]);
    let cuentasTimer = null;

    function escaparHtml(texto) {
      return String(texto ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
    }

    let firefoxDisponible = false;

    function renderCuentas(cuentas) {
      const grid = $("cuentasGrid");
      cuentasSociales.forEach((c) => {
        let tarjeta = grid.querySelector(`[data-cuenta="${c.id}"]`);
        if (!tarjeta) {
          tarjeta = document.createElement("article");
          tarjeta.className = "cuenta";
          tarjeta.dataset.cuenta = c.id;
          tarjeta.id = `cuenta-${c.id}`;
          grid.insertBefore(tarjeta, grid.querySelector('[data-cuenta="youtube"]'));
        }
        const info = cuentas[c.id] || {};
        const proceso = info.proceso || {};
        const enCurso = procesoActivo.has(proceso.estado);
        let badge = "Sin conectar", clase = "pendiente";
        if (enCurso) { badge = "Conectando..."; clase = "proceso"; }
        else if (info.conectada && info.vencida) { badge = "Vencida"; clase = "vencida"; }
        else if (info.conectada) { badge = "Conectada"; clase = "ok"; }
        const fechas = info.conectada && !enCurso
          ? `Guardada: ${escaparHtml(info.desde)}${info.vence ? ` · vence: ${escaparHtml(info.vence)}` : ""}`
          : "";
        const mensaje = proceso.mensaje && proceso.estado !== "desconectada" ? escaparHtml(proceso.mensaje) : "";
        const botones = enCurso
          ? `<button class="primary-btn" data-listo="${c.id}" type="button">Ya inicié sesión</button>`
          : `<button class="${info.conectada && !info.vencida ? "secondary" : "primary-btn"}" data-conectar="${c.id}" type="button">${info.conectada ? "Reconectar" : "Conectar"}</button>
             ${["instagram", "facebook", "linkedin", "tiktok"].includes(c.id)
               ? `<button class="secondary" data-conectar-firefox="${c.id}" type="button" ${firefoxDisponible ? "" : "disabled title=\"Instala Firefox en este equipo para usar esta opción\""}>Con Firefox</button>`
               : ""}
             ${info.conectada ? `<button class="secondary cuenta-quitar" data-desconectar="${c.id}" type="button">Desconectar</button>` : ""}`;
        tarjeta.innerHTML = `
          <div class="cuenta-head">
            <div class="session-icon">${c.icono}</div>
            <div><strong>${c.nombre}</strong><p class="cuenta-detalle">${c.detalle}</p></div>
            <span class="cuenta-badge ${clase}">${badge}</span>
          </div>
          ${fechas ? `<p class="hint">${fechas}</p>` : ""}
          ${!info.conectada && !enCurso && info.detalle ? `<p class="hint">${escaparHtml(info.detalle)}</p>` : ""}
          ${mensaje ? `<p class="cuenta-mensaje ${proceso.estado === "error" ? "error" : ""}">${mensaje}</p>` : ""}
          <div class="actions compact-actions">${botones}</div>`;
      });
      const yt = cuentas.youtube || {};
      const badgeYt = $("cuentaBadge-youtube");
      badgeYt.textContent = yt.conectada ? "Clave guardada" : "Sin clave";
      badgeYt.className = `cuenta-badge ${yt.conectada ? "ok" : "pendiente"}`;
      grid.querySelector('[data-desconectar="youtube"]').style.display = yt.conectada ? "" : "none";
    }

    async function loadCuentas() {
      try {
        const data = await api("/api/cuentas");
        const cuentas = data.cuentas || {};
        firefoxDisponible = Boolean(data.firefox_disponible);
        renderCuentas(cuentas);
        const hayProceso = cuentasSociales.some((c) => procesoActivo.has(((cuentas[c.id] || {}).proceso || {}).estado));
        clearTimeout(cuentasTimer);
        if (hayProceso) cuentasTimer = setTimeout(loadCuentas, 1500);
        return cuentas;
      } catch (err) {
        $("cuentasStatus").textContent = err.message;
        return {};
      }
    }

    async function accionCuenta(ruta, plataforma, navegador) {
      try {
        await api(ruta, {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({plataforma, navegador})
        });
        $("cuentasStatus").textContent = "";
      } catch (err) {
        $("cuentasStatus").textContent = err.message;
      }
      await loadCuentas();
      await loadConfigStatus();
    }

    $("cuentasCard").addEventListener("click", (event) => {
      const boton = event.target.closest("button");
      if (!boton) return;
      if (boton.dataset.conectar) accionCuenta("/api/cuentas/conectar", boton.dataset.conectar);
      if (boton.dataset.conectarFirefox) accionCuenta("/api/cuentas/conectar", boton.dataset.conectarFirefox, "firefox");
      if (boton.dataset.listo) accionCuenta("/api/cuentas/listo", boton.dataset.listo);
      if (boton.dataset.desconectar) {
        const nombre = boton.dataset.desconectar === "youtube" ? "la clave de YouTube" : `la cuenta de ${boton.dataset.desconectar}`;
        if (confirm(`¿Quitar ${nombre} de este equipo?`)) accionCuenta("/api/cuentas/desconectar", boton.dataset.desconectar);
      }
    });
    $("cuentaYoutubeGuardar").addEventListener("click", async () => {
      if (!$("cfgYoutubeKey").value.trim()) {
        $("cuentasStatus").textContent = "Pega la clave de YouTube antes de guardar.";
        return;
      }
      $("saveConfigBtn").click();
    });
    loadCuentas();

    $("profileSelector").addEventListener("change", () => {
      fillProfileEditor(profileById($("profileSelector").value));
    });
    $("newProfileBtn").addEventListener("click", clearProfileEditor);
    $("saveProfileBtn").addEventListener("click", async () => {
      try {
        const payload = {
          id: $("profileId").value,
          name: $("profileName").value,
          project_id: $("profileProjectId").value,
          instagram: {
            username: $("profileIgUsername").value,
            query_id: $("profileIgQueryId").value,
            query_name: $("profileIgQueryName").value,
            language: $("profileIgLanguage").value,
            country_code: $("profileIgCountry").value,
            followers: $("profileIgFollowers").value
          },
          facebook: {
            username: $("profileFbUsername").value,
            query_id: $("profileFbQueryId").value,
            query_name: $("profileFbQueryName").value,
            language: $("profileFbLanguage").value,
            country_code: $("profileFbCountry").value,
            followers: $("profileFbFollowers").value
          },
          tanda: $("profileTanda").value,
          redes_monitoreadas: [["Yt", "youtube"], ["Tt", "tiktok"], ["Li", "linkedin"]]
            .filter(([suffix]) => $("profile" + suffix + "Enabled").checked).map(([, red]) => red),
          youtube: {username: $("profileYtUsername").value, query_id: $("profileYtQueryId").value, query_name: $("profileYtQueryName").value},
          tiktok: {username: $("profileTtUsername").value, query_id: $("profileTtQueryId").value, query_name: $("profileTtQueryName").value},
          linkedin: {username: $("profileLiUsername").value, query_id: $("profileLiQueryId").value, query_name: $("profileLiQueryName").value},
          cuentas_texto: cuentasDelEditor(),
          seguidores_cuentas_texto: $("profileSeguidoresCuentas").value
        };
        const data = await api("/api/profiles", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify(payload)
        });
        configuredProfiles = data.profiles || [];
        populateProfileSelects();
        $("profileSelector").value = data.profile.id;
        $("storiesProfile").value = data.profile.id;
        $("postsProfile").value = data.profile.id;
        $("commentsProfile").value = data.profile.id;
        fillProfileEditor(data.profile);
        $("profileStatus").textContent = `Cliente guardado: ${data.profile.name || data.profile.id}`;
      } catch (err) {
        $("profileStatus").textContent = err.message;
      }
    });
    $("deleteProfileBtn").addEventListener("click", async () => {
      const id = $("profileId").value || $("profileSelector").value;
      if (!id || !confirm(`¿Eliminar el cliente configurado "${id}"?`)) return;
      try {
        await api("/api/profiles/delete", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({id})
        });
        await loadProfiles();
        clearProfileEditor();
        $("profileStatus").textContent = `Cliente eliminado: ${id}`;
      } catch (err) {
        $("profileStatus").textContent = err.message;
      }
    });

    $("saveConfigBtn").addEventListener("click", async () => {
      try {
        const respuesta = await api("/api/config", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({
            youtube_api_key: $("cfgYoutubeKey").value || $("cfgYoutubeKeyManual").value,
            instagram_posts: {
              cookies_raw: $("cfgIgCookies").value,
              fb_dtsg: $("cfgFbDtsg").value,
              lsd: $("cfgLsd").value,
              csrftoken: $("cfgCsrf").value
            },
            facebook: {
              cookies_raw: $("cfgFbCookies").value,
              fb_dtsg: $("cfgFacebookDtsg").value,
              lsd: $("cfgFacebookLsd").value,
              c_user: $("cfgFacebookUser").value,
              xs: $("cfgFacebookXs").value,
              browser_engine: $("cfgFacebookBrowser").value
            },
            linkedin: {
              li_at: $("cfgLinkedInLiAt").value
            },
            tiktok: {
              cookies_raw: $("cfgTiktokCookies").value
            },
            apify: {
              token: $("cfgApifyToken").value
            },
            instagram_stories: {
              whisper_model: $("cfgStoriesWhisperModel").value
            },
            title_cleaning: {
              enabled: $("cfgTitleCleaningEnabled").checked,
              protected_terms: $("cfgTitleProtectedTerms").value.split(/\r?\n/).map(v => v.trim()).filter(Boolean),
              log_changes: false
            },
            automation: {
              headless: $("cfgHeadless").value === "true",
              extra_scroll_attempts: $("cfgScrolls").value,
              seguidores_comentaristas: $("cfgSeguidoresComentaristas").value === "true",
              tope_perfiles_seguidores: $("cfgTopeSeguidores").value
            },
            tandas: {
              umbral_carga_manual: $("cfgUmbralManual").value
            }
          })
        });
        $("cfgYoutubeKey").value = "";
        $("cfgYoutubeKeyManual").value = "";
        $("cfgIgCookies").value = "";
        $("cfgFbDtsg").value = "";
        $("cfgLsd").value = "";
        $("cfgCsrf").value = "";
        $("cfgFbCookies").value = "";
        $("cfgFacebookDtsg").value = "";
        $("cfgFacebookLsd").value = "";
        $("cfgFacebookUser").value = "";
        $("cfgFacebookXs").value = "";
        $("cfgLinkedInLiAt").value = "";
        $("cfgApifyToken").value = "";
        // La cookie de TikTok se conserva en pantalla si no se pudo guardar, para corregirla sin volver a pegarla.
        if (!respuesta.tiktok_error) $("cfgTiktokCookies").value = "";
        await loadConfigStatus();
        await loadCuentas();
        const avisoTiktok = respuesta.tiktok_error || respuesta.tiktok_mensaje;
        if (avisoTiktok) $("cfgStatus").textContent = avisoTiktok;
      } catch (err) {
        $("cfgStatus").textContent = err.message;
      }
    });

    async function loadConfigStatus() {
      const cfg = await api("/api/config");
      const ig = cfg.instagram_posts || {};
      const fb = cfg.facebook || {};
      const li = cfg.linkedin || {};
      const apify = cfg.apify || {};
      const stories = cfg.instagram_stories || {};
      const titleCleaning = cfg.title_cleaning || {};
      const auto = cfg.automation || {};
      const sessions = cfg.sessions || {};
      const appVersion = cfg.app_version || {};
      if ($("appVersionTag")) {
        $("appVersionTag").textContent = `Versión ${appVersion.version || "desconocida"}`;
        $("appVersionTag").title = appVersion.descripcion || "";
      }
      $("cfgHeadless").value = String(Boolean(auto.headless));
      $("cfgScrolls").value = auto.extra_scroll_attempts || 60;
      $("cfgSeguidoresComentaristas").value = String(auto.seguidores_comentaristas !== false);
      $("cfgTopeSeguidores").value = auto.tope_perfiles_seguidores ?? 150;
      $("cfgUmbralManual").value = ((cfg.tandas || {}).umbral_carga_manual ?? 3);
      $("cfgFacebookBrowser").value = fb.browser_engine || "chrome";
      $("cfgStoriesWhisperModel").value = stories.whisper_model || "medium";
      $("cfgTitleCleaningEnabled").checked = titleCleaning.enabled !== false;
      $("cfgTitleProtectedTerms").value = (titleCleaning.protected_terms || []).join("\n");
      $("cfgStatus").innerHTML = [
        `Navegador: ${auto.headless ? "invisible" : "visible"}`,
        `Seguidores de quien comenta (IG/FB): ${auto.seguidores_comentaristas !== false ? "sí, sin sesión" : "no"}`,
        `Historias Whisper: ${stories.whisper_model || "medium"}`,
        `Contactos de LinkedIn: ${apify.token ? "por Apify (token guardado)" : "visitando perfiles (sin token de Apify)"}`,
        `Limpieza de títulos: ${titleCleaning.enabled !== false ? "activa" : "desactivada"}`
      ].join("<br>");
    }

    async function loadFiles() {
      const data = await api("/api/results");
      allFiles = data.files || [];
      visibleFiles = 7;
      renderFiles();
    }

    function renderFiles() {
      if (!allFiles.length) {
        $("files").innerHTML = `<p class="hint">Aún no hay archivos para mostrar.</p>`;
        return;
      }
      const visible = allFiles.slice(0, visibleFiles);
      const remaining = Math.max(allFiles.length - visible.length, 0);
      $("files").innerHTML = `<table>
        <thead><tr><th>Archivo</th><th>Carpeta</th><th>Filas</th><th>Tamaño</th><th>Fecha</th><th></th></tr></thead>
        <tbody>${visible.map(f => `<tr>
          <td>${f.name}</td><td>${f.platform}</td><td>${f.rows ?? ""}</td><td>${f.size_kb} KB</td><td>${f.modified}</td>
          <td><a href="${urlDescarga(f.path)}">descargar</a> · <a href="#" data-preview="${encodeURIComponent(f.path)}">ver</a>${puedeCompletarSeguidores(f.path) ? ` · <a href="#" data-completar="${encodeURIComponent(f.path)}" title="Lee los seguidores que faltan de quienes comentaron (sin usar tu cuenta) y deja una copia «… - seguidores completos.xlsx»">completar seguidores</a>` : ""}</td>
        </tr>`).join("")}</tbody>
      </table>
      ${remaining > 0 ? `<button class="secondary" id="loadMoreFiles" type="button">Cargar más (${remaining} restantes)</button>` : ""}`;
      document.querySelectorAll("[data-preview]").forEach(a => {
        a.addEventListener("click", (ev) => {
          ev.preventDefault();
          loadPreview(decodeURIComponent(a.dataset.preview));
        });
      });
      document.querySelectorAll("[data-completar]").forEach(a => {
        a.addEventListener("click", (ev) => {
          ev.preventDefault();
          completarSeguidores(decodeURIComponent(a.dataset.completar));
        });
      });
      const btn = $("loadMoreFiles");
      if (btn) {
        btn.addEventListener("click", () => {
          visibleFiles += 10;
          renderFiles();
        });
      }
    }

    async function loadPreview(path) {
      const data = await api(`/api/preview?path=${encodeURIComponent(path)}`);
      if (!data.columns.length) {
        $("preview").innerHTML = `<p class="hint">Vista previa disponible solo para CSV.</p>`;
        return;
      }
      $("preview").innerHTML = `<h2 style="margin-top:18px">Vista previa</h2><table>
        <thead><tr>${data.columns.map(c => `<th>${c}</th>`).join("")}</tr></thead>
        <tbody>${data.rows.map(r => `<tr>${data.columns.map(c => `<td>${String(r[c] ?? "").slice(0, 180)}</td>`).join("")}</tr>`).join("")}</tbody>
      </table>`;
    }

    // --- Duplicar captura de historias (Instagram -> Facebook) ---
    let dupRows = [];

    async function loadDupSources() {
      try {
        const data = await api("/api/story_exports");
        const files = data.files || [];
        const select = $("dupSource");
        if (!files.length) {
          select.innerHTML = `<option value="">No hay extracciones de Instagram todavía</option>`;
          return;
        }
        select.innerHTML = files.map(f =>
          `<option value="${encodeURIComponent(f.path)}">${f.name} (${f.modified})</option>`
        ).join("");
      } catch (err) {
        $("dupStatus").textContent = `No se pudieron listar las extracciones: ${err.message}`;
      }
    }

    function updateDupButtons() {
      const pending = dupRows.filter(r => !r.already_duplicated);
      const anyChecked = pending.some(r => r.checked);
      $("dupSelectedBtn").disabled = !anyChecked;
      $("dupSelectAllBtn").classList.toggle("hidden", !pending.length);
    }

    function renderDupRows(data) {
      dupRows = (data.rows || []).map(r => ({...r, checked: false}));
      const box = $("dupRowsBox");
      if (!dupRows.length) {
        box.innerHTML = `<p class="hint">Ese Excel no tiene filas de historias de Instagram duplicables.</p>`;
        updateDupButtons();
        return;
      }
      box.innerHTML = `<table>
        <thead><tr><th></th><th>#</th><th>Título</th><th>Fecha</th><th>Media</th><th>URL Instagram</th><th>Estado</th></tr></thead>
        <tbody>${dupRows.map((r, i) => `<tr>
          <td><input type="checkbox" data-dup-row="${i}" ${r.already_duplicated ? "disabled" : ""} /></td>
          <td>${r.row}</td>
          <td>${String(r.title || "").slice(0, 60)}</td>
          <td>${r.date || ""}</td>
          <td>${r.media_filter || ""}</td>
          <td style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${r.url}</td>
          <td>${r.already_duplicated ? "ya duplicada" : "disponible"}</td>
        </tr>`).join("")}</tbody>
      </table>`;
      box.querySelectorAll("[data-dup-row]").forEach(input => {
        input.addEventListener("change", () => {
          dupRows[Number(input.dataset.dupRow)].checked = input.checked;
          updateDupButtons();
        });
      });
      updateDupButtons();
    }

    $("loadDupRowsBtn").addEventListener("click", async () => {
      const path = decodeURIComponent($("dupSource").value || "");
      if (!path) {
        $("dupStatus").textContent = "Selecciona primero una extracción de Instagram.";
        return;
      }
      $("dupStatus").textContent = "Cargando filas...";
      try {
        const data = await api(`/api/story_duplicates?path=${encodeURIComponent(path)}`);
        renderDupRows(data);
        $("dupStatus").textContent = `${(data.rows || []).length} filas de Instagram encontradas. Marca las que quieras duplicar a Facebook.`;
      } catch (err) {
        $("dupRowsBox").innerHTML = "";
        $("dupStatus").textContent = `Error cargando filas: ${err.message}`;
      }
    });

    $("dupSelectAllBtn").addEventListener("click", () => {
      const allChecked = dupRows.filter(r => !r.already_duplicated).every(r => r.checked);
      dupRows.forEach(r => { if (!r.already_duplicated) r.checked = !allChecked; });
      document.querySelectorAll("[data-dup-row]").forEach(input => {
        const row = dupRows[Number(input.dataset.dupRow)];
        if (!row.already_duplicated) input.checked = row.checked;
      });
      updateDupButtons();
    });

    $("dupSelectedBtn").addEventListener("click", async () => {
      const path = decodeURIComponent($("dupSource").value || "");
      const selected = dupRows.filter(r => r.checked && !r.already_duplicated).map(r => r.row);
      if (!path || !selected.length) return;
      $("dupSelectedBtn").disabled = true;
      $("dupStatus").textContent = "Duplicando...";
      try {
        const data = await api("/api/duplicate_stories", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({path, rows: selected})
        });
        $("dupStatus").textContent = data.message || "Listo.";
        await loadFiles();
        // Recargar filas para reflejar el nuevo estado "ya duplicada".
        const fresh = await api(`/api/story_duplicates?path=${encodeURIComponent(path)}`);
        renderDupRows(fresh);
      } catch (err) {
        $("dupStatus").textContent = `Error duplicando: ${err.message}`;
        updateDupButtons();
      }
    });

    loadFiles();
    loadConfigStatus();
    loadProfiles();
    loadDupSources();


    // ---------------------------------------------------------------- Plantilla del Excel (formato de otra empresa)
    let plantillaEjemplo = null;

    async function cargarPlantillaExcel() {
      try {
        const datos = await api("/api/plantilla_excel");
        plantillaEjemplo = datos.ejemplo;
        $("plantillaCampos").textContent = (datos.campos || []).join(" · ");
        if (datos.plantilla) {
          $("plantillaJson").value = JSON.stringify(datos.plantilla, null, 2);
          $("plantillaEstado").textContent = `Activa: «${datos.plantilla.nombre}» (${datos.plantilla.columnas.length} columnas). Además del Excel estándar se genera una copia con este formato.`;
        } else {
          $("plantillaJson").value = "";
          $("plantillaEstado").textContent = "Sin plantilla: solo se genera el Excel estándar. Pulsa «Cargar ejemplo» para empezar una.";
        }
      } catch (err) {
        $("plantillaEstado").textContent = err.message;
      }
    }

    $("plantillaEjemploBtn").addEventListener("click", () => {
      if (plantillaEjemplo) $("plantillaJson").value = JSON.stringify(plantillaEjemplo, null, 2);
    });

    $("plantillaGuardarBtn").addEventListener("click", async () => {
      let plantilla;
      try {
        plantilla = JSON.parse($("plantillaJson").value);
      } catch (err) {
        $("plantillaEstado").textContent = "El texto no es un JSON válido: revisa comas, comillas y llaves.";
        return;
      }
      try {
        await api("/api/plantilla_excel", {method: "POST", body: JSON.stringify({accion: "guardar", plantilla})});
        await cargarPlantillaExcel();
      } catch (err) {
        $("plantillaEstado").textContent = err.message;
      }
    });

    $("plantillaQuitarBtn").addEventListener("click", async () => {
      if (!confirm("¿Dejar de generar la copia con plantilla? El Excel estándar se sigue generando igual.")) return;
      await api("/api/plantilla_excel", {method: "POST", body: JSON.stringify({accion: "quitar"})});
      await cargarPlantillaExcel();
    });

    cargarPlantillaExcel();


    // ---------------------------------------------------------------- Programación de todas las tandas
    let progTimer = null;

    function fechaLegible(iso) {
      if (!iso) return "";
      const d = new Date(iso);
      return d.toLocaleString("es-CO", {weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit"});
    }

    async function cargarProgramacion() {
      let d;
      try { d = await api("/api/programacion"); } catch (err) { $("progEstado").textContent = err.message; return; }
      if (document.activeElement !== $("progCarpeta")) $("progCarpeta").value = d.carpeta || "";
      if (d.hora && document.activeElement !== $("progHora")) $("progHora").value = d.hora;
      if (document.activeElement !== $("progIntervalo")) $("progIntervalo").value = d.intervalo_min || 15;
      $("progDiaria").checked = d.diaria !== false;
      $("progTandas").textContent = d.tandas_disponibles.length ? `Tandas que se correrán: ${d.tandas_disponibles.join(", ")}.` : "No hay tandas con clientes (asígnalos en Configuración → Clientes).";
      const corriendo = d.en_curso && ["queued", "running"].includes(d.en_curso.status);
      $("progDetenerBtn").classList.toggle("hidden", !corriendo);
      if (corriendo) {
        const e = d.en_curso;
        $("progEtiqueta").textContent = "En curso";
        $("progEstado").textContent = `Corriendo ${e.actual || "…"} (${e.hechas.length} de ${e.tandas.length} terminadas).`;
      } else if (d.activa && d.proxima) {
        $("progEtiqueta").textContent = d.diaria ? "Todos los días" : "Una vez";
        $("progEstado").textContent = `Próxima ejecución: ${fechaLegible(d.proxima)}. Guarda en: ${d.carpeta}`;
      } else {
        $("progEtiqueta").textContent = "Sin programar";
        const u = d.ultima && d.ultima.fecha ? ` Última: ${fechaLegible(d.ultima.fecha)} (${(d.ultima.tandas || []).length} tandas).` : "";
        $("progEstado").textContent = "No hay ninguna programación activa." + u;
      }
      const lineas = d.en_curso ? d.en_curso.logs || [] : [];
      $("progLog").classList.toggle("hidden", !lineas.length);
      $("progLog").textContent = lineas.join("\n");
      clearTimeout(progTimer);
      progTimer = setTimeout(cargarProgramacion, corriendo ? 4000 : 30000);
    }

    async function enviarProgramacion(accion) {
      try {
        await api("/api/programacion", {method: "POST", body: JSON.stringify({
          accion, hora: $("progHora").value, diaria: $("progDiaria").checked,
          intervalo_min: Number($("progIntervalo").value || 15), carpeta: $("progCarpeta").value.trim(),
        })});
      } catch (err) {
        $("progEstado").textContent = err.message;
        return;
      }
      cargarProgramacion();
    }

    $("progProgramarBtn").addEventListener("click", () => enviarProgramacion("programar"));
    $("progCancelarBtn").addEventListener("click", () => enviarProgramacion("cancelar"));
    $("progDetenerBtn").addEventListener("click", () => enviarProgramacion("detener"));
    $("progAhoraBtn").addEventListener("click", () => {
      if (confirm("¿Iniciar ahora todas las tandas, una tras otra? Puede tardar varias horas.")) enviarProgramacion("ahora");
    });
    cargarProgramacion();
