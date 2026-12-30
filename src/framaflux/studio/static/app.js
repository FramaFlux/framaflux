/* FramaFlux Studio — frontend controller.
   Talks to the same REST API the future cloud build will expose, so the
   interface can move from localhost to framaflux.ro without a rewrite. */

(() => {
  "use strict";

  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => Array.from(document.querySelectorAll(selector));

  const VIDEO_EXT = [".mp4", ".mov", ".mkv", ".webm", ".avi", ".mts", ".m2ts", ".m4v"];
  const AUDIO_EXT = [".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aiff", ".aif", ".wma"];
  const API_KEY = "framaflux.studio.api";
  const TOKEN_KEY = "framaflux.studio.token";
  const FORM_KEY = "framaflux.studio.form.v2";
  const FORM_SCOPES = ["#panelSource", "#panelMontage", "#finalCard1", "#finalCard2", "#finalCard3"];

  const state = {
    api: "",
    token: localStorage.getItem(TOKEN_KEY) || "",
    user: null,
    authMode: "login",
    health: null,
    defaults: null,
    mode: "local",
    workflow: "edit",
    editStep: 1,
    montageStep: 1,
    project: null,
    clips: [],
    music: null,
    uploadId: null,
    pollTimer: null,
    fonts: null,
    fontsPromise: null,
    busy: false,
    /* Montaj (one long recording, no music) */
    montageSource: "local",
    montageFile: null,
    montageUploadId: null,
    montageBusy: false,
    /* Final-video (no timeline) workflow */
    final: null,
    finalStep: 1,
    finalSource: "local",
    finalFile: null,
    finalUploadId: null,
    finalPollTimer: null,
    finalBusy: false,
    finalStyleApplied: false,
    finalPositionYDirty: false,
    clipPick: { available: [], selected: [] },
    finalPrev: { transcript: null, subtitles: null, render: null },
  };

  /* ── Utilities ─────────────────────────────────────────────── */

  const fmtDur = (value) => {
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    if (n >= 60) {
      const m = Math.floor(n / 60);
      const s = n - m * 60;
      return `${m}m ${s.toFixed(1).padStart(4, "0")}s`;
    }
    return `${n.toFixed(2)}s`;
  };

  const fmtBytes = (value) => {
    const n = Number(value);
    if (!Number.isFinite(n) || n <= 0) return "—";
    if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(2)} GB`;
    if (n >= 1024 ** 2) return `${(n / 1024 ** 2).toFixed(1)} MB`;
    return `${(n / 1024).toFixed(0)} KB`;
  };

  const fmtDate = (iso) => {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleString("ro-RO", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  };

  const num = (value, fallback) => {
    const n = Number(value);
    return Number.isFinite(n) ? n : fallback;
  };

  const escapeHtml = (value) =>
    String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");

  const ext = (name) => {
    const dot = String(name).lastIndexOf(".");
    return dot < 0 ? "" : String(name).slice(dot).toLowerCase();
  };

  /* The chosen settings survive a page refresh (and a Studio restart). */
  const formControls = () =>
    FORM_SCOPES.flatMap((scope) =>
      $$(`${scope} input[id], ${scope} select[id], ${scope} textarea[id]`)
    ).filter((el) => el.type !== "file" && el.tagName !== "TEXTAREA");

  const saveFormState = () => {
    const payload = {};
    formControls().forEach((el) => {
      payload[el.id] = el.type === "checkbox" ? el.checked : el.value;
    });
    try {
      localStorage.setItem(FORM_KEY, JSON.stringify(payload));
    } catch {
      /* storage blocked or full: remembering settings is a convenience, not a requirement */
    }
  };

  const restoreFormState = () => {
    let payload = null;
    try {
      payload = JSON.parse(localStorage.getItem(FORM_KEY) || "null");
    } catch {
      payload = null;
    }
    if (!payload || typeof payload !== "object") return;
    formControls().forEach((el) => {
      if (!(el.id in payload)) return;
      if (el.type === "checkbox") el.checked = Boolean(payload[el.id]);
      else el.value = payload[el.id];
    });
    [
      ["#finalColor", "#finalColorHex"],
      ["#finalHighlight", "#finalHighlightHex"],
    ].forEach(([picker, hex]) => {
      const value = payload[hex.slice(1)];
      if (value && normHex(value)) setColorPair(picker, hex, value);
    });
  };

  let toastTimer = null;
  const toast = (message, isError = false) => {
    const el = $("#toast");
    el.textContent = message;
    el.classList.toggle("is-error", isError);
    el.classList.add("is-visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("is-visible"), 4200);
  };

  /* ── API client ────────────────────────────────────────────── */

  const apiUrl = (path) => `${state.api}${path}`;

  // Media/download links open outside fetch(), so they carry the session token
  // as a query parameter (accepted for reads only).
  const authUrl = (url) => {
    const text = String(url || "");
    if (!state.token || !text) return text;
    const sep = text.includes("?") ? "&" : "?";
    return `${text}${sep}token=${encodeURIComponent(state.token)}`;
  };

  class ApiError extends Error {
    constructor(message, status) {
      super(message);
      this.status = status;
    }
  }

  const api = async (path, options = {}) => {
    const headers = { ...(options.headers || {}) };
    if (state.token) headers.Authorization = `Bearer ${state.token}`;
    let response;
    try {
      response = await fetch(apiUrl(path), { ...options, headers });
    } catch {
      throw new ApiError("Motorul local nu răspunde. Pornește `framaflux studio`.", 0);
    }
    let payload = null;
    const type = response.headers.get("content-type") || "";
    if (type.includes("application/json")) {
      payload = await response.json().catch(() => null);
    }
    if (!response.ok) {
      let detail = payload?.detail ?? `Eroare HTTP ${response.status}`;
      if (Array.isArray(detail)) {
        detail = detail.map((item) => item.msg || JSON.stringify(item)).join("; ");
      }
      throw new ApiError(String(detail), response.status);
    }
    return payload;
  };

  const postJson = (path, body) =>
    api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body ?? {}),
    });

  /* ── Engine connection ─────────────────────────────────────── */

  const setEngine = (status, text) => {
    const pill = $("#enginePill");
    pill.classList.remove("is-online", "is-offline", "is-checking");
    pill.classList.add(`is-${status}`);
    $("#engineText").textContent = text;
  };

  const showDisconnected = (show) => {
    $("#disconnectedBanner").classList.toggle("hidden", !show);
    if (show) {
      const input = $("#apiInput");
      if (!input.value) input.value = state.api || "http://127.0.0.1:8765";
    }
  };

  const showAuthGate = (show) => {
    $("#authGate").classList.toggle("hidden", !show);
    $("#appShell").classList.toggle("hidden", show);
  };

  const clearToken = () => {
    state.token = "";
    state.user = null;
    localStorage.removeItem(TOKEN_KEY);
  };

  const updateUserChip = () => {
    const chip = $("#userChip");
    if (!chip) return;
    const user = state.user;
    chip.classList.toggle("hidden", !user);
    if (user) $("#userName").textContent = user.name || user.email;
  };

  const setAuthStatus = (text, kind = "") => {
    const el = $("#authStatus");
    if (!el) return;
    el.textContent = text || "";
    el.classList.toggle("is-error", kind === "error");
    el.classList.toggle("is-busy", kind === "busy");
  };

  const setAuthMode = (mode) => {
    state.authMode = mode === "register" ? "register" : "login";
    const register = state.authMode === "register";
    $("#authTabLogin").classList.toggle("is-active", !register);
    $("#authTabRegister").classList.toggle("is-active", register);
    $("#authTabLogin").setAttribute("aria-selected", String(!register));
    $("#authTabRegister").setAttribute("aria-selected", String(register));
    $("#authNameField").classList.toggle("hidden", !register);
    $("#authSubmit").textContent = register ? "Creează contul" : "Intră în cont";
    $("#authPassword").setAttribute("autocomplete", register ? "new-password" : "current-password");
    setAuthStatus("");
  };

  const submitAuth = async () => {
    const email = $("#authEmail").value.trim();
    const password = $("#authPassword").value;
    if (!email || !password) {
      setAuthStatus("Scrie emailul și parola.", "error");
      return;
    }
    const button = $("#authSubmit");
    button.disabled = true;
    setAuthStatus(state.authMode === "register" ? "Creez contul..." : "Verific contul...", "busy");
    try {
      const body = { email, password };
      if (state.authMode === "register") body.name = $("#authName").value.trim() || undefined;
      const payload = await postJson(`/api/auth/${state.authMode}`, body);
      state.token = payload.token;
      state.user = payload.user;
      localStorage.setItem(TOKEN_KEY, payload.token);
      setAuthStatus("");
      showAuthGate(false);
      await connect();
    } catch (error) {
      setAuthStatus(error.message, "error");
    } finally {
      button.disabled = false;
    }
  };

  const logout = async () => {
    try {
      await postJson("/api/auth/logout", {});
    } catch {
      /* the token may already be expired; clear it anyway */
    }
    clearToken();
    location.reload();
  };

  const connect = async ({ quiet = false } = {}) => {
    setEngine("checking", "Se conectează...");
    try {
      const health = await api("/api/health");
      state.health = health;
      state.mode = health.mode || "local";
      if (health.auth_required) {
        if (!state.token) {
          showAuthGate(true);
          setEngine("offline", "Autentificare necesară");
          return false;
        }
        try {
          const me = await api("/api/auth/me");
          state.user = me.user;
        } catch (error) {
          if (error.status === 401) {
            clearToken();
            showAuthGate(true);
            setEngine("offline", "Autentificare necesară");
            return false;
          }
          throw error;
        }
        if (!state.user) {
          clearToken();
          showAuthGate(true);
          setEngine("offline", "Autentificare necesară");
          return false;
        }
      } else {
        state.user = null;
        showAuthGate(false);
      }
      updateUserChip();
      setEngine("online", state.mode === "cloud" ? "Cloud · online" : "Motor local · online");
      showDisconnected(false);
      $("#footerMode").textContent =
        state.mode === "cloud" ? "FramaFlux Cloud · randare pe server" : "Local-first · fără cloud";
      await loadDefaults();
      loadFonts();
      await loadProjects();
      return true;
    } catch (error) {
      setEngine("offline", "Motor offline");
      showDisconnected(true);
      if (!quiet) toast(error.message, true);
      return false;
    }
  };

  const loadDefaults = async () => {
    try {
      const payload = await api("/api/defaults");
      state.defaults = payload;
      const select = $("#formatSelect");
      if (payload.formats?.length) {
        const previous = select.value;
        select.innerHTML = payload.formats
          .map((f) => `<option value="${escapeHtml(f.id)}">${escapeHtml(f.label)}</option>`)
          .join("");
        // Keep the user's (possibly restored) choice; fall back to the first format.
        select.value = payload.formats.some((f) => f.id === previous)
          ? previous
          : payload.formats[0].id;
      }
    } catch {
      /* defaults are cosmetic; the server validates every request anyway */
    }
  };

  const RECENT_STATE = {
    ready: "gata",
    queued: "în coadă",
    transcribing: "transcrie",
    subtitling: "generează subtitrări",
    rendering: "se randează",
    done: "finalizat",
    error: "eroare",
  };

  const isMontagePlan = (project) => {
    const plan = project?.plan || {};
    return (
      project?.workflow === "montage" ||
      plan.mode === "montage" ||
      plan.timeline?.mode === "montage"
    );
  };

  const normalizeWorkflow = (workflow) =>
    workflow === "montage" ? "montage" : workflow === "final" ? "final" : "edit";

  const RECENT_BADGE = { final: "subtitrare", montage: "montaj" };

  const loadProjects = async () => {
    const container = $("#recentProjects");
    try {
      const [editPayload, finalPayload] = await Promise.all([
        api("/api/projects").catch(() => ({ projects: [] })),
        api("/api/final/projects").catch(() => ({ projects: [] })),
      ]);
      const projects = [
        ...(editPayload?.projects || []).map((p) => ({
          ...p,
          kind: p.workflow === "montage" ? "montage" : "edit",
        })),
        ...(finalPayload?.projects || []).map((p) => ({ ...p, kind: "final" })),
      ].sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
      if (!projects.length) {
        container.innerHTML = '<p class="rail-empty">Niciun proiect încă.</p>';
        return;
      }
      container.innerHTML = projects
        .map((project) => {
          const isFinal = project.kind === "final";
          const badge = RECENT_BADGE[project.kind];
          const stateLabel = RECENT_STATE[project.status] || project.status || "";
          const meta = [fmtDate(project.created_at), project.duration ? fmtDur(project.duration) : ""]
            .filter(Boolean)
            .join(" · ");
          const pinned = Boolean(project.pinned);
          return `
            <div class="recent-row${pinned ? " is-pinned" : ""}">
              <button class="recent-item" type="button" data-project="${escapeHtml(project.id)}" data-kind="${isFinal ? "final" : "edit"}">
                <strong>${escapeHtml(project.name || "Proiect")}${badge ? `<span class="recent-kind">${escapeHtml(badge)}</span>` : ""}</strong>
                <small>${escapeHtml(meta)} <span class="recent-state">· ${escapeHtml(stateLabel)}</span></small>
              </button>
              <button class="recent-pin${pinned ? " is-pinned" : ""}" type="button" data-pin="${escapeHtml(project.id)}" data-kind="${isFinal ? "final" : "edit"}" data-pinned="${pinned ? "true" : "false"}" title="${pinned ? "Scoate din fixate" : "Fixează proiectul sus"}" aria-label="${pinned ? "Scoate din fixate" : "Fixează proiectul"} ${escapeHtml(project.name || "")}">${pinned ? "★" : "☆"}</button>
              <button class="recent-delete" type="button" data-delete="${escapeHtml(project.id)}" data-kind="${isFinal ? "final" : "edit"}" title="Șterge proiectul" aria-label="Șterge proiectul ${escapeHtml(project.name || "")}">✕</button>
            </div>`;
        })
        .join("");
    } catch {
      container.innerHTML = '<p class="rail-empty">Nu pot citi proiectele.</p>';
    }
  };

  /* ── Steps ─────────────────────────────────────────────────── */

  const finalStepReady = (n) => n === 1 || Boolean(state.final?.id);

  const updateFinalSteps = () => {
    const project = state.final;
    const hasProject = Boolean(project?.id);
    const hasText = Boolean(String(project?.text || "").trim()) || project?.subtitles?.status === "done";
    const hasVideo = project?.render?.status === "done" && Boolean(project?.render?.result?.output);
    $$("#finalSteps .final-step").forEach((link) => {
      const n = Number(link.dataset.finalStep);
      const ready = finalStepReady(n);
      const done = n === 1 ? hasProject : n === 2 ? hasText : hasVideo;
      link.classList.toggle("is-active", n === state.finalStep);
      link.classList.toggle("is-disabled", !ready);
      link.classList.toggle("is-done", done && n !== state.finalStep);
    });
  };

  const setFinalStep = (step, scroll = true) => {
    const allowed = finalStepReady(step) ? Math.min(3, Math.max(1, step)) : 1;
    state.finalStep = allowed;
    updateFinalSteps();
    if (scroll) {
      const card = $(`#finalCard${allowed}`);
      if (card) card.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  const updateWorkflowChrome = () => {
    const workflow = state.workflow;
    [
      ["#modeEdit", "edit"],
      ["#modeMontage", "montage"],
      ["#modeFinal", "final"],
    ].forEach(([selector, key]) => {
      const btn = $(selector);
      const active = workflow === key;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    $("#editSteps").classList.toggle("hidden", workflow !== "edit");
    $("#montageSteps").classList.toggle("hidden", workflow !== "montage");
    $("#finalSteps").classList.toggle("hidden", workflow !== "final");
  };

  const setWorkflow = (workflow) => {
    state.workflow = normalizeWorkflow(workflow);
    updateWorkflowChrome();
    if (state.workflow === "final") {
      ["#panelSource", "#panelMontage", "#panelPlan", "#panelRender"].forEach((sel) =>
        $(sel).classList.add("hidden")
      );
      $("#panelFinal").classList.remove("hidden");
      setFinalStep(state.finalStep || 1, false);
    } else {
      $("#panelFinal").classList.add("hidden");
      const step = state.workflow === "montage" ? state.montageStep || 1 : state.editStep || 1;
      setStep(step);
    }
  };

  const setStep = (requested) => {
    const montage = state.workflow === "montage";
    const project = state.project;
    const projectMatches = Boolean(project) && isMontagePlan(project) === montage;
    const hasPlan = projectMatches && Boolean(project?.plan);
    const hasResult = projectMatches && Boolean(project?.result?.output);
    const rendering = projectMatches && ["rendering", "queued"].includes(project?.status);
    let step = Math.min(3, Math.max(1, Number(requested) || 1));
    if (step === 2 && !hasPlan) step = 1;
    if (step === 3 && !(hasPlan || hasResult || rendering)) step = 1;
    if (montage) state.montageStep = step;
    else state.editStep = step;
    const stepsRoot = montage ? "#montageSteps" : "#editSteps";

    $$(`${stepsRoot} .step-link`).forEach((link) => {
      const n = Number(link.dataset.step);
      link.classList.toggle("is-active", n === step);
      link.classList.toggle(
        "is-disabled",
        n === 2 ? !hasPlan : n === 3 ? !(hasPlan || hasResult || rendering) : false
      );
      link.classList.toggle(
        "is-done",
        n === 2 ? hasPlan && step !== 2 : n === 3 ? hasResult && step !== 3 : false
      );
    });

    $("#panelSource").classList.toggle("hidden", montage || step !== 1);
    $("#panelMontage").classList.toggle("hidden", !montage || step !== 1);
    $("#panelPlan").classList.toggle("hidden", step !== 2);
    $("#panelRender").classList.toggle("hidden", step !== 3);
    $("#panelFinal").classList.add("hidden");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  /* ── Source form ───────────────────────────────────────────── */

  const setMode = (mode) => {
    state.mode = mode === "upload" ? "upload" : "local";
    $("#sourceLocal").classList.toggle("hidden", state.mode !== "local");
    $("#sourceUpload").classList.toggle("hidden", state.mode !== "upload");
    $$("#panelSource .seg-btn[data-mode]").forEach((btn) => {
      const active = btn.dataset.mode === state.mode;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    validateForm();
  };

  const hasLocalSource = () => Boolean($("#folderPath").value.trim());

  const hasUploadSource = () => state.clips.length > 0 && Boolean(state.music);

  const validateForm = () => {
    const ready = state.mode === "local" ? Boolean(hasLocalSource()) : hasUploadSource();
    $("#createBtn").disabled = !ready || state.busy;
    return ready;
  };

  const setStatus = (message, kind = "") => {
    const el = $("#createStatus");
    el.textContent = message || "";
    el.classList.toggle("is-error", kind === "error");
    el.classList.toggle("is-busy", kind === "busy");
  };

  const parseCutChoice = (value) => {
    const text = String(value || "music");
    if (text.startsWith("fixed")) {
      const every = Math.max(1, Math.round(Number(text.split("-")[1]) || 2));
      return { cut_mode: "fixed", cut_every_beats: every };
    }
    return { cut_mode: "music", cut_every_beats: 2 };
  };

  const setCutChoice = (select, settings) => {
    if (!select) return;
    if ((settings.cut_mode || "music") === "fixed") {
      const wanted = `fixed-${settings.cut_every_beats ?? 2}`;
      select.value = Array.from(select.options).some((o) => o.value === wanted) ? wanted : "music";
    } else {
      select.value = "music";
    }
  };

  const renderClipPick = () => {
    const available = $("#pickAvailable");
    const selected = $("#pickSelected");
    if (!available || !selected) return;
    available.innerHTML = state.clipPick.available.length
      ? state.clipPick.available
          .map(
            (name) => `
        <button class="pick-item" type="button" data-add-clip="${escapeHtml(name)}">
          <span aria-hidden="true">+</span> ${escapeHtml(name)}
        </button>`
          )
          .join("")
      : '<p class="rail-empty">Niciun clip disponibil.</p>';
    selected.innerHTML = state.clipPick.selected.length
      ? state.clipPick.selected
          .map(
            (name, index) => `
        <div class="pick-item is-selected">
          <span class="pick-order">${index + 1}</span>
          <span class="pick-name">${escapeHtml(name)}</span>
          <button type="button" class="pick-action" data-move-clip="${escapeHtml(name)}" data-dir="-1" ${index === 0 ? "disabled" : ""} aria-label="Mută mai sus">↑</button>
          <button type="button" class="pick-action" data-move-clip="${escapeHtml(name)}" data-dir="1" ${index === state.clipPick.selected.length - 1 ? "disabled" : ""} aria-label="Mută mai jos">↓</button>
          <button type="button" class="pick-action" data-remove-clip="${escapeHtml(name)}" aria-label="Scoate din montaj">✕</button>
        </div>`
          )
          .join("")
      : '<p class="rail-empty">Alege clipurile din stânga.</p>';
  };

  const loadFolderVideos = async () => {
    const folder = $("#folderPath").value.trim();
    if (!folder) {
      toast("Scrie întâi folderul cu clipuri.", true);
      return;
    }
    try {
      const payload = await api(`/api/folder/videos?folder=${encodeURIComponent(folder)}`);
      state.clipPick.available = (payload.videos || []).filter(
        (name) => !state.clipPick.selected.includes(name)
      );
      $("#folderVideosHint").textContent = `${payload.videos.length} video-uri în folder. Alege-le pe cele care intră în montaj.`;
      renderClipPick();
    } catch (error) {
      toast(error.message, true);
    }
  };

  const currentSettings = () => {
    const formats = state.defaults?.formats || [];
    const format = formats.find((f) => f.id === $("#formatSelect").value) || {
      width: 1920,
      height: 1080,
      fps: 30,
    };
    const cut = parseCutChoice($("#cutMode").value);
    return {
      name: $("#projectName").value.trim() || null,
      model: $("#styleModelPath").value.trim() || null,
      target_duration: num($("#targetDuration").value, 60),
      cut_mode: cut.cut_mode,
      cut_every_beats: cut.cut_every_beats,
      target_clips: Math.max(0, Math.round(num($("#targetClips").value, 0))),
      order: $("#clipOrder").value,
      clip_order:
        $("#manualClips").checked && state.clipPick.selected.length
          ? [...state.clipPick.selected]
          : null,
      width: format.width,
      height: format.height,
      fps: format.fps,
      fade_out: num($("#fadeOut").value, 1.5),
      loudness_lufs: num($("#loudness").value, -14),
    };
  };

  /* ── Upload handling ───────────────────────────────────────── */

  const updateClipsMeta = () => {
    const el = $("#clipsMeta");
    if (!state.clips.length) {
      el.textContent = "Niciun clip selectat";
      el.classList.remove("has-files");
      return;
    }
    const total = state.clips.reduce((sum, file) => sum + file.size, 0);
    el.textContent = `${state.clips.length} clipuri · ${fmtBytes(total)}`;
    el.classList.add("has-files");
  };

  const updateMusicMeta = () => {
    const el = $("#musicMeta");
    if (!state.music) {
      el.textContent = "Niciun fișier selectat";
      el.classList.remove("has-files");
      return;
    }
    el.textContent = `${state.music.name} · ${fmtBytes(state.music.size)}`;
    el.classList.add("has-files");
  };

  const addClips = (fileList) => {
    const incoming = Array.from(fileList || []).filter((file) => VIDEO_EXT.includes(ext(file.name)));
    const seen = new Set(state.clips.map((file) => `${file.name}:${file.size}`));
    incoming.forEach((file) => {
      const key = `${file.name}:${file.size}`;
      if (!seen.has(key)) {
        seen.add(key);
        state.clips.push(file);
      }
    });
    state.uploadId = null;
    updateClipsMeta();
    validateForm();
    if (incoming.length < Array.from(fileList || []).length) {
      toast("Unele fișiere au fost ignorate: nu sunt formate video acceptate.", true);
    }
  };

  const setMusic = (fileList) => {
    const file = Array.from(fileList || [])[0];
    if (!file) return;
    if (!AUDIO_EXT.includes(ext(file.name))) {
      toast("Piesa trebuie să fie un fișier audio (MP3, WAV, M4A...).", true);
      return;
    }
    state.music = file;
    state.uploadId = null;
    updateMusicMeta();
    validateForm();
  };

  const wireDropzone = (zone, onFiles) => {
    const input = zone.querySelector('input[type="file"]');
    if (!input) return;
    zone.addEventListener("click", (event) => {
      if (event.target.closest("button")) return;
      input.click();
    });
    zone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        input.click();
      }
    });
    input.addEventListener("change", () => onFiles(input.files));
    zone.addEventListener("dragover", (event) => {
      event.preventDefault();
      zone.classList.add("is-over");
    });
    zone.addEventListener("dragleave", () => zone.classList.remove("is-over"));
    zone.addEventListener("drop", (event) => {
      event.preventDefault();
      zone.classList.remove("is-over");
      onFiles(event.dataTransfer.files);
    });
  };

  /* ── Create project ────────────────────────────────────────── */

  const createProject = async () => {
    if (state.busy || !validateForm()) return;
    state.busy = true;
    validateForm();
    setStatus("Analizez sursele...", "busy");

    try {
      const settings = currentSettings();
      let project;
      if (state.mode === "local") {
        setStatus("Scanez clipurile și detectez ritmul...", "busy");
        project = await postJson("/api/projects/local", {
          folder: $("#folderPath").value.trim(),
          music: $("#musicPath").value.trim(),
          settings,
        });
      } else {
        const limit = (state.defaults?.max_upload_mb || 4096) * 1024 * 1024;
        const total = state.clips.reduce((sum, file) => sum + file.size, 0) + (state.music?.size || 0);
        if (total > limit) {
          throw new ApiError(`Fișierele depășesc limita de ${fmtBytes(limit)}.`, 413);
        }
        if (!state.uploadId) {
          setStatus(`Încarc ${state.clips.length} clipuri și piesa...`, "busy");
          const form = new FormData();
          state.clips.forEach((file) => form.append("clips", file, file.name));
          form.append("music", state.music, state.music.name);
          const uploaded = await api("/api/uploads", { method: "POST", body: form });
          state.uploadId = uploaded.upload_id;
        }
        setStatus("Scanez clipurile și detectez ritmul...", "busy");
        project = await postJson("/api/projects/upload", {
          upload_id: state.uploadId,
          settings,
        });
      }
      setStatus("");
      state.project = project;
      showProject(project);
      toast("Plan construit. Verifică tăieturile înainte de randare.");
      loadProjects();
    } catch (error) {
      setStatus(error.message, "error");
      toast(error.message, true);
    } finally {
      state.busy = false;
      validateForm();
    }
  };

  /* ── Montaj (one long recording, no music) ─────────────────── */

  const MONTAGE_FORMATS = {
    "9x16-1080": { width: 1080, height: 1920, fps: 30 },
    "16x9-1080": { width: 1920, height: 1080, fps: 30 },
    "16x9-720": { width: 1280, height: 720, fps: 30 },
  };

  const montageFormat = (id) => {
    const known = (state.defaults?.formats || []).find((f) => f.id === id);
    return known || MONTAGE_FORMATS[id] || MONTAGE_FORMATS["9x16-1080"];
  };

  const setMontageStatus = (message, kind = "") => {
    const el = $("#montageCreateStatus");
    if (!el) return;
    el.textContent = message || "";
    el.classList.toggle("is-error", kind === "error");
    el.classList.toggle("is-busy", kind === "busy");
  };

  const validateMontageForm = () => {
    const btn = $("#montageCreateBtn");
    if (!btn) return false;
    const ready =
      state.montageSource === "local"
        ? Boolean($("#montageVideoPath").value.trim())
        : Boolean(state.montageFile);
    btn.disabled = !ready || state.montageBusy;
    return ready;
  };

  const setMontageSource = (mode) => {
    state.montageSource = mode === "upload" ? "upload" : "local";
    $("#montageSourceLocal").classList.toggle("hidden", state.montageSource !== "local");
    $("#montageSourceUpload").classList.toggle("hidden", state.montageSource !== "upload");
    $("#montageTabLocal").classList.toggle("is-active", state.montageSource === "local");
    $("#montageTabUpload").classList.toggle("is-active", state.montageSource === "upload");
    $("#montageTabLocal").setAttribute("aria-selected", String(state.montageSource === "local"));
    $("#montageTabUpload").setAttribute("aria-selected", String(state.montageSource === "upload"));
    validateMontageForm();
  };

  const setMontageFile = (fileList) => {
    const file = Array.from(fileList || [])[0];
    if (!file) return;
    if (!VIDEO_EXT.includes(ext(file.name))) {
      toast("Filmarea trebuie să fie un fișier video (MP4, MOV, MKV...).", true);
      return;
    }
    state.montageFile = file;
    state.montageUploadId = null;
    const meta = $("#montageUploadMeta");
    meta.textContent = `${file.name} · ${fmtBytes(file.size)}`;
    meta.classList.add("has-files");
    validateMontageForm();
  };

  const montageSettingsFromForm = () => {
    const format = montageFormat($("#montageFormat").value);
    return {
      name: $("#montageName").value.trim() || null,
      mode: $("#montageMode").value,
      target_duration: num($("#montageTarget").value, 60),
      segment_length: num($("#montageSegment").value, 4),
      min_silence: num($("#montageMinSilence").value, 0.35),
      silence_db: num($("#montageSilenceDb").value, -35),
      width: format.width,
      height: format.height,
      fps: format.fps,
      fade_out: num($("#montageFadeOut").value, 1.5),
      loudness_lufs: num($("#montageLoudness").value, -14),
    };
  };

  const createMontageProject = async () => {
    if (state.montageBusy || !validateMontageForm()) return;
    state.montageBusy = true;
    validateMontageForm();
    setMontageStatus("Analizez filmarea...", "busy");
    try {
      const settings = montageSettingsFromForm();
      let project;
      if (state.montageSource === "local") {
        setMontageStatus("Detectez pauzele și construiesc montajul...", "busy");
        project = await postJson("/api/projects/montage/local", {
          video: $("#montageVideoPath").value.trim(),
          settings,
        });
      } else {
        const limit = (state.defaults?.max_upload_mb || 4096) * 1024 * 1024;
        if (state.montageFile.size > limit) {
          throw new ApiError(`Filmarea depășește limita de ${fmtBytes(limit)}.`, 413);
        }
        if (!state.montageUploadId) {
          setMontageStatus("Încarc filmarea...", "busy");
          const form = new FormData();
          form.append("file", state.montageFile, state.montageFile.name);
          const uploaded = await api("/api/montage/uploads", { method: "POST", body: form });
          state.montageUploadId = uploaded.upload_id;
        }
        setMontageStatus("Detectez pauzele și construiesc montajul...", "busy");
        project = await postJson("/api/projects/montage/upload", {
          upload_id: state.montageUploadId,
          settings,
        });
      }
      setMontageStatus("");
      state.project = project;
      showProject(project);
      toast("Montaj construit. Verifică segmentele înainte de randare.");
      loadProjects();
    } catch (error) {
      setMontageStatus(error.message, "error");
      toast(error.message, true);
    } finally {
      state.montageBusy = false;
      validateMontageForm();
    }
  };

  const montageReplan = async () => {
    if (!state.project || state.busy) return;
    state.busy = true;
    const button = $("#montageReplanBtn");
    button.disabled = true;
    button.textContent = "Regenerez...";
    try {
      const base = state.project.settings || {};
      const settings = {
        ...base,
        mode: $("#replanMontageMode").value,
        target_duration: num($("#replanMontageTarget").value, 60),
        segment_length: num($("#replanMontageSegment").value, 4),
        min_silence: num($("#replanMontageSilence").value, 0.35),
        silence_db: num($("#replanMontageSilenceDb").value, -35),
      };
      const project = await postJson(
        `/api/projects/${encodeURIComponent(state.project.id)}/montage/replan`,
        { settings }
      );
      showProject(project);
      toast("Montaj regenerat.");
    } catch (error) {
      toast(error.message, true);
    } finally {
      state.busy = false;
      button.disabled = false;
      button.textContent = "Regenerează";
    }
  };

  /* ── Plan view ─────────────────────────────────────────────── */

  const montageModeText = (mode) =>
    ({
      pauses: "taie pauzele",
      highlights: "momentele cele mai bune",
    })[mode] || String(mode || "automat");

  const applyPlanView = (montage) => {
    $("#effectsCard").classList.toggle("hidden", montage);
    $("#replanEditCard").classList.toggle("hidden", montage);
    $("#montageReplanCard").classList.toggle("hidden", !montage);
    $("#planPremiereBtn").classList.toggle("hidden", montage);
    $$("#planHeadRow [data-col]").forEach((th) => {
      th.textContent = montage ? th.dataset.montage : th.dataset.edit;
    });
  };

  const showProject = (project) => {
    state.project = project;
    const plan = project.plan || {};
    const timeline = plan.timeline || {};
    const diag = plan.diagnostics || {};
    const info = plan.project || {};
    const name = info.name || "Proiect FramaFlux";
    const montage = isMontagePlan(project);
    state.workflow = montage ? "montage" : "edit";
    updateWorkflowChrome();
    applyPlanView(montage);

    $("#planTitle").textContent = name;
    const audioSource = String(diag.audio_source || plan.audio?.source || "source");

    if (montage) {
      const usedMode = diag.used_cut_mode || timeline.cut_mode || "highlights";
      let subtitle = `${diag.segments || 0} segmente · ${montageModeText(usedMode)} · fără muzică`;
      if (audioSource === "silent") subtitle += " · fără pistă audio";
      $("#planSubtitle").textContent = subtitle;

      const stats = [
        ["DURATĂ", fmtDur(timeline.duration), "is-gold"],
        ["SEGMENTE", String(diag.segments ?? "—"), ""],
        ["TĂIETURI", String(diag.cuts ?? "—"), ""],
        ["STRATEGIE", montageModeText(usedMode), ""],
        ["AUDIO", audioSource === "silent" ? "Fără audio" : "Sursa originală", ""],
        ["FILMARE", fmtDur(diag.original_duration), ""],
        ["PAUZE TĂIATE", fmtDur(diag.silence_seconds), ""],
        ["INTERES CADRE", diag.average_interest != null ? `${Math.round(diag.average_interest * 100)}%` : "—", ""],
      ];
      $("#planStats").innerHTML = stats
        .map(
          ([label, value, cls]) => `
          <div class="stat">
            <div class="stat-label">${escapeHtml(label)}</div>
            <div class="stat-value ${cls}">${escapeHtml(value)}</div>
          </div>`
        )
        .join("");
    } else {
      const mode = diag.used_cut_mode || "music";
      let subtitle = `${diag.segments || 0} segmente · tăieturi alese automat după muzică`;
      if (mode === "fixed") {
        subtitle = diag.cut_fallback
          ? `${diag.segments || 0} segmente · ritm fix de rezervă (${timeline.cut_every_beats ?? 2} bătăi)`
          : `${diag.segments || 0} segmente · tăieturi fixe la fiecare ${timeline.cut_every_beats ?? 2} bătăi`;
      }
      if (diag.order_used === "chronological") {
        subtitle += " · ordine cronologică după ora filmării";
      }
      if (plan.clips?.selection_applied && plan.clips?.selected_count < plan.clips?.count) {
        subtitle += ` · ${plan.clips.selected_count} din ${plan.clips.count} clipuri alese după interes`;
      }
      $("#planSubtitle").textContent = subtitle;

      const spacingValue =
        diag.cut_spacing_min != null && mode === "music"
          ? `${diag.cut_spacing_min}–${diag.cut_spacing_max} bătăi`
          : `${timeline.cut_every_beats ?? 2} bătăi`;
      const selectedCount = plan.clips?.selected_count;
      const totalClips = plan.clips?.count;
      const uniqueClips =
        selectedCount != null && totalClips != null && selectedCount < totalClips
          ? `${diag.unique_clips_used ?? 0}/${selectedCount} din ${totalClips}`
          : `${diag.unique_clips_used ?? 0}/${totalClips ?? "—"}`;
      const stats = [
        ["DURATĂ", fmtDur(timeline.duration), "is-gold"],
        ["BPM", diag.bpm ? diag.bpm.toFixed(1) : "—", ""],
        ["SEGMENTE", String(diag.segments ?? "—"), ""],
        ["TĂIETURI PE RITM", `${diag.cuts_on_beat ?? 0}/${diag.cuts ?? 0}`, "is-gold"],
        ["RITM", spacingValue, ""],
        ["INTERES CADRE", diag.average_interest != null ? `${Math.round(diag.average_interest * 100)}%` : "—", ""],
        ["ORDINE", diag.order_used === "chronological" ? "Cronologică" : "Folder", ""],
        ["CLIPURI UNICE", uniqueClips, ""],
      ];
      $("#planStats").innerHTML = stats
        .map(
          ([label, value, cls]) => `
          <div class="stat">
            <div class="stat-label">${escapeHtml(label)}</div>
            <div class="stat-value ${cls}">${escapeHtml(value)}</div>
          </div>`
        )
        .join("");
    }

    const warnings = diag.warnings || [];
    const warningsEl = $("#planWarnings");
    warningsEl.classList.toggle("hidden", !warnings.length);
    warningsEl.innerHTML = warnings.length
      ? `<strong>Atenție</strong><ul>${warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul>`
      : "";

    // Say out loud which model/style was used, so it is never a silent guess.
    const modelNote = $("#planModelNote");
    if (modelNote) {
      const model = project.style_model;
      const learned = plan.style;
      const subtitleStyle = learned?.subtitle?.style;
      const bits = [];
      if (!montage) {
        if (model) {
          bits.push(
            `Model de stil folosit: ${escapeHtml(model.path)} · ${Number(model.references) || 0} referințe în bibliotecă`
          );
        } else if (learned) {
          bits.push(`Stil învățat aplicat · ${Number(learned.count) || 0} referințe`);
        }
        if (subtitleStyle) {
          bits.push(
            `stil subtitrare învățat: ${escapeHtml(subtitleStyle.font || "")} ${escapeHtml(String(subtitleStyle.font_size || ""))}px · ${escapeHtml(subtitleStyle.color || "")} → ${escapeHtml(subtitleStyle.highlight || "")}${subtitleStyle.uppercase ? " · MAJUSCULE" : ""} · ${escapeHtml(subtitleStyle.position || "bottom")}`
          );
        }
      }
      modelNote.classList.toggle("hidden", !bits.length);
      modelNote.innerHTML = bits.length
        ? `<span aria-hidden="true">◆</span> ${bits.join(" · ")}`
        : "";
    }

    const rows = (plan.segments || []).map((segment) => {
      const beat = segment.cut_beat_time;
      const interest =
        segment.source_interest != null
          ? ` · interes cadru ${Math.round(Number(segment.source_interest) * 100)}%`
          : "";
      const reason = segment.cut_reason || (montage ? "segment" : "bătaie");
      if (montage) {
        return `
          <tr class="${segment.index === 1 ? "is-first" : ""}">
            <td class="mono">${String(segment.index).padStart(2, "0")}</td>
            <td class="clip-name" title="${escapeHtml(segment.clip)}">${escapeHtml(segment.clip)}</td>
            <td class="mono" title="Fereastră din filmare${interest}">${fmtDur(segment.source_in)} → ${fmtDur(segment.source_out)}</td>
            <td class="mono">${fmtDur(segment.duration)}</td>
            <td class="mono">${fmtDur(segment.timeline_start)}</td>
            <td class="mono">${escapeHtml(String(segment.frames ?? "—"))}</td>
            <td><span class="cut-reason">${escapeHtml(reason)}</span></td>
          </tr>`;
      }
      return `
        <tr class="${segment.index === 1 ? "is-first" : ""}">
          <td class="mono">${String(segment.index).padStart(2, "0")}</td>
          <td class="clip-name" title="${escapeHtml(segment.clip)}">${escapeHtml(segment.clip)}</td>
          <td class="mono" title="Fereastră din clip${interest}">${fmtDur(segment.source_in)} → ${fmtDur(segment.source_out)}</td>
          <td class="mono">${fmtDur(segment.duration)}</td>
          <td class="mono">${fmtDur(segment.timeline_start)}</td>
          <td class="mono">${beat === null || beat === undefined ? "start" : fmtDur(beat)}</td>
          <td>${
            segment.index === 1
              ? '<span class="mono">start</span>'
              : `<span class="beat-dot ${segment.on_beat ? "" : "off"}" title="${segment.on_beat ? "pe bătaie" : "în afara bătaiei"}"></span><span class="cut-reason">${escapeHtml(reason)}</span>`
          }</td>
        </tr>`;
    });
    $("#planRows").innerHTML = rows.join("");
    $("#segmentCount").textContent = `${rows.length} segmente`;
    if (montage) {
      $("#planSummary").textContent =
        `${fmtDur(timeline.duration)} · ${diag.segments ?? rows.length} segmente · ` +
        `${diag.cuts ?? 0} tăieturi · ${montageModeText(diag.used_cut_mode || timeline.cut_mode || "highlights")} · ` +
        `${audioSource === "silent" ? "fără audio" : "audio din filmarea sursă"}`;
    } else {
      const mode = diag.used_cut_mode || "music";
      const rhythm =
        diag.cut_spacing_min != null && mode === "music"
          ? `ritm ${diag.cut_spacing_min}–${diag.cut_spacing_max} bătăi · `
          : "";
      $("#planSummary").textContent =
        `${fmtDur(timeline.duration)} · ${diag.bpm ? diag.bpm.toFixed(1) : "—"} BPM · ` +
        `${diag.cuts_on_beat ?? 0}/${diag.cuts ?? 0} tăieturi pe ritm · ${rhythm}` +
        `${diag.repeated_uses || 0} refolosiri`;
    }

    const settings = project.settings || {};
    if (montage) {
      $("#replanMontageMode").value = settings.mode || "auto";
      $("#replanMontageTarget").value = settings.target_duration ?? timeline.target_duration ?? 60;
      $("#replanMontageSegment").value = settings.segment_length ?? 4;
      $("#replanMontageSilence").value = settings.min_silence ?? 0.35;
      $("#replanMontageSilenceDb").value = settings.silence_db ?? -35;
    } else {
      if ($("#styleModelPath")) $("#styleModelPath").value = settings.model || "";
      $("#replanTarget").value = settings.target_duration ?? 60;
      $("#replanClips").value = settings.target_clips ?? 0;
      setCutChoice($("#replanCut"), settings);
      $("#replanOrder").value = settings.order || "chronological";
      if ($("#manualClips")) {
        const order = settings.clip_order || [];
        $("#manualClips").checked = order.length > 0;
        $("#manualClipsBox").classList.toggle("hidden", order.length === 0);
        state.clipPick.selected = [...order];
        state.clipPick.available = [];
        renderClipPick();
      }
    }

    updateRenderButton();
    setStep(2);
  };

  const replan = async () => {
    if (!state.project || state.busy) return;
    state.busy = true;
    const button = $("#replanBtn");
    button.disabled = true;
    button.textContent = "Regenerez...";
    try {
      const cut = parseCutChoice($("#replanCut").value);
      const settings = {
        ...(state.project.settings || {}),
        target_duration: num($("#replanTarget").value, 60),
        cut_mode: cut.cut_mode,
        cut_every_beats: cut.cut_every_beats,
        target_clips: Math.max(0, Math.round(num($("#replanClips").value, 0))),
        order: $("#replanOrder").value,
      };
      const project = await postJson(`/api/projects/${encodeURIComponent(state.project.id)}/replan`, {
        settings,
      });
      showProject(project);
      toast("Plan regenerat.");
    } catch (error) {
      toast(error.message, true);
    } finally {
      state.busy = false;
      button.disabled = false;
      button.textContent = "Regenerează";
    }
  };

  /* ── Subtitles ─────────────────────────────────────────────── */

  const COLOR_RE = /^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;

  const normHex = (value) => {
    const match = COLOR_RE.exec(String(value || "").trim());
    if (!match) return null;
    let digits = match[1];
    if (digits.length === 3) {
      digits = digits.split("").map((ch) => ch + ch).join("");
    }
    return `#${digits.toUpperCase()}`;
  };

  // Fine vertical placement: the slider sends an exact position_y while the
  // select stays a quick preset ("auto" = the old alignment + margin).
  const positionSliderValue = (position) =>
    position === "top" ? 8 : position === "middle" ? 50 : 92;

  const bindPositionSlider = (selectSel, sliderSel, valueSel, flagKey) => {
    const select = $(selectSel);
    const slider = $(sliderSel);
    const value = $(valueSel);
    if (!select || !slider || !value) return;
    slider.addEventListener("input", () => {
      state[flagKey] = true;
      value.textContent = `${slider.value}%`;
    });
    select.addEventListener("change", () => {
      state[flagKey] = false;
      slider.value = positionSliderValue(select.value);
      value.textContent = "auto";
    });
  };

  const applyPositionSlider = (selectSel, sliderSel, valueSel, style, flagKey) => {
    const select = $(selectSel);
    const slider = $(sliderSel);
    const value = $(valueSel);
    if (!select || !slider || !value) return;
    if (style?.position_y != null) {
      slider.value = Math.round(Number(style.position_y) * 100);
      state[flagKey] = true;
      value.textContent = `${slider.value}%`;
    } else {
      state[flagKey] = false;
      select.value = style?.position || select.value;
      slider.value = positionSliderValue(select.value);
      value.textContent = "auto";
    }
  };

  const setColorPair = (colorId, hexId, value) => {
    const norm = normHex(value);
    if (!norm) return;
    $(colorId).value = norm.toLowerCase();
    $(hexId).value = norm;
    $(hexId).classList.remove("is-invalid");
  };

  const fontOptionLabel = (font) => {
    if (font.diacritics === true) return `${font.family} ✓`;
    if (font.diacritics === null) return `${font.family} ?`;
    return `${font.family} — fără diacritice`;
  };

  const HINT_OK = "✓ = are toate diacriticele românești (ă â î ș ț și majuscule).";
  const HINT_MISSING =
    "⚠ Fontul ales nu are toate diacriticele românești — se generează cu excepție (posibile pătrățele la ă â î ș ț).";

  const fillFontSelect = (select, hint, showAll, preferred, catalog) => {
    if (!catalog) return;
    if (catalog.error) {
      select.innerHTML = '<option value="">Fonturile nu s-au putut încărca</option>';
      if (hint) hint.textContent = HINT_OK;
      return;
    }
    const current = preferred || select.value || catalog.default || "Arial";
    const fonts = catalog.fonts || [];
    const groups = [
      ["Cu toate diacriticele românești ✓", fonts.filter((f) => f.diacritics === true)],
      ["Fără verificare (lipsește fontTools)", fonts.filter((f) => f.diacritics === null)],
    ];
    if (showAll) {
      groups.push([
        "Fără toate diacriticele — posibile pătrățele la ă â î ș ț",
        fonts.filter((f) => f.diacritics === false),
      ]);
    }
    const option = (font) =>
      `<option value="${escapeHtml(font.family)}">${escapeHtml(fontOptionLabel(font))}</option>`;
    select.innerHTML =
      groups
        .filter(([, items]) => items.length)
        .map(([label, items]) => `<optgroup label="${escapeHtml(label)}">${items.map(option).join("")}</optgroup>`)
        .join("") || '<option value="">Niciun font disponibil</option>';
    const has = (name) => Array.from(select.options).some((o) => o.value === name);
    if (preferred && has(preferred)) select.value = preferred;
    else if (has(current)) select.value = current;
    else if (catalog.default && has(catalog.default)) select.value = catalog.default;
    const chosen = (catalog.fonts || []).find((f) => f.family === select.value);
    if (hint) hint.textContent = chosen && chosen.diacritics === false ? HINT_MISSING : HINT_OK;
  };

  const populateFinalFontSelect = (preferred) => {
    fillFontSelect($("#finalFont"), $("#finalFontHint"), $("#finalShowAll").checked, preferred, state.fonts);
    syncFinalStylePreview();
  };

  const loadFonts = () => {
    if (state.fonts) return Promise.resolve(state.fonts);
    if (state.fontsPromise) return state.fontsPromise;
    state.fontsPromise = api("/api/fonts")
      .then((payload) => {
        state.fonts = payload;
        populateFinalFontSelect();
        return payload;
      })
      .catch((error) => {
        state.fonts = { fonts: [], default: "Arial", style: {}, error: error.message };
        populateFinalFontSelect();
        return state.fonts;
      });
    return state.fontsPromise;
  };

  const updateRenderButton = () => {
    const btn = $("#renderBtn");
    if (!btn) return;
    const withFx = state.workflow !== "montage" && Boolean($("#fxEnabled")?.checked);
    btn.innerHTML = `${withFx ? "Randează cu efecte" : "Randează"} <span aria-hidden="true">→</span>`;
  };

  const effectsFromForm = () => {
    if (!$("#fxEnabled")?.checked) return null;
    const flashEnabled = Boolean($("#fxFlash")?.checked);
    const zoomEnabled = Boolean($("#fxZoom")?.checked);
    const titleEnabled = Boolean($("#fxTitle")?.checked);
    const transitionEnabled = Boolean($("#fxTransition")?.checked);
    return {
      enabled: true,
      flash: {
        enabled: flashEnabled,
        color: normHex($("#fxFlashColor")?.value || "#FFD24A") || "#FFD24A",
        intensity: Math.min(1, Math.max(0, num($("#fxFlashIntensity")?.value, 0.55))),
        duration: 0.16,
        every_beats: Math.max(1, Math.round(num($("#fxFlashEvery")?.value, 4))),
        max_count: 8,
        on: "beats",
      },
      zoom: {
        enabled: zoomEnabled,
        scale: Math.min(2, Math.max(1.01, num($("#fxZoomScale")?.value, 1.08))),
        duration: 0.32,
        every_beats: 2,
        max_count: 12,
        on: "beats",
      },
      title: {
        enabled: titleEnabled,
        text: ($("#fxTitleText")?.value || "").trim(),
        subtitle: "",
        start: 0,
        duration: Math.max(0.5, num($("#fxTitleDuration")?.value, 2.5)),
        position: "center",
        font: "Playfair Display",
        font_size: 96,
        color: "#F5F1E8",
        accent: "#D4AF37",
        uppercase: false,
      },
      transitions: {
        enabled: transitionEnabled,
        style: $("#fxTransitionStyle")?.value || "auto",
        duration: Math.min(1.6, Math.max(0.12, num($("#fxTransitionDuration")?.value, 0.45))),
        intensity: Math.min(2, Math.max(0.2, num($("#fxTransitionIntensity")?.value, 1))),
        at: $("#fxTransitionAt")?.value || "cuts",
        every_beats: 4,
        max_count: 0,
        seed: 0,
      },
    };
  };

  const fillCuePreview = (container, noteEl, cues, total, style) => {
    if (!container) return;
    const shown = cues || [];
    const count = total ?? shown.length;
    if (noteEl) {
      noteEl.textContent =
        count > shown.length ? `Primele ${shown.length} din ${count} captions` : `${shown.length} captions`;
    }
    const hl = style?.highlight || "#FFD24A";
    const base = style?.color || "#FFFFFF";
    const attachLeading = new Set(Array.from(",.!?;:%)]}»”’…-–—/"));
    const wordSpan = (word, index) => {
      const text = String(word.text || "");
      const glue = index > 0 && text && attachLeading.has(text[0]);
      const sep = index === 0 || glue ? "" : " ";
      return `${sep}<span class="sub-cue-word${index === 0 ? " is-first" : ""}" style="--hl:${escapeHtml(hl)};--base:${escapeHtml(base)}" title="${fmtDur(word.start)} → ${fmtDur(word.end)}">${escapeHtml(text)}</span>`;
    };
    container.innerHTML = shown
      .map((cue) => {
        const words = (cue.words || []).map(wordSpan).join("");
        return `
          <div class="sub-cue">
            <span class="sub-cue-time">${fmtDur(cue.start)} → ${fmtDur(cue.end)}</span>
            <span class="sub-cue-text">${words || escapeHtml(cue.text)}</span>
          </div>`;
      })
      .join("");
  };

  const wireColorPair = (colorId, hexId, onChange = () => {}) => {
    const color = $(colorId);
    const hex = $(hexId);
    color.addEventListener("input", () => {
      hex.value = color.value.toUpperCase();
      hex.classList.remove("is-invalid");
      onChange();
    });
    hex.addEventListener("input", () => {
      const norm = normHex(hex.value);
      hex.classList.toggle("is-invalid", !norm);
      if (norm) color.value = norm.toLowerCase();
      onChange();
    });
    hex.addEventListener("blur", () => {
      const norm = normHex(hex.value);
      if (norm) hex.value = norm;
      hex.classList.toggle("is-invalid", !norm);
    });
  };

  /* ── Final video (no timeline) ────────────────────────────── */

  const renderWarningsInto = (el, warnings) => {
    if (!el) return;
    const list = (warnings || []).filter(Boolean);
    el.classList.toggle("hidden", !list.length);
    el.innerHTML = list.length
      ? `<strong>Atenție</strong><ul>${list.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul>`
      : "";
  };

  const setFinalProgress = (selector, text, kind = "") => {
    const el = $(selector);
    if (!el) return;
    el.textContent = text || "";
    el.classList.toggle("is-error", kind === "error");
    el.classList.toggle("is-done", kind === "done");
    el.classList.toggle("is-busy", kind === "busy");
  };

  const updateFinalTextMeta = () => {
    const value = $("#finalText").value;
    const words = value.trim() ? value.trim().split(/\s+/).length : 0;
    $("#finalTextMeta").textContent = `${words} cuvinte · ${value.length} caractere`;
  };

  const finalStatuses = (project) => ({
    transcript: project?.transcript?.status || null,
    subtitles: project?.subtitles?.status || null,
    render: project?.render?.status || null,
  });

  const finalJobsRunning = (project) =>
    ["transcript", "subtitles", "render"].some((key) => project?.[key]?.status === "running");

  const stopFinalPolling = () => {
    if (state.finalPollTimer) {
      clearTimeout(state.finalPollTimer);
      state.finalPollTimer = null;
    }
  };

  const syncFinalStylePreview = () => {
    const preview = $("#finalStylePreview");
    if (!preview) return;
    const select = $("#finalFont");
    const base = normHex($("#finalColorHex").value) || ($("#finalColor").value || "#FFFFFF").toUpperCase();
    const highlight =
      normHex($("#finalHighlightHex").value) || ($("#finalHighlight").value || "#FFD24A").toUpperCase();
    const size = Math.max(20, Math.min(42, Math.round(num($("#finalSize").value, 62) * 0.48)));
    preview.style.fontFamily = `"${(select.value || "Arial").replaceAll('"', "")}", "Segoe UI", sans-serif`;
    preview.style.fontWeight = "700";
    preview.style.fontSize = `${size}px`;
    preview.style.textTransform = $("#finalCase").value === "upper" ? "uppercase" : "none";
    preview.style.fontStyle = "normal";
    $$("#finalStylePreview .sub-preview-word").forEach((word) => {
      word.style.color = word.dataset.preview === "hi" ? highlight : base;
    });
  };

  const finalSubtitleStyle = () => {
    const color = normHex($("#finalColorHex").value);
    const highlight = normHex($("#finalHighlightHex").value);
    if (!color) {
      throw new Error("Culoarea de bază nu este validă. Folosește hexazecimal, de exemplu #FFFFFF.");
    }
    if (!highlight) {
      throw new Error("Culoarea cuvântului rostit nu este validă. Folosește hexazecimal, de exemplu #FFD24A.");
    }
    const defaults = state.fonts?.style || {};
    return {
      font: $("#finalFont").value || defaults.font || "Arial",
      font_size: Math.round(num($("#finalSize").value, 62)),
      bold: defaults.bold ?? true,
      italic: defaults.italic ?? false,
      color,
      highlight,
      outline_color: defaults.outline_color || "#000000",
      outline: num($("#finalOutline").value, 4),
      shadow: num($("#finalShadow").value, 2),
      position: $("#finalPosition").value,
      position_y: state.finalPositionYDirty ? num($("#finalPositionY").value, 50) / 100 : undefined,
      margin_v: defaults.margin_v ?? 90,
      max_chars: defaults.max_chars ?? 40,
      max_words: Math.round(num($("#finalMaxWords").value, 6)),
      max_duration: defaults.max_duration ?? 3.5,
      highlight_mode: $("#finalMode").value,
      uppercase: $("#finalCase").value === "upper",
      lead_in: defaults.lead_in ?? 0.08,
      hold: defaults.hold ?? 0.35,
    };
  };

  const applyFinalStyle = (sub) => {
    if (!sub) {
      syncFinalStylePreview();
      return;
    }
    const style = sub.style || {};
    const settings = sub.settings || {};
    if (settings.model && Array.from($("#finalModel").options).some((o) => o.value === settings.model)) {
      $("#finalModel").value = settings.model;
    }
    if (settings.language != null) {
      const lang = settings.language || "auto";
      if (Array.from($("#finalLanguage").options).some((o) => o.value === lang)) {
        $("#finalLanguage").value = lang;
      }
    }
    if (settings.vad != null) $("#finalVad").checked = Boolean(settings.vad);
    if (style.color) setColorPair("#finalColor", "#finalColorHex", style.color);
    if (style.highlight) setColorPair("#finalHighlight", "#finalHighlightHex", style.highlight);
    if (style.font_size) $("#finalSize").value = style.font_size;
    if (style.position) $("#finalPosition").value = style.position;
    applyPositionSlider("#finalPosition", "#finalPositionY", "#finalPositionYValue", style, "finalPositionYDirty");
    if (style.highlight_mode) $("#finalMode").value = style.highlight_mode;
    $("#finalCase").value = style.uppercase ? "upper" : "normal";
    if (style.max_words) $("#finalMaxWords").value = style.max_words;
    if (style.outline != null) $("#finalOutline").value = style.outline;
    if (style.shadow != null) $("#finalShadow").value = style.shadow;
    const fontName = style.font || state.fonts?.default || "Arial";
    const entry = (state.fonts?.fonts || []).find((f) => f.family === fontName);
    $("#finalShowAll").checked = Boolean(entry && entry.diacritics === false);
    populateFinalFontSelect(fontName);
    syncFinalStylePreview();
  };

  const refreshFinalUI = (project) => {
    state.final = project || null;
    const hasProject = Boolean(project?.id);
    $("#finalCard2").classList.toggle("is-locked", !hasProject);
    $("#finalCard3").classList.toggle("is-locked", !hasProject);

    const infoEl = $("#finalVideoInfo");
    if (!hasProject) {
      infoEl.classList.add("hidden");
      infoEl.innerHTML = "";
      $("#finalOutputHint").textContent = "final_subtitrari.mp4";
      $("#finalDraftTxt").classList.add("hidden");
      $("#finalDraftCues").classList.add("hidden");
      $("#finalTranscribeBtn").disabled = true;
      $("#finalSaveTextBtn").disabled = true;
      $("#finalLoadTextBtn").disabled = true;
      $("#finalSubsBtn").disabled = true;
      $("#finalSubsResult").classList.add("hidden");
      $("#finalRenderBtn").disabled = true;
      $("#finalRenderResult").classList.add("hidden");
      $("#finalRenderError").classList.add("hidden");
      ["#finalTranscribeProgress", "#finalTextStatus", "#finalSubsProgress", "#finalRenderProgress"].forEach((s) =>
        setFinalProgress(s, "")
      );
      renderWarningsInto($("#finalTextWarnings"), []);
      renderWarningsInto($("#finalSubWarnings"), []);
      updateFinalSteps();
      return;
    }
    $("#finalTranscribeBtn").disabled = false;
    $("#finalSaveTextBtn").disabled = false;
    $("#finalLoadTextBtn").disabled = false;

    const outputs = project.outputs || {};
    const video = project.video || {};
    const nameInput = $("#finalName");
    if (document.activeElement !== nameInput) nameInput.value = project.name || outputs.label || "";
    if (project.name) nameInput.placeholder = `ex. ${project.name}`;

    infoEl.classList.remove("hidden");
    infoEl.innerHTML =
      `<strong>${escapeHtml(video.file || "video")}</strong> · ${fmtDur(video.duration)} · ` +
      `${escapeHtml(String(video.width || "?"))}×${escapeHtml(String(video.height || "?"))} · ` +
      `${Number(video.fps || 0).toFixed(2)} fps` +
      `${video.has_audio === false ? ' · <span class="gold">fără pistă audio</span>' : ""}` +
      `<br />Nume final: <span class="gold">${escapeHtml(project.name || outputs.label || "")}</span>` +
      `<br />Fișiere derivate: <strong>${escapeHtml(outputs.video || "")}</strong> · ` +
      `${escapeHtml(outputs.ass || "")} · ${escapeHtml(outputs.srt || "")} · ${escapeHtml(outputs.json || "")}` +
      `<br />Sursa rămâne neatinsă: ${escapeHtml(video.path || "")}`;
    $("#finalOutputHint").textContent = outputs.video || "final_subtitrari.mp4";

    /* Text */
    const textarea = $("#finalText");
    const serverText = String(project.text || "");
    const transcript = project.transcript || null;
    if (!state.finalTextDirty && document.activeElement !== textarea && textarea.value !== serverText) {
      textarea.value = serverText;
    }
    updateFinalTextMeta();
    state.finalServerText = serverText;

    const draftLink = $("#finalDraftTxt");
    const transcribeBtn = $("#finalTranscribeBtn");
    const textWarnings = [...((transcript && transcript.warnings) || [])];
    if (transcript?.status === "done" && transcript.txt_url) {
      draftLink.href = authUrl(`${transcript.txt_url}?v=${Date.now()}`);
      draftLink.setAttribute("download", outputs.draft_txt || `${video.file || "video"}_transcriere.txt`);
      draftLink.classList.remove("hidden");
    } else {
      draftLink.classList.add("hidden");
    }
    if (transcript?.status === "running") {
      transcribeBtn.disabled = true;
      transcribeBtn.textContent = "Se transcrie local...";
      setFinalProgress("#finalTranscribeProgress", transcript.progress || "Transcriu local (Whisper)...", "busy");
    } else {
      transcribeBtn.disabled = false;
      transcribeBtn.textContent =
        transcript?.status === "done"
          ? "Regenerează draftul textului (local)"
          : "Generează draftul textului (local)";
      if (transcript?.status === "done") {
        const ts = transcript.stats || {};
        const engine = ts.device === "cache" ? "din cache" : `${ts.device}/${ts.compute_type}`;
        setFinalProgress(
          "#finalTranscribeProgress",
          `✓ draft gata · ${ts.cues ?? 0} captions · ${ts.model}/${ts.language || "auto"} (${engine})`,
          "done"
        );
      } else if (transcript?.status === "error") {
        setFinalProgress("#finalTranscribeProgress", transcript.error || "Transcrierea a eșuat.", "error");
      } else {
        setFinalProgress("#finalTranscribeProgress", "");
      }
    }
    if (
      state.finalTextDirty &&
      transcript?.status === "done" &&
      serverText &&
      serverText === String(transcript.text || "") &&
      textarea.value !== serverText
    ) {
      textWarnings.push(
        "Draftul generat nu a suprascris textul din casetă (ai modificări nesalvate). Salvează textul tău sau descarcă draftul .txt."
      );
    }
    renderWarningsInto($("#finalTextWarnings"), textWarnings);

    const draftCues = $("#finalDraftCues");
    if (transcript?.status === "done" && (transcript.cues || []).length) {
      draftCues.classList.remove("hidden");
      fillCuePreview(
        draftCues,
        null,
        transcript.cues || [],
        transcript.cues_total,
        { color: "#FFFFFF", highlight: "#FFD24A" }
      );
    } else {
      draftCues.classList.add("hidden");
      draftCues.innerHTML = "";
    }

    /* Subtitles */
    const sub = project.subtitles || null;
    const subsBtn = $("#finalSubsBtn");
    const subResult = $("#finalSubsResult");
    const subWarnings = [...((sub && sub.warnings) || [])];
    if (!sub) {
      subsBtn.disabled = false;
      subsBtn.textContent = "Generează subtitrările";
      setFinalProgress("#finalSubsProgress", "");
      subResult.classList.add("hidden");
    } else if (sub.status === "running") {
      subsBtn.disabled = true;
      subsBtn.textContent = "Se generează...";
      setFinalProgress("#finalSubsProgress", sub.progress || "Aliniez textul pe voce...", "busy");
      subResult.classList.add("hidden");
    } else if (sub.status === "error") {
      subsBtn.disabled = false;
      subsBtn.textContent = "Generează subtitrările";
      setFinalProgress("#finalSubsProgress", sub.error || "Generarea subtitrărilor a eșuat.", "error");
      subResult.classList.add("hidden");
    } else {
      subsBtn.disabled = false;
      subsBtn.textContent = "Regenerează subtitrările";
      const stats = sub.stats || {};
      if (!stats.cues) {
        setFinalProgress(
          "#finalSubsProgress",
          "Niciun cuvânt de subtitrat găsit. Verifică textul sau încearcă alt model Whisper / fără VAD.",
          "error"
        );
        subResult.classList.add("hidden");
      } else {
        setFinalProgress("#finalSubsProgress", `✓ ${stats.cues} captions · ${stats.words} cuvinte`, "done");
        subResult.classList.remove("hidden");
        const style = sub.style || {};
        const modeLabel =
          { jump: "karaoke clasic", sweep: "umplere lină", active: "doar cuvântul rostit" }[
            style.highlight_mode
          ] || "karaoke";
        const align = stats.aligned;
        const alignText = align
          ? `text aliniat ${align.matched}/${align.script_tokens} cuvinte (${align.interpolated} interpolate)`
          : "transcriere directă (fără text atașat)";
        const engine = stats.device === "cache" ? "din cache" : `${stats.device}/${stats.compute_type}`;
        const staleNote = sub.stale ? " · ⚠ text schimbat după generare — regenerează" : "";
        $("#finalSubSummary").textContent =
          `${stats.cues} captions · ${stats.words} cuvinte · ${alignText} · ` +
          `font ${style.font} ${style.font_size} px · ${style.color} → ${style.highlight} (${modeLabel}) · ` +
          `${stats.model}/${stats.language || "auto"} (${engine})${staleNote}`;
        const link = (selector, url, filename) => {
          const el = $(selector);
          if (!el) return;
          el.href = authUrl(`${url}?v=${Date.now()}`);
          el.setAttribute("download", filename);
        };
        link("#finalSubAss", sub.ass_url, outputs.ass || "subtitrari.ass");
        link("#finalSubSrt", sub.srt_url, outputs.srt || "subtitrari.srt");
        link("#finalSubJson", sub.json_url, outputs.json || "subtitrari.json");
        const premiereXml = $("#finalPremiereXml");
        const premiereZip = $("#finalPremiereZip");
        if (premiereXml && state.final?.id) {
          premiereXml.href = authUrl(
            `/api/final/projects/${encodeURIComponent(state.final.id)}/premiere.xml`
          );
          premiereXml.setAttribute("download", `${outputs.label || "final"}.xml`);
        }
        if (premiereZip && state.final?.id) {
          premiereZip.href = authUrl(
            `/api/final/projects/${encodeURIComponent(state.final.id)}/premiere.zip`
          );
          premiereZip.setAttribute("download", `${outputs.label || "final"}_premiere.zip`);
        }
        const overlayMov = $("#finalOverlayMov");
        if (overlayMov && state.final?.id) {
          overlayMov.href = authUrl(
            `/api/final/projects/${encodeURIComponent(state.final.id)}/overlay.mov`
          );
          overlayMov.setAttribute("download", `${outputs.label || "final"}_strat_subtitrare.mov`);
        }
        const overlayXml = $("#finalPremiereOverlayXml");
        if (overlayXml && state.final?.id) {
          overlayXml.href = authUrl(
            `/api/final/projects/${encodeURIComponent(state.final.id)}/premiere-overlay.xml`
          );
          overlayXml.setAttribute("download", `${outputs.label || "final"}_cu_strat.xml`);
        }
        fillCuePreview($("#finalSubCues"), $("#finalSubNote"), sub.cues || [], sub.cues_total, style);
        renderFinalCueEditor(sub);
        renderFinalFramePreview(sub);
        if (sub.stale) {
          subWarnings.push(
            "Textul s-a schimbat după generarea subtitrărilor; regenerează-le înainte de ardere."
          );
        }
      }
    }
    renderWarningsInto($("#finalSubWarnings"), subWarnings);

    /* Render */
    const render = project.render || null;
    const renderBtn = $("#finalRenderBtn");
    const renderResult = $("#finalRenderResult");
    const renderError = $("#finalRenderError");
    let currentStyle = null;
    try {
      currentStyle = finalSubtitleStyle();
    } catch {
      currentStyle = null;
    }
    const styleChanged =
      Boolean(currentStyle) &&
      sub?.status === "done" &&
      styleSignature(currentStyle) !== styleSignature(sub.style);
    const subsReady =
      sub?.status === "done" && (sub?.stats?.cues || 0) > 0 && !sub?.stale && !styleChanged;
    const applyStyleBtn = $("#finalApplyStyleBtn");
    if (applyStyleBtn) applyStyleBtn.classList.toggle("hidden", !styleChanged);
    if (render?.status === "running") {
      renderBtn.disabled = true;
      renderBtn.innerHTML = 'Se arde... <span aria-hidden="true">…</span>';
      setFinalProgress("#finalRenderProgress", render.progress || "Ard subtitrările...", "busy");
      renderResult.classList.add("hidden");
      renderError.classList.add("hidden");
    } else {
      renderBtn.disabled = !subsReady;
      renderBtn.innerHTML =
        render?.status === "done"
          ? 'Re-arde într-un MP4 nou <span aria-hidden="true">→</span>'
          : 'Arde subtitrările în MP4 nou <span aria-hidden="true">→</span>';
      if (render?.status === "error") {
        setFinalProgress("#finalRenderProgress", "");
        renderError.classList.remove("hidden");
        renderError.innerHTML = `<strong>Arderea nu a reușit</strong><ul><li>${escapeHtml(
          render.error || "Eroare necunoscută la FFmpeg."
        )}</li></ul>`;
        renderResult.classList.add("hidden");
      } else if (styleChanged) {
        setFinalProgress(
          "#finalRenderProgress",
          "Stilul (font/culori) s-a schimbat după generare. Îl poți aplica pe subtitrarea salvată (fără să pierzi corecturile) sau regenera.",
          "busy"
        );
      } else if (render?.status === "done" && render.stale) {
        renderResult.classList.add("hidden");
        setFinalProgress(
          "#finalRenderProgress",
          "Subtitrările au fost corectate după ardere. Re-arde într-un MP4 nou ca să vezi versiunea finală.",
          "busy"
        );
      } else if (render?.status === "done" && render.result?.output) {
        const result = render.result;
        setFinalProgress(
          "#finalRenderProgress",
          `✓ MP4 nou cu subtitrări arse · ${fmtBytes(result.size_bytes)} · ${Number(result.elapsed_seconds || 0).toFixed(1)}s`,
          "done"
        );
        renderError.classList.add("hidden");
        renderResult.classList.remove("hidden");
        const videoKey = `${project.video_url}|${render.updated_at || result.output}`;
        if (state.finalVideoKey !== videoKey) {
          state.finalVideoKey = videoKey;
          const videoEl = $("#finalResultVideo");
          videoEl.src = authUrl(`${project.video_url}?v=${Date.now()}`);
          videoEl.load();
        }
        $("#finalResultDuration").textContent = fmtDur(result.duration || video.duration);
        $("#finalDownloadBtn").href = authUrl(`${project.download_url}?v=${Date.now()}`);
        $("#finalDownloadBtn").setAttribute("download", outputs.video || "final_subtitrari.mp4");
        const packageBtn = $("#finalPremierePackageBtn");
        if (packageBtn) {
          packageBtn.href = authUrl(`/api/final/projects/${encodeURIComponent(project.id)}/premiere.zip`);
          packageBtn.setAttribute(
            "download",
            `${String(outputs.label || "final")}_premiere.zip`
          );
        }
        $("#finalOutputPath").textContent = result.output || "";
        const stats = [
          ["DURATĂ", fmtDur(result.duration || video.duration)],
          ["DIMENSIUNE", fmtBytes(result.size_bytes)],
          ["REZOLUȚIE", `${result.width || "?"}×${result.height || "?"}`],
          ["FPS", `${Number(result.fps || 0).toFixed(2)}`],
          ["ARSĂ ÎN", `${Number(result.elapsed_seconds || 0).toFixed(1)}s`],
          ["SURSA", "neatinsă"],
        ];
        $("#finalResultStats").innerHTML = stats
          .map(
            ([label, value]) =>
              `<div class="stat"><div class="stat-label">${escapeHtml(label)}</div><div class="stat-value">${escapeHtml(value)}</div></div>`
          )
          .join("");
      } else {
        setFinalProgress("#finalRenderProgress", "");
        renderError.classList.add("hidden");
        renderResult.classList.add("hidden");
      }
    }
    updateFinalSteps();
  };

  const notifyFinalTransitions = (prev, project) => {
    const cur = finalStatuses(project);
    if (prev.transcript !== cur.transcript) {
      if (cur.transcript === "done") {
        const cues = project.transcript?.stats?.cues || 0;
        toast(
          cues
            ? "Draftul textului e gata. Corectează-l liber sau lipește textul tău și salvează."
            : "Transcrierea s-a terminat, dar nu am găsit vorbire de subtitrat."
        );
      } else if (cur.transcript === "error") {
        toast(project.transcript?.error || "Transcrierea a eșuat.", true);
      }
    }
    if (prev.subtitles !== cur.subtitles) {
      if (cur.subtitles === "done") {
        const cues = project.subtitles?.stats?.cues || 0;
        toast(
          cues
            ? "Subtitrări gata. Verifică previzualizarea și arde-le în MP4."
            : "Nu am găsit cuvinte de subtitrat. Verifică textul sau modelul Whisper.",
          !cues
        );
      } else if (cur.subtitles === "error") {
        toast(project.subtitles?.error || "Generarea subtitrărilor a eșuat.", true);
      }
    }
    if (prev.render !== cur.render) {
      if (cur.render === "done") {
        toast("Video final cu subtitrări gata. Sursa a rămas neatinsă.");
      } else if (cur.render === "error") {
        toast(project.render?.error || "Arderea subtitrărilor a eșuat.", true);
      }
    }
    state.finalPrev = cur;
  };

  const cueRowHtml = (cue, index) => `
    <div class="cue-row" data-cue>
      <input class="cue-time" type="number" min="0" step="0.001" value="${Number(cue.start || 0).toFixed(3)}" data-field="start" aria-label="Început rând ${index + 1}" />
      <span class="cue-arrow" aria-hidden="true">→</span>
      <input class="cue-time" type="number" min="0" step="0.001" value="${Number(cue.end || 0).toFixed(3)}" data-field="end" aria-label="Sfârșit rând ${index + 1}" />
      <input class="cue-text" type="text" value="${escapeHtml(cue.text || "")}" data-field="text" aria-label="Text rând ${index + 1}" />
      <button class="cue-remove" type="button" data-remove title="Șterge rândul" aria-label="Șterge rândul">✕</button>
    </div>`;

  const renderFinalCueEditor = (sub) => {
    const container = $("#finalCueEditor");
    if (!container) return;
    const cues = sub?.cues || [];
    const total = sub?.cues_total ?? cues.length;
    if (!cues.length) {
      container.innerHTML = "";
      return;
    }
    if (total > cues.length) {
      container.innerHTML = `<p class="field-hint">Sunt ${total} rânduri; interfața afișează ${cues.length}. Corectează-le direct în fișierul JSON descărcat.</p>`;
      return;
    }
    container.innerHTML = cues.map(cueRowHtml).join("");
    $("#finalCueAdd").disabled = cues.length >= 200;
  };

  // undefined and null mean the same ("not set"): normalize them, otherwise a
  // stored style with position_y=null would never match the untouched form.
  const styleSignature = (style) =>
    JSON.stringify({
      font: style?.font ?? null,
      font_size: style?.font_size ?? null,
      color: style?.color ?? null,
      highlight: style?.highlight ?? null,
      position: style?.position ?? null,
      position_y: style?.position_y ?? null,
      highlight_mode: style?.highlight_mode ?? null,
      uppercase: Boolean(style?.uppercase),
      max_words: style?.max_words ?? null,
      outline: style?.outline ?? null,
      shadow: style?.shadow ?? null,
    });

  const renderFinalFramePreview = (sub) => {
    const container = $("#finalFramePreview");
    if (!container) return;
    const cues = sub?.cues || [];
    if (!cues.length || !state.final?.id) {
      container.innerHTML = "";
      return;
    }
    const picks = [];
    const step = Math.max(1, Math.floor(cues.length / 4));
    for (let index = 0; index < cues.length && picks.length < 4; index += step) {
      picks.push(cues[index]);
    }
    container.innerHTML = picks
      .map((cue) => {
        const moment = Math.max(0, (Number(cue.start) + Number(cue.end)) / 2);
        const src = authUrl(
          `/api/final/projects/${encodeURIComponent(state.final.id)}/preview.png?t=${moment.toFixed(2)}&v=${Date.now()}`
        );
        return `<figure class="frame-card"><img src="${src}" alt="Cadru la ${fmtDur(moment)}" loading="lazy" /><figcaption>${fmtDur(moment)}</figcaption></figure>`;
      })
      .join("");
  };

  const applyServerSubtitleDefault = async () => {
    try {
      const payload = await api("/api/style");
      const style = payload?.library?.subtitle?.style;
      if (style) applyFinalStyle({ style, settings: {} });
    } catch {
      /* style defaults are optional */
    }
  };

  const saveSubtitleDefault = async () => {
    const status = $("#finalStyleSaved");
    try {
      const style = finalSubtitleStyle();
      const saved = await api("/api/style/subtitle", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ style }),
      });
      if (status) {
        status.textContent = `Stil implicit salvat: ${saved.style.font} ${saved.style.font_size}px · ${saved.style.color} → ${saved.style.highlight}`;
        status.className = "sub-progress is-done";
      }
      toast("Stilul subtitrării a fost salvat ca implicit pentru proiect.");
    } catch (error) {
      if (status) {
        status.textContent = error.message;
        status.className = "sub-progress is-error";
      }
      toast(error.message, true);
    }
  };

  const noteStyleChanged = () => {
    const sub = state.final?.subtitles;
    if (!sub || sub.status !== "done") return;
    let current = null;
    try {
      current = finalSubtitleStyle();
    } catch {
      current = null;
    }
    if (!current) return;
    const changed = styleSignature(current) !== styleSignature(sub.style);
    $("#finalRenderBtn").disabled = changed || Boolean(sub.stale) || !(sub.stats?.cues > 0);
    if (changed) {
      setFinalProgress(
        "#finalRenderProgress",
        "Stilul (font/culori) s-a schimbat după generare. Regenerează subtitrările, apoi arde MP4-ul.",
        "busy"
      );
    }
  };

  const applyStyleToSavedCues = async () => {
    const sub = state.final?.subtitles;
    if (!state.final?.id || !sub?.cues?.length) return;
    try {
      const project = await api(
        `/api/final/projects/${encodeURIComponent(state.final.id)}/subtitles`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            cues: sub.cues.map((cue) => ({
              start: cue.start,
              end: cue.end,
              text: cue.text,
            })),
            style: finalSubtitleStyle(),
          }),
        }
      );
      refreshFinalUI(project);
      toast("Stilul a fost aplicat pe subtitrarea salvată.");
    } catch (error) {
      toast(error.message, true);
    }
  };

  const collectFinalCues = () =>
    $$("#finalCueEditor .cue-row")
      .map((row) => ({
        start: num(row.querySelector('[data-field="start"]').value, 0),
        end: num(row.querySelector('[data-field="end"]').value, 0),
        text: row.querySelector('[data-field="text"]').value.trim(),
      }))
      .filter((cue) => cue.text);

  const saveFinalCues = async () => {
    if (!state.final?.id) return;
    const cues = collectFinalCues();
    if (!cues.length) {
      toast("Adaugă cel puțin un rând cu text.", true);
      return;
    }
    const button = $("#finalCueSave");
    button.disabled = true;
    setFinalProgress("#finalCueStatus", "Salvez corecturile...", "busy");
    try {
      const project = await api(
        `/api/final/projects/${encodeURIComponent(state.final.id)}/subtitles`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ cues }),
        }
      );
      refreshFinalUI(project);
      setFinalProgress("#finalCueStatus", "Salvat. Re-arde MP4-ul pentru versiunea finală.", "done");
      toast("Subtitrările au fost corectate. Re-arde MP4-ul.");
    } catch (error) {
      setFinalProgress("#finalCueStatus", error.message, "error");
    } finally {
      button.disabled = false;
    }
  };

  const startFinalPolling = () => {
    stopFinalPolling();
    const tick = async () => {
      const id = state.final?.id;
      if (!id) return;
      try {
        const project = await api(`/api/final/projects/${encodeURIComponent(id)}`);
        if (!state.final || state.final.id !== project.id) return;
        const prev = state.finalPrev;
        refreshFinalUI(project);
        notifyFinalTransitions(prev, project);
        if (finalJobsRunning(project)) {
          state.finalPollTimer = setTimeout(tick, 1000);
          return;
        }
        stopFinalPolling();
        loadProjects();
      } catch (error) {
        stopFinalPolling();
        toast(error.message, true);
      }
    };
    state.finalPollTimer = setTimeout(tick, 600);
  };

  const createFinalProject = async () => {
    if (state.finalBusy) return;
    const isUpload = state.finalSource === "upload";
    const localPath = $("#finalVideoPath").value.trim();
    if (!isUpload && !localPath) {
      toast("Scrie calea videoului final sau încarcă fișierul.", true);
      return;
    }
    if (isUpload && !state.finalFile) {
      toast("Alege videoul final de încărcat.", true);
      return;
    }
    state.finalBusy = true;
    validateFinalForm();
    setFinalProgress("#finalCreateStatus", isUpload ? "Încarc videoul final..." : "Deschid videoul final...", "busy");
    try {
      let uploadId = null;
      if (isUpload) {
        const limit = (state.defaults?.max_upload_mb || 4096) * 1024 * 1024;
        if (state.finalFile.size > limit) {
          throw new Error(`Videoul depășește limita de ${fmtBytes(limit)}.`);
        }
        if (!state.finalUploadId) {
          const form = new FormData();
          form.append("file", state.finalFile, state.finalFile.name);
          const uploaded = await api("/api/final/uploads", { method: "POST", body: form });
          state.finalUploadId = uploaded.upload_id;
        }
        uploadId = state.finalUploadId;
      }
      const name = $("#finalName").value.trim() || null;
      const project = await postJson("/api/final/projects", {
        video: uploadId ? null : localPath,
        upload_id: uploadId,
        name,
      });
      state.finalTextDirty = false;
      state.finalVideoKey = null;
      state.finalPrev = finalStatuses(project);
      refreshFinalUI(project);
      setFinalProgress("#finalCreateStatus", "✓ Video final pregătit.", "done");
      setFinalStep(2);
      loadProjects();
      toast("Video final pregătit. Pașii următori sunt opționali — poți lipi direct textul corectat.");
    } catch (error) {
      setFinalProgress("#finalCreateStatus", error.message, "error");
      toast(error.message, true);
    } finally {
      state.finalBusy = false;
      validateFinalForm();
    }
  };

  const transcribeFinal = async () => {
    if (!state.final) return;
    if (finalJobsRunning(state.final)) {
      toast("Un job este încă în curs. Așteaptă să se termine.", true);
      return;
    }
    try {
      const prev = finalStatuses(state.final);
      const project = await postJson(`/api/final/projects/${encodeURIComponent(state.final.id)}/transcribe`, {
        model: $("#finalModel").value,
        language: $("#finalLanguage").value,
        vad: $("#finalVad").checked,
      });
      state.finalPrev = prev;
      refreshFinalUI(project);
      startFinalPolling();
    } catch (error) {
      setFinalProgress("#finalTranscribeProgress", error.message, "error");
      toast(error.message, true);
    }
  };

  const saveFinalText = async ({ silent = false } = {}) => {
    if (!state.final) return false;
    const btn = $("#finalSaveTextBtn");
    btn.disabled = true;
    try {
      const project = await api(`/api/final/projects/${encodeURIComponent(state.final.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: $("#finalText").value,
          name: $("#finalName").value.trim() || null,
        }),
      });
      state.finalTextDirty = false;
      const hadSubs = Boolean(project.subtitles);
      refreshFinalUI(project);
      if (!hadSubs) applyFinalStyle(project.subtitles);
      setFinalProgress("#finalTextStatus", "✓ Text salvat.", "done");
      if (!silent) toast("Textul a fost salvat în proiect.");
      return true;
    } catch (error) {
      setFinalProgress("#finalTextStatus", error.message, "error");
      if (!silent) toast(error.message, true);
      return false;
    } finally {
      btn.disabled = false;
    }
  };

  const generateFinalSubtitles = async () => {
    if (!state.final) return;
    if (finalJobsRunning(state.final)) {
      toast("Un job este încă în curs. Așteaptă să se termine.", true);
      return;
    }
    if (
      state.final.subtitles?.edited_at &&
      !window.confirm(
        "Subtitrarea are corecturi manuale. Regenerarea le pierde. Continuă?"
      )
    ) {
      return;
    }
    let style;
    try {
      style = finalSubtitleStyle();
    } catch (error) {
      toast(error.message, true);
      return;
    }
    if (!state.fonts) await loadFonts();
    const chosen = (state.fonts?.fonts || []).find((f) => f.family === style.font);
    const payload = {
      text: $("#finalText").value,
      style,
      model: $("#finalModel").value,
      language: $("#finalLanguage").value,
      vad: $("#finalVad").checked,
      allow_missing_diacritics: Boolean(chosen && chosen.diacritics === false),
    };
    const btn = $("#finalSubsBtn");
    btn.disabled = true;
    try {
      let current = state.final;
      const wantedName = $("#finalName").value.trim() || null;
      if (wantedName && wantedName !== current.name) {
        current = await api(`/api/final/projects/${encodeURIComponent(current.id)}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: wantedName }),
        });
        refreshFinalUI(current);
      }
      const prev = finalStatuses(current);
      const project = await postJson(`/api/final/projects/${encodeURIComponent(current.id)}/subtitles`, payload);
      state.finalTextDirty = false;
      state.finalPrev = prev;
      refreshFinalUI(project);
      startFinalPolling();
    } catch (error) {
      setFinalProgress("#finalSubsProgress", error.message, "error");
      toast(error.message, true);
      btn.disabled = false;
    }
  };

  const renderFinal = async () => {
    if (!state.final) return;
    if (finalJobsRunning(state.final)) {
      toast("Un job este încă în curs. Așteaptă să se termine.", true);
      return;
    }
    const btn = $("#finalRenderBtn");
    btn.disabled = true;
    try {
      const prev = finalStatuses(state.final);
      const project = await postJson(`/api/final/projects/${encodeURIComponent(state.final.id)}/render`, {
        crf: 18,
        preset: "medium",
      });
      state.finalPrev = prev;
      state.finalVideoKey = null;
      refreshFinalUI(project);
      startFinalPolling();
    } catch (error) {
      toast(error.message, true);
      refreshFinalUI(state.final);
    }
  };

  const openFinalProject = async (projectId) => {
    try {
      const project = await api(`/api/final/projects/${encodeURIComponent(projectId)}`);
      stopFinalPolling();
      state.final = project;
      state.finalTextDirty = false;
      state.finalVideoKey = null;
      state.finalPrev = finalStatuses(project);
      await loadFonts();
      state.finalStyleApplied = true;
      setWorkflow("final");
      refreshFinalUI(project);
      applyFinalStyle(project.subtitles);
      const step = project.subtitles?.status === "done" || project.render ? 3 : 2;
      state.finalStep = step;
      updateFinalSteps();
      window.scrollTo({ top: 0, behavior: "smooth" });
      if (finalJobsRunning(project)) startFinalPolling();
    } catch (error) {
      toast(error.message, true);
    }
  };

  const resetFinal = () => {
    stopFinalPolling();
    state.final = null;
    state.finalStep = 1;
    state.finalFile = null;
    state.finalUploadId = null;
    state.finalBusy = false;
    state.finalTextDirty = false;
    state.finalVideoKey = null;
    state.finalStyleApplied = false;
    state.finalPrev = { transcript: null, subtitles: null, render: null };
    $("#finalVideoPath").value = "";
    $("#finalName").value = "";
    $("#finalOutputHint").textContent = "final_subtitrari.mp4";
    $("#finalText").value = "";
    $("#finalVideoInput").value = "";
    $("#finalTextFile").value = "";
    $("#finalUploadMeta").textContent = "sau alege fișierul";
    $("#finalUploadMeta").classList.remove("has-files");
    updateFinalTextMeta();
    setFinalProgress("#finalCreateStatus", "");
    refreshFinalUI(null);
    setWorkflow("final");
    setFinalStep(1, false);
    validateFinalForm();
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const validateFinalForm = () => {
    const btn = $("#finalCreateBtn");
    if (!btn) return;
    if (state.finalBusy) {
      btn.disabled = true;
      return;
    }
    const ready =
      state.finalSource === "local" ? Boolean($("#finalVideoPath").value.trim()) : Boolean(state.finalFile);
    btn.disabled = !ready;
  };

  const finalSetSource = (mode) => {
    state.finalSource = mode === "upload" ? "upload" : "local";
    $("#finalSourceLocal").classList.toggle("hidden", state.finalSource !== "local");
    $("#finalSourceUpload").classList.toggle("hidden", state.finalSource !== "upload");
    $("#finalTabLocal").classList.toggle("is-active", state.finalSource === "local");
    $("#finalTabUpload").classList.toggle("is-active", state.finalSource === "upload");
    $("#finalTabLocal").setAttribute("aria-selected", String(state.finalSource === "local"));
    $("#finalTabUpload").setAttribute("aria-selected", String(state.finalSource === "upload"));
    validateFinalForm();
  };

  const setFinalFile = (fileList) => {
    const file = Array.from(fileList || [])[0];
    if (!file) return;
    if (!VIDEO_EXT.includes(ext(file.name))) {
      toast("Videoul final trebuie să fie un fișier video (MP4, MOV, MKV...).", true);
      return;
    }
    state.finalFile = file;
    state.finalUploadId = null;
    const meta = $("#finalUploadMeta");
    meta.textContent = `${file.name} · ${fmtBytes(file.size)}`;
    meta.classList.add("has-files");
    validateFinalForm();
  };

  /* ── Render ────────────────────────────────────────────────── */

  const renderProject = async () => {
    if (!state.project) return;
    if (["rendering", "queued"].includes(state.project.status)) {
      setStep(3);
      startPolling();
      return;
    }
    try {
      const montage = state.workflow === "montage" || isMontagePlan(state.project);
      const effects = montage ? null : effectsFromForm();
      const started = await postJson(
        `/api/projects/${encodeURIComponent(state.project.id)}/render`,
        { burn_subtitles: false, effects }
      );
      const queued = started?.status === "queued";
      state.project.status = queued ? "queued" : "rendering";
      state.project.result = null;
      const withEffects = Boolean(started?.effects?.length);
      showRenderProgress(
        queued
          ? `În coadă la randare (poziția ${started.position ?? 1})...`
          : montage
          ? "Se pregătește randarea montajului (fără muzică, fără subtitrări)..."
          : withEffects
          ? "Se pregătește randarea cu efecte HyperFrames..."
          : "Se pregătește randarea...",
        queued ? 8 : 12
      );
      setStep(3);
      startPolling();
    } catch (error) {
      toast(error.message, true);
    }
  };

  const showRenderProgress = (text, percent) => {
    $("#renderProgress").classList.remove("hidden");
    $("#renderErrorCard").classList.add("hidden");
    $("#renderResult").classList.add("hidden");
    $("#renderProgressTitle").textContent = "Se randează...";
    $("#renderProgressText").textContent = text || "FFmpeg lucrează.";
    $("#renderProgressBar").style.width = `${Math.min(100, Math.max(6, percent || 10))}%`;
    $("#renderTitle").textContent = state.project?.plan?.project?.name || "Randare";
  };

  const stopPolling = () => {
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
  };

  const startPolling = () => {
    stopPolling();
    const tick = async () => {
      if (!state.project) return;
      try {
        const project = await api(`/api/projects/${encodeURIComponent(state.project.id)}`);
        state.project = project;
        if (project.status === "rendering" || project.status === "queued") {
          const queued = project.status === "queued";
          const progress = project.progress || (queued ? "În coadă la randare..." : "FFmpeg lucrează.");
          const verifying = progress.toLowerCase().includes("verific");
          showRenderProgress(progress, queued ? 8 : verifying ? 86 : 45);
          state.pollTimer = setTimeout(tick, 1200);
          return;
        }
        stopPolling();
        if (project.result?.output) {
          showResult(project);
          loadProjects();
          if (project.status === "error") {
            toast(project.error || "Verificarea a semnalat probleme.", true);
          } else {
            toast("Randare finalizată. Toate verificările au trecut.");
          }
          return;
        }
        showRenderError(project.error || "Randarea s-a oprit fără rezultat.");
        loadProjects();
      } catch (error) {
        stopPolling();
        showRenderError(error.message);
      }
    };
    state.pollTimer = setTimeout(tick, 700);
  };

  const showRenderError = (message) => {
    $("#renderProgress").classList.add("hidden");
    $("#renderResult").classList.add("hidden");
    $("#renderErrorCard").classList.remove("hidden");
    $("#renderErrorText").textContent = message;
  };

  const showResult = (project) => {
    const result = project.result || {};
    const report = result.report || {};
    const measured = report.measured || {};
    const plan = project.plan || {};
    const timeline = plan.timeline || {};
    const diag = plan.diagnostics || {};

    $("#renderProgress").classList.add("hidden");
    $("#renderErrorCard").classList.add("hidden");
    $("#renderResult").classList.remove("hidden");

    const montage = isMontagePlan(project);
    $("#renderTitle").textContent = plan.project?.name || "Randare finalizată";
    const burned = Boolean(result.subtitles);
    $("#renderSubtitle").textContent = report.ok
      ? montage
        ? `MP4 verificat: montaj din filmarea sursă, ${diag.audio_source === "silent" || plan.audio?.source === "silent" ? "fără pistă audio" : "cu sunetul original"}, durată exactă.`
        : `MP4 verificat: tăieturi pe ritm, audio normalizat, durată exactă${burned ? ", subtitrări arse în imagine" : ""}.`
      : "MP4 generat, dar verificarea a semnalat problemele de mai jos.";

    const video = $("#resultVideo");
    video.src = authUrl(`${project.video_url}?v=${Date.now()}`);
    video.load();
    $("#videoDuration").textContent = fmtDur(timeline.duration);
    $("#premiereBtn").classList.toggle("hidden", montage);

    const activeFx = result.effects?.active || project.effects?.active || [];
    const stats = montage
      ? [
          ["DURATĂ", fmtDur(timeline.duration)],
          ["SEGMENTE", String(diag.segments ?? (plan.segments || []).length)],
          ["STRATEGIE", montageModeText(diag.used_cut_mode || timeline.cut_mode || "highlights")],
          [
            "AUDIO",
            diag.audio_source === "silent" || plan.audio?.source === "silent"
              ? "fără audio"
              : "sursa originală",
          ],
          ["MĂRIME", fmtBytes(result.size_bytes)],
          ["RANDARE", `${Number(result.elapsed_seconds || 0).toFixed(1)}s`],
        ]
      : [
          ["DURATĂ", fmtDur(timeline.duration)],
          ["VOLUM", measured.loudness_lufs != null ? `${Number(measured.loudness_lufs).toFixed(1)} LUFS` : "—"],
          ["TĂIETURI PE RITM", `${diag.cuts_on_beat ?? 0}/${diag.cuts ?? 0}`],
          ["EFECTE", activeFx.length ? activeFx.join(", ") : "fără"],
          ["MĂRIME", fmtBytes(result.size_bytes)],
          ["RANDARE", `${Number(result.elapsed_seconds || 0).toFixed(1)}s`],
          ["BPM", diag.bpm ? diag.bpm.toFixed(1) : "—"],
        ];
    $("#resultStats").innerHTML = stats
      .map(
        ([label, value]) => `
        <div class="stat">
          <div class="stat-label">${escapeHtml(label)}</div>
          <div class="stat-value">${escapeHtml(value)}</div>
        </div>`
      )
      .join("");

    $("#downloadBtn").href = authUrl(project.download_url) || "#";
    $("#downloadBtn").setAttribute("download", `${plan.project?.slug || "framaflux"}.mp4`);
    $("#outputPath").textContent = result.output || "";

    const checks = report.checks || [];
    const badge = $("#verifyBadge");
    badge.textContent = report.ok ? "TRECUT" : "EȘUAT";
    badge.classList.toggle("ok", Boolean(report.ok));
    badge.classList.toggle("fail", !report.ok);
    $("#verifyChecks").innerHTML = checks
      .map(
        (check) => `
        <div class="verify-check ${check.ok ? "ok" : "fail"}">
          <span class="check-mark">${check.ok ? "✓" : "✗"}</span>
          <span class="check-name">${escapeHtml(check.name)}</span>
          <span class="check-detail">${escapeHtml(check.detail)}</span>
        </div>`
      )
      .join("");

    const failed = checks.filter((check) => !check.ok).length;
    $("#verifySummary").textContent = report.ok
      ? `${checks.length}/${checks.length} verificări trecute · ${fmtDur(measured.duration)} · ${measured.width}×${measured.height} · ${Number(measured.fps || 0).toFixed(2)} fps`
      : `${failed} din ${checks.length} verificări au eșuat. Vezi detaliile de mai sus.`;
  };

  /* ── Open an existing project ──────────────────────────────── */

  const openProject = async (projectId) => {
    try {
      const project = await api(`/api/projects/${encodeURIComponent(projectId)}`);
      state.project = project;
      const montage = isMontagePlan(project);
      const targetWorkflow = montage ? "montage" : "edit";
      if (state.workflow !== targetWorkflow) {
        state.workflow = targetWorkflow;
        updateWorkflowChrome();
      }
      if (["rendering", "queued"].includes(project.status)) {
        showRenderProgress(project.progress || "Randarea continuă...", 40);
        setStep(3);
        startPolling();
        return;
      }
      if (project.result?.output) {
        showResult(project);
        setStep(3);
        return;
      }
      if (project.plan) {
        showProject(project);
        return;
      }
      toast(project.error || "Proiectul nu are încă un plan.", true);
    } catch (error) {
      toast(error.message, true);
    }
  };

  const downloadReport = async () => {
    if (!state.project?.id) return;
    try {
      const project = await api(`/api/projects/${encodeURIComponent(state.project.id)}`);
      state.project = project;
      if (!project.report_url || !project.plan) {
        toast("Planul nu este încă generat.", true);
        return;
      }
      const link = document.createElement("a");
      link.href = authUrl(`${project.report_url}?v=${Date.now()}`);
      link.download = `${project.plan?.project?.slug || "framaflux"}_raport.md`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      toast(
        isMontagePlan(project)
          ? "Raportul montajului (Markdown) descărcat: segmente, pauze tăiate, motive și pașii următori."
          : "Raportul planului (Markdown) descărcat: segmente, tăieturi pe ritm, motive și pașii următori."
      );
    } catch (error) {
      toast(error.message, true);
    }
  };

  const downloadPremiere = async () => {
    if (!state.project?.id) return;
    try {
      const project = await api(`/api/projects/${encodeURIComponent(state.project.id)}`);
      state.project = project;
      if (!project.premiere_url || !project.plan) {
        toast("Planul nu este încă generat.", true);
        return;
      }
      const link = document.createElement("a");
      link.href = authUrl(`${project.premiere_url}?v=${Date.now()}`);
      link.download = `${project.plan?.project?.slug || "framaflux"}.xml`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      toast(
        "Timeline Premiere (XML) descărcat: piesa pe A1, sunetul clipurilor pe A2 (pe mute). Importă-l cu File → Import (Ctrl+I)."
      );
    } catch (error) {
      toast(error.message, true);
    }
  };

  const togglePin = async (id, kind, pinned) => {
    try {
      await api(`/api/${kind === "final" ? "final/" : ""}projects/${encodeURIComponent(id)}/pin`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pinned }),
      });
      toast(pinned ? "Proiect fixat sus." : "Proiect scos din fixate.");
      loadProjects();
    } catch (error) {
      toast(error.message, true);
    }
  };

  const deleteRecent = async (id, kind) => {
    const isFinal = kind === "final";
    const label = isFinal ? "proiectul „video final”" : "proiectul";
    if (!window.confirm(`Ștergi ${label} și fișierele lui generate? Originalele nu sunt atinse.`)) return;
    try {
      await api(`/api/${isFinal ? "final/" : ""}projects/${encodeURIComponent(id)}`, {
        method: "DELETE",
      });
      if (isFinal && state.final?.id === id) resetFinal();
      if (!isFinal && state.project?.id === id) resetToSource();
      toast("Proiect șters.");
      loadProjects();
    } catch (error) {
      toast(error.message, true);
    }
  };

  const resetToSource = () => {
    stopPolling();
    state.project = null;
    state.uploadId = null;
    setStatus("");
    setMontageStatus("");
    setStep(1);
  };

  /* ── Wiring ────────────────────────────────────────────────── */

  const wire = () => {
    $("#tabLocal").addEventListener("click", () => setMode("local"));
    $("#tabUpload").addEventListener("click", () => setMode("upload"));
    ["#folderPath", "#musicPath"].forEach((selector) => {
      $(selector).addEventListener("input", validateForm);
    });
    $("#createBtn").addEventListener("click", createProject);
    $("#manualClips").addEventListener("change", () => {
      $("#manualClipsBox").classList.toggle("hidden", !$("#manualClips").checked);
      if ($("#manualClips").checked) renderClipPick();
    });
    $("#loadFolderVideos").addEventListener("click", loadFolderVideos);
    $("#manualClipsBox").addEventListener("click", (event) => {
      const add = event.target.closest("[data-add-clip]");
      if (add) {
        const name = add.dataset.addClip;
        state.clipPick.selected.push(name);
        state.clipPick.available = state.clipPick.available.filter((item) => item !== name);
        renderClipPick();
        return;
      }
      const remove = event.target.closest("[data-remove-clip]");
      if (remove) {
        const name = remove.dataset.removeClip;
        state.clipPick.selected = state.clipPick.selected.filter((item) => item !== name);
        state.clipPick.available.push(name);
        renderClipPick();
        return;
      }
      const move = event.target.closest("[data-move-clip]");
      if (move) {
        const items = state.clipPick.selected;
        const index = items.indexOf(move.dataset.moveClip);
        const next = index + Number(move.dataset.dir);
        if (index >= 0 && next >= 0 && next < items.length) {
          [items[index], items[next]] = [items[next], items[index]];
          renderClipPick();
        }
      }
    });
    $("#renderBtn").addEventListener("click", renderProject);
    $("#retryRenderBtn").addEventListener("click", renderProject);
    $("#replanBtn").addEventListener("click", replan);
    $("#montageReplanBtn").addEventListener("click", montageReplan);
    $("#fxEnabled")?.addEventListener("change", updateRenderButton);
    $("#fxTransition")?.addEventListener("change", () => {
      if ($("#fxTransition").checked && $("#fxEnabled")) $("#fxEnabled").checked = true;
      updateRenderButton();
    });
    bindPositionSlider("#finalPosition", "#finalPositionY", "#finalPositionYValue", "finalPositionYDirty");
    $("#backToSourceBtn").addEventListener("click", resetToSource);
    $("#backToPlanBtn").addEventListener("click", () => {
      if (state.project?.plan) showProject(state.project);
    });
    $("#newProjectBtn").addEventListener("click", resetToSource);
    $("#refreshProjectsBtn").addEventListener("click", loadProjects);
    $("#refreshBtn").addEventListener("click", () => connect());
    $("#enginePill").addEventListener("click", () => connect());
    $("#connectBtn").addEventListener("click", async () => {
      state.api = $("#apiInput").value.trim().replace(/\/+$/, "");
      localStorage.setItem(API_KEY, state.api);
      await connect();
    });
    $("#retryBtn").addEventListener("click", () => connect());
    $("#authTabLogin").addEventListener("click", () => setAuthMode("login"));
    $("#authTabRegister").addEventListener("click", () => setAuthMode("register"));
    $("#authSubmit").addEventListener("click", submitAuth);
    ["#authEmail", "#authPassword", "#authName"].forEach((selector) => {
      $(selector).addEventListener("keydown", (event) => {
        if (event.key === "Enter") submitAuth();
      });
    });
    $("#userChip").addEventListener("click", logout);
    $("#premiereBtn").addEventListener("click", downloadPremiere);
    $("#planPremiereBtn").addEventListener("click", downloadPremiere);
    $("#planReportBtn").addEventListener("click", downloadReport);
    $("#downloadBtn").addEventListener("click", async (event) => {
      if (!state.project?.id) return;
      event.preventDefault();
      try {
        const project = await api(`/api/projects/${encodeURIComponent(state.project.id)}`);
        state.project = project;
        if (project.status === "rendering" || project.status === "queued") {
          toast(
            project.status === "queued"
              ? "Randarea este în coadă. Descărcarea se activează după verificare."
              : "Randarea este în curs. Descărcarea se activează după verificare.",
            true
          );
          showRenderProgress(project.progress || "Randarea continuă...", 45);
          setStep(3);
          startPolling();
          return;
        }
        if (!project.download_url) {
          toast("Videoclipul nu este încă disponibil.", true);
          return;
        }
        const link = document.createElement("a");
        link.href = authUrl(`${project.download_url}?v=${Date.now()}`);
        link.download = `${project.plan?.project?.slug || "framaflux"}.mp4`;
        document.body.appendChild(link);
        link.click();
        link.remove();
      } catch (error) {
        toast(error.message, true);
      }
    });
    $("#copyPlanPathBtn").addEventListener("click", async () => {
      if (!state.project) return;
      const plan = state.project.plan || {};
      try {
        await navigator.clipboard.writeText(JSON.stringify(plan, null, 2));
        toast("Planul JSON a fost copiat în clipboard.");
      } catch {
        toast("Nu pot accesa clipboard-ul.", true);
      }
    });
    $("#recentProjects").addEventListener("click", (event) => {
      const pin = event.target.closest("[data-pin]");
      if (pin) {
        togglePin(pin.dataset.pin, pin.dataset.kind, pin.dataset.pinned !== "true");
        return;
      }
      const remove = event.target.closest("[data-delete]");
      if (remove) {
        deleteRecent(remove.dataset.delete, remove.dataset.kind);
        return;
      }
      const button = event.target.closest("[data-project]");
      if (!button) return;
      if (button.dataset.kind === "final") openFinalProject(button.dataset.project);
      else openProject(button.dataset.project);
    });
    ["#editSteps", "#montageSteps"].forEach((root) => {
      $$(`${root} .step-link`).forEach((link) => {
        link.addEventListener("click", () => {
          if (link.classList.contains("is-disabled")) return;
          const step = Number(link.dataset.step);
          if (step === 1) setStep(1);
          if (step === 2 && state.project?.plan) showProject(state.project);
          if (step === 3) {
            if (state.project?.result?.output) showResult(state.project);
            else if (["rendering", "queued"].includes(state.project?.status)) startPolling();
            setStep(3);
          }
        });
      });
    });

    /* Workflow menu */
    $("#modeEdit").addEventListener("click", () => setWorkflow("edit"));
    $("#modeMontage").addEventListener("click", () => setWorkflow("montage"));
    $("#modeFinal").addEventListener("click", () => setWorkflow("final"));

    /* Montaj workflow (one long recording, no music) */
    $("#montageTabLocal").addEventListener("click", () => setMontageSource("local"));
    $("#montageTabUpload").addEventListener("click", () => setMontageSource("upload"));
    $("#montageVideoPath").addEventListener("input", validateMontageForm);
    wireDropzone($("#montageDrop"), setMontageFile);
    $("#montageCreateBtn").addEventListener("click", createMontageProject);
    $("#finalTabLocal").addEventListener("click", () => finalSetSource("local"));
    $("#finalTabUpload").addEventListener("click", () => finalSetSource("upload"));
    $("#finalVideoPath").addEventListener("input", validateFinalForm);
    wireDropzone($("#finalVideoDrop"), setFinalFile);
    $("#finalCreateBtn").addEventListener("click", createFinalProject);
    $("#finalTranscribeBtn").addEventListener("click", transcribeFinal);
    $("#finalSaveTextBtn").addEventListener("click", () => saveFinalText());
    $("#finalText").addEventListener("input", () => {
      state.finalTextDirty = true;
      updateFinalTextMeta();
      setFinalProgress("#finalTextStatus", "● modificări nesalvate — apasă Salvează textul.", "busy");
    });
    $("#finalLoadTextBtn").addEventListener("click", () => $("#finalTextFile").click());
    $("#finalTextFile").addEventListener("change", async () => {
      const input = $("#finalTextFile");
      const file = input.files && input.files[0];
      if (!file) return;
      try {
        const raw = await file.text();
        $("#finalText").value = raw.replace(/\r\n?/g, "\n").replace(/^\ufeff/, "");
        state.finalTextDirty = true;
        updateFinalTextMeta();
        setFinalProgress("#finalTextStatus", `Fișier încărcat: ${file.name}. Apasă Salvează textul.`, "busy");
      } catch {
        toast("Nu pot citi fișierul text.", true);
      } finally {
        input.value = "";
      }
    });
    $("#finalShowAll").addEventListener("change", () => populateFinalFontSelect($("#finalFont").value));
    $("#finalFont").addEventListener("change", () => populateFinalFontSelect($("#finalFont").value));
    ["#finalSize", "#finalCase"].forEach((selector) => {
      $(selector).addEventListener("input", syncFinalStylePreview);
      $(selector).addEventListener("change", syncFinalStylePreview);
    });
    wireColorPair("#finalColor", "#finalColorHex", syncFinalStylePreview);
    wireColorPair("#finalHighlight", "#finalHighlightHex", syncFinalStylePreview);
    $("#finalSubsBtn").addEventListener("click", generateFinalSubtitles);
    [
      "#finalFont",
      "#finalSize",
      "#finalColorHex",
      "#finalHighlightHex",
      "#finalMode",
      "#finalPosition",
      "#finalCase",
      "#finalMaxWords",
      "#finalOutline",
      "#finalShadow",
    ].forEach((selector) => {
      $(selector)?.addEventListener("change", noteStyleChanged);
    });
    $("#finalRenderBtn").addEventListener("click", renderFinal);
    $("#finalCueSave").addEventListener("click", saveFinalCues);
    $("#finalRegroupBtn").addEventListener("click", async () => {
      if (!state.final?.id) return;
      try {
        const project = await api(
          `/api/final/projects/${encodeURIComponent(state.final.id)}/subtitles/regroup`,
          { method: "POST" }
        );
        refreshFinalUI(project);
        toast("Subtitrarea a fost reîmpărțită pe propoziții, cu timpii păstrați.");
      } catch (error) {
        toast(error.message, true);
      }
    });
    $("#finalSaveStyleBtn").addEventListener("click", saveSubtitleDefault);
    $("#finalApplyStyleBtn").addEventListener("click", applyStyleToSavedCues);
    // Clicking the add button moves the focus to it, so remember the row the
    // user was working in (focusin) and insert next to that one.
    let lastCueRow = null;
    $("#finalCueEditor").addEventListener("focusin", (event) => {
      const row = event.target.closest(".cue-row");
      if (row) lastCueRow = row;
    });
    $("#finalCueAdd").addEventListener("click", () => {
      const container = $("#finalCueEditor");
      const rows = $$("#finalCueEditor .cue-row");
      const focused = lastCueRow?.isConnected ? lastCueRow : null;
      const anchor = focused || rows[rows.length - 1] || null;
      const start = anchor ? num(anchor.querySelector('[data-field="end"]').value, 0) : 0;
      const html = cueRowHtml({ start, end: start + 2, text: "" }, rows.length);
      if (anchor) anchor.insertAdjacentHTML("afterend", html);
      else container.insertAdjacentHTML("beforeend", html);
      const inserted = anchor
        ? anchor.nextElementSibling
        : container.querySelector(".cue-row:last-of-type");
      inserted?.querySelector('[data-field="text"]')?.focus();
    });
    $("#finalCueEditor").addEventListener("click", (event) => {
      const button = event.target.closest("[data-remove]");
      if (button) button.closest(".cue-row").remove();
    });
    $("#finalResetBtn").addEventListener("click", resetFinal);
    $$("#finalSteps .final-step").forEach((link) => {
      link.addEventListener("click", () => {
        if (link.classList.contains("is-disabled")) return;
        setFinalStep(Number(link.dataset.finalStep));
      });
    });

    wireDropzone($("#clipsDrop"), addClips);
    wireDropzone($("#musicDrop"), setMusic);
    $("#pickFolderBtn").addEventListener("click", (event) => {
      event.stopPropagation();
      $("#clipsFolderInput").click();
    });
    $("#clipsInput").addEventListener("change", () => addClips($("#clipsInput").files));
    $("#clipsFolderInput").addEventListener("change", () => addClips($("#clipsFolderInput").files));
    $("#musicInput").addEventListener("change", () => setMusic($("#musicInput").files));

    ["input", "change"].forEach((type) => {
      document.addEventListener(type, (event) => {
        if (event.target.closest?.(FORM_SCOPES.join(", "))) {
          saveFormState();
        }
      });
    });

    document.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        if (!$("#panelSource").classList.contains("hidden")) createProject();
        else if (!$("#panelMontage").classList.contains("hidden")) createMontageProject();
        else if (!$("#panelPlan").classList.contains("hidden")) renderProject();
        else if (
          !$("#panelFinal").classList.contains("hidden") &&
          state.final &&
          document.activeElement?.tagName !== "TEXTAREA"
        ) {
          generateFinalSubtitles();
        }
      }
    });
  };

  const boot = async () => {
    wire();
    const saved = localStorage.getItem(API_KEY);
    const sameOrigin = location.protocol === "http:" || location.protocol === "https:";
    state.api = saved !== null ? saved : sameOrigin ? "" : "http://127.0.0.1:8765";
    if (!sameOrigin) $("#apiInput").value = state.api;
    setMode("local");
    setMontageSource("local");
    finalSetSource("local");
    refreshFinalUI(null);
    updateFinalTextMeta();
    setWorkflow("edit");
    restoreFormState();
    await connect({ quiet: true });
    // The project's remembered subtitle style fills the form; the user's own
    // last edits (localStorage) then win over it.
    await applyServerSubtitleDefault();
    // Selects filled by the server (format, fonts) only exist now: apply again.
    restoreFormState();
    if (state.fonts) {
      populateFinalFontSelect($("#finalFont").value);
    }
    // Restored values are set programmatically (no input event): re-check the
    // forms so the buttons enable without retyping anything.
    validateForm();
    validateMontageForm();
    validateFinalForm();
    syncFinalStylePreview();
  };

  boot();
})();
