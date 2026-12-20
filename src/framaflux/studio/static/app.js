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

  const state = {
    api: "",
    health: null,
    defaults: null,
    mode: "local",
    project: null,
    clips: [],
    music: null,
    uploadId: null,
    pollTimer: null,
    busy: false,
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

  class ApiError extends Error {
    constructor(message, status) {
      super(message);
      this.status = status;
    }
  }

  const api = async (path, options = {}) => {
    let response;
    try {
      response = await fetch(apiUrl(path), options);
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

  const connect = async ({ quiet = false } = {}) => {
    setEngine("checking", "Se conectează...");
    try {
      const health = await api("/api/health");
      state.health = health;
      state.mode = health.mode || "local";
      setEngine("online", state.mode === "cloud" ? "Cloud · online" : "Motor local · online");
      showDisconnected(false);
      $("#footerMode").textContent =
        state.mode === "cloud" ? "FramaFlux Cloud · randare pe server" : "Local-first · fără cloud";
      await loadDefaults();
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
        select.innerHTML = payload.formats
          .map((f) => `<option value="${escapeHtml(f.id)}">${escapeHtml(f.label)}</option>`)
          .join("");
        select.value = payload.formats[0].id;
      }
    } catch {
      /* defaults are cosmetic; the server validates every request anyway */
    }
  };

  const loadProjects = async () => {
    const container = $("#recentProjects");
    try {
      const payload = await api("/api/projects");
      const projects = payload?.projects || [];
      if (!projects.length) {
        container.innerHTML = '<p class="rail-empty">Niciun proiect încă.</p>';
        return;
      }
      container.innerHTML = projects
        .map((project) => {
          const stateLabel = {
            ready: "plan gata",
            rendering: "se randează",
            done: "finalizat",
            error: "eroare",
          }[project.status] || project.status || "";
          const meta = [fmtDate(project.created_at), project.duration ? fmtDur(project.duration) : ""]
            .filter(Boolean)
            .join(" · ");
          return `
            <button class="recent-item" type="button" data-project="${escapeHtml(project.id)}">
              <strong>${escapeHtml(project.name || "Proiect")}</strong>
              <small>${escapeHtml(meta)} <span class="recent-state">· ${escapeHtml(stateLabel)}</span></small>
            </button>`;
        })
        .join("");
    } catch {
      container.innerHTML = '<p class="rail-empty">Nu pot citi proiectele.</p>';
    }
  };

  /* ── Steps ─────────────────────────────────────────────────── */

  const setStep = (step) => {
    const project = state.project;
    const hasPlan = Boolean(project?.plan);
    const hasResult = Boolean(project?.result?.output);
    const rendering = project?.status === "rendering";

    $$(".step-link").forEach((link) => {
      const n = Number(link.dataset.step);
      link.classList.toggle("is-active", n === step);
      link.classList.toggle("is-disabled", n === 2 ? !hasPlan : n === 3 ? !(hasPlan || hasResult || rendering) : false);
      link.classList.toggle("is-done", n === 2 ? hasPlan && step !== 2 : n === 3 ? hasResult && step !== 3 : false);
    });

    $("#panelSource").classList.toggle("hidden", step !== 1);
    $("#panelPlan").classList.toggle("hidden", step !== 2);
    $("#panelRender").classList.toggle("hidden", step !== 3);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  /* ── Source form ───────────────────────────────────────────── */

  const setMode = (mode) => {
    state.mode = mode === "upload" ? "upload" : "local";
    $("#sourceLocal").classList.toggle("hidden", state.mode !== "local");
    $("#sourceUpload").classList.toggle("hidden", state.mode !== "upload");
    $$(".seg-btn").forEach((btn) => {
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
      target_duration: num($("#targetDuration").value, 60),
      cut_mode: cut.cut_mode,
      cut_every_beats: cut.cut_every_beats,
      order: $("#clipOrder").value,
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

  /* ── Plan view ─────────────────────────────────────────────── */

  const showProject = (project) => {
    state.project = project;
    const plan = project.plan || {};
    const timeline = plan.timeline || {};
    const diag = plan.diagnostics || {};
    const info = plan.project || {};
    const name = info.name || "Proiect FramaFlux";

    $("#planTitle").textContent = name;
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
    $("#planSubtitle").textContent = subtitle;

    const spacingValue =
      diag.cut_spacing_min != null && mode === "music"
        ? `${diag.cut_spacing_min}–${diag.cut_spacing_max} bătăi`
        : `${timeline.cut_every_beats ?? 2} bătăi`;
    const stats = [
      ["DURATĂ", fmtDur(timeline.duration), "is-gold"],
      ["BPM", diag.bpm ? diag.bpm.toFixed(1) : "—", ""],
      ["SEGMENTE", String(diag.segments ?? "—"), ""],
      ["TĂIETURI PE RITM", `${diag.cuts_on_beat ?? 0}/${diag.cuts ?? 0}`, "is-gold"],
      ["RITM", spacingValue, ""],
      ["INTERES CADRE", diag.average_interest != null ? `${Math.round(diag.average_interest * 100)}%` : "—", ""],
      ["ORDINE", diag.order_used === "chronological" ? "Cronologică" : "Folder", ""],
      ["CLIPURI UNICE", `${diag.unique_clips_used ?? 0}/${plan.clips?.count ?? "—"}`, ""],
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

    const warnings = diag.warnings || [];
    const warningsEl = $("#planWarnings");
    warningsEl.classList.toggle("hidden", !warnings.length);
    warningsEl.innerHTML = warnings.length
      ? `<strong>Atenție</strong><ul>${warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul>`
      : "";

    const rows = (plan.segments || []).map((segment) => {
      const beat = segment.cut_beat_time;
      const interest =
        segment.source_interest != null
          ? ` · interes cadru ${Math.round(Number(segment.source_interest) * 100)}%`
          : "";
      const reason = segment.cut_reason || "bătaie";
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
    const rhythm =
      diag.cut_spacing_min != null && mode === "music"
        ? `ritm ${diag.cut_spacing_min}–${diag.cut_spacing_max} bătăi · `
        : "";
    $("#planSummary").textContent =
      `${fmtDur(timeline.duration)} · ${diag.bpm ? diag.bpm.toFixed(1) : "—"} BPM · ` +
      `${diag.cuts_on_beat ?? 0}/${diag.cuts ?? 0} tăieturi pe ritm · ${rhythm}` +
      `${diag.repeated_uses || 0} refolosiri`;

    const settings = project.settings || {};
    $("#replanTarget").value = settings.target_duration ?? 60;
    setCutChoice($("#replanCut"), settings);
    $("#replanOrder").value = settings.order || "chronological";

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

  /* ── Render ────────────────────────────────────────────────── */

  const renderProject = async () => {
    if (!state.project) return;
    if (state.project.status === "rendering") {
      setStep(3);
      startPolling();
      return;
    }
    try {
      await postJson(`/api/projects/${encodeURIComponent(state.project.id)}/render`);
      state.project.status = "rendering";
      state.project.result = null;
      showRenderProgress("Se pregătește randarea...", 12);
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
        if (project.status === "rendering") {
          const progress = project.progress || "FFmpeg lucrează.";
          const verifying = progress.toLowerCase().includes("verific");
          showRenderProgress(progress, verifying ? 86 : 45);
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

    $("#renderTitle").textContent = plan.project?.name || "Randare finalizată";
    $("#renderSubtitle").textContent = report.ok
      ? "MP4 verificat: tăieturi pe ritm, audio normalizat, durată exactă."
      : "MP4 generat, dar verificarea a semnalat problemele de mai jos.";

    const video = $("#resultVideo");
    video.src = `${project.video_url}?v=${Date.now()}`;
    video.load();
    $("#videoDuration").textContent = fmtDur(timeline.duration);

    const stats = [
      ["DURATĂ", fmtDur(timeline.duration)],
      ["VOLUM", measured.loudness_lufs != null ? `${Number(measured.loudness_lufs).toFixed(1)} LUFS` : "—"],
      ["TĂIETURI PE RITM", `${diag.cuts_on_beat ?? 0}/${diag.cuts ?? 0}`],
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

    $("#downloadBtn").href = project.download_url || "#";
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
      if (project.status === "rendering") {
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
      link.href = `${project.report_url}?v=${Date.now()}`;
      link.download = `${project.plan?.project?.slug || "framaflux"}_raport.md`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      toast("Raportul planului (Markdown) descărcat: segmente, tăieturi pe ritm, motive și pașii următori.");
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
      link.href = `${project.premiere_url}?v=${Date.now()}`;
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

  const resetToSource = () => {
    stopPolling();
    state.project = null;
    state.uploadId = null;
    setStatus("");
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
    $("#renderBtn").addEventListener("click", renderProject);
    $("#retryRenderBtn").addEventListener("click", renderProject);
    $("#replanBtn").addEventListener("click", replan);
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
    $("#premiereBtn").addEventListener("click", downloadPremiere);
    $("#planPremiereBtn").addEventListener("click", downloadPremiere);
    $("#planReportBtn").addEventListener("click", downloadReport);
    $("#downloadBtn").addEventListener("click", async (event) => {
      if (!state.project?.id) return;
      event.preventDefault();
      try {
        const project = await api(`/api/projects/${encodeURIComponent(state.project.id)}`);
        state.project = project;
        if (project.status === "rendering") {
          toast("Randarea este în curs. Descărcarea se activează după verificare.", true);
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
        link.href = `${project.download_url}?v=${Date.now()}`;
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
      const button = event.target.closest("[data-project]");
      if (button) openProject(button.dataset.project);
    });
    $$(".step-link").forEach((link) => {
      link.addEventListener("click", () => {
        if (link.classList.contains("is-disabled")) return;
        const step = Number(link.dataset.step);
        if (step === 1) setStep(1);
        if (step === 2 && state.project?.plan) showProject(state.project);
        if (step === 3) {
          if (state.project?.result?.output) showResult(state.project);
          else if (state.project?.status === "rendering") startPolling();
          setStep(3);
        }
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

    document.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        if (!$("#panelSource").classList.contains("hidden")) createProject();
        else if (!$("#panelPlan").classList.contains("hidden")) renderProject();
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
    await connect({ quiet: true });
  };

  boot();
})();
