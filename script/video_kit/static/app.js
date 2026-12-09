"use strict";

// --- Utilidades -------------------------------------------------------------
const $ = (selector) => document.querySelector(selector);

/** Crea elementos sin innerHTML: los títulos vienen de internet. */
function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

function formatBytes(bytes) {
  if (!bytes) return "—";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit++; }
  return `${value.toFixed(unit < 2 ? 0 : 1)} ${units[unit]}`;
}

function formatDuration(seconds) {
  if (!seconds) return "";
  const s = Math.round(seconds);
  const hh = Math.floor(s / 3600);
  const mm = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return hh ? `${hh}:${String(mm).padStart(2, "0")}:${ss}` : `${mm}:${ss}`;
}

function formatTime(iso) {
  return iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
}

async function api(path, options = {}) {
  const init = { ...options, headers: { ...(options.headers || {}) } };
  if (options.json !== undefined) {
    init.method = init.method || "POST";
    init.body = JSON.stringify(options.json);
    init.headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, init);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

function badge(text, tone) {
  return h("span", { class: `badge ${tone}` }, text);
}

const fileUrl = (name, inline = false) => `/files/${encodeURIComponent(name)}${inline ? "?inline=1" : ""}`;
const isPlayable = (name) => /\.(mp4|m4a|webm|mp3|mov)$/i.test(name);

// --- Estado del motor ---------------------------------------------------------
async function loadHealth() {
  const list = $("#health");
  try {
    const health = await api("/api/health");
    const items = [
      ["yt-dlp", health.yt_dlp, health.yt_dlp ? `yt-dlp ${health.yt_dlp}` : "yt-dlp no instalado"],
      ["ffmpeg", health.ffmpeg && health.ffprobe, "ffmpeg"],
      ["js", !!health.js_runtime, health.js_runtime ? `${health.js_runtime} (YouTube)` : "sin Node/Deno"],
    ];
    list.replaceChildren(...items.map(([key, ok, label]) =>
      h("li", { class: ok ? "ok" : "bad", title: ok ? "Listo" : "Falta: revisa el README" }, ok ? "✓ " : "✗ ", label)));
    $("#downloads-dir").textContent = health.downloads_dir;
  } catch {
    list.replaceChildren(h("li", { class: "bad" }, "✗ motor no responde"));
  }
}

// --- Análisis -----------------------------------------------------------------
const result = $("#result");
let analyzeToken = 0;

async function analyze(url) {
  url = url.trim();
  if (!url) return;
  const token = ++analyzeToken;
  result.hidden = false;
  result.replaceChildren(h("div", { class: "analyzing" }, h("span", { class: "spinner" }), "Analizando…"));
  try {
    const info = await api("/api/analyze", { json: { url } });
    if (token !== analyzeToken) return;
    renderResult(info);
  } catch (error) {
    if (token !== analyzeToken) return;
    result.replaceChildren(statusLine(false, error.message));
  }
}

function statusLine(ok, reason) {
  return h("div", { class: "status-line" },
    ok ? badge("✓ Se puede descargar", "ok") : badge("✗ No se puede descargar", "bad"),
    reason ? h("span", { class: "reason" }, reason) : null);
}

function renderResult(info) {
  if (info.provider === "drive") return renderDrive(info);
  resetDrive();
  if (info.kind === "playlist") return renderPlaylist(info);

  const children = [];
  if (!info.ok && !info.title) {
    children.push(statusLine(false, info.reason));
    if (info.drive_help) {
      children.push(h("p", {}, h("button", { class: "link", onclick: () => { $("#drive-help").open = true; $("#drive-help").scrollIntoView({ behavior: "smooth" }); } }, "Ver los pasos para Drive")));
    }
    return result.replaceChildren(...children);
  }

  const meta = [info.site, info.uploader, formatDuration(info.duration), info.max_height ? `hasta ${info.max_height}p` : ""]
    .filter(Boolean).join(" · ");
  const options = Object.entries(info.options || {});
  let selected = options.length ? options[0][0] : "";

  const optionNodes = options.map(([value, label], index) =>
    h("label", { class: "option" },
      h("input", { type: "radio", name: "option", value, checked: index === 0, onchange: () => { selected = value; } }),
      label));

  const hint = info.has_h264 === false && info.options?.video
    ? h("p", { class: "muted small" }, "Este video no ofrece H.264: la opción compatible usará el mejor códec disponible.")
    : null;

  children.push(
    h("div", { class: "media" },
      info.thumbnail ? h("img", { class: "thumb", src: info.thumbnail, alt: "", referrerpolicy: "no-referrer" }) : null,
      h("div", { class: "media-body" },
        h("h3", {}, info.title || info.url),
        h("p", { class: "muted" }, meta),
        statusLine(info.ok, info.reason))),
  );
  if (info.ok && options.length) {
    children.push(
      h("fieldset", { class: "options" }, h("legend", {}, "¿Qué quieres bajar?"), optionNodes),
      hint,
      h("div", { class: "actions" },
        h("button", { onclick: () => startJob({ kind: "youtube", url: info.url, option: selected, title: info.title }) }, "Descargar")),
    );
  }
  result.replaceChildren(...children.filter(Boolean));
}

function renderPlaylist(info) {
  const entries = info.entries.map((entry) =>
    h("li", { class: "row" },
      h("div", { class: "row-main" },
        h("span", { class: "row-title" }, entry.title || entry.url),
        h("span", { class: "muted small" }, formatDuration(entry.duration))),
      h("div", { class: "row-actions" },
        h("button", { class: "secondary", onclick: () => { $("#url").value = entry.url; analyze(entry.url); } }, "Analizar"),
        h("button", { onclick: () => startJob({ kind: "youtube", url: entry.url, option: "video", title: entry.title }) }, "Bajar MP4"))));

  result.replaceChildren(
    h("h3", {}, info.title || "Playlist"),
    h("p", { class: "muted" }, [info.site, info.uploader, `${info.count} videos`].filter(Boolean).join(" · ")),
    statusLine(info.ok, info.ok ? `Mostrando ${entries.length}. Elige qué video bajar.` : info.reason),
    h("ul", { class: "list compact" }, entries),
  );
}

// --- Drive --------------------------------------------------------------------
const drive = { video: null, audio: null, uploads: { video: null, audio: null }, name: "" };

function resetDrive() {
  drive.video = drive.audio = null;
  drive.uploads = { video: null, audio: null };
  const now = new Date();
  const pad = (value) => String(value).padStart(2, "0");
  drive.name = `drive-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}`;
}

function renderDrive(info) {
  if (info.role) drive[info.role] = info;
  else drive.video = drive.video || info;
  drawDrive();
}

function driveSlot(role) {
  const info = drive[role];
  const label = role === "video" ? "URL de video" : "URL de audio";
  const input = h("input", {
    type: "url", spellcheck: "false", value: info?.url || "",
    placeholder: `Pega la URL videoplayback con mime=${role}/mp4`,
  });
  input.addEventListener("change", async () => {
    const value = input.value.trim();
    if (!value) { drive[role] = null; return drawDrive(); }
    try {
      const next = await api("/api/analyze", { json: { url: value } });
      if (next.provider !== "drive") throw new Error("No es una URL videoplayback de Drive.");
      drive[next.role || role] = next;
    } catch (error) {
      drive[role] = { ok: false, reason: error.message, url: value };
    }
    drawDrive();
  });

  let status = h("span", { class: "muted small" }, "Falta");
  if (info) {
    status = info.ok
      ? h("span", { class: "small" }, badge("✓", "ok"), ` ${formatBytes(info.size)} · itag ${info.itag || "?"} · expira ${formatTime(info.expires)}`)
      : h("span", { class: "small" }, badge("✗", "bad"), ` ${info.reason}`);
  }
  return h("div", { class: "slot" }, h("label", {}, label), input, status);
}

function drawDrive() {
  const ready = drive.video?.ok && drive.audio?.ok;
  const nameInput = h("input", { value: drive.name, onchange: (event) => { drive.name = event.target.value; } });
  const signed = drive.video?.ip_family || drive.audio?.ip_family;

  const browserLinks = ["video", "audio"].filter((role) => drive[role]?.browser_url).map((role) =>
    h("a", { class: "button secondary", href: drive[role].browser_url, target: "_blank", rel: "noopener noreferrer" },
      `Bajar ${role} desde el navegador`));

  result.replaceChildren(
    h("div", { class: "section-head" }, h("h3", {}, "Google Drive · solo visualización"), badge("videoplayback", "neutral")),
    h("p", { class: "muted small" }, "Drive entrega video y audio por separado. video-kit los descarga, quita el envoltorio UMP y los une en un MP4."),
    h("div", { class: "slots" }, driveSlot("video"), driveSlot("audio")),
    h("div", { class: "slot" }, h("label", {}, "Nombre del archivo final"), nameInput),
    h("div", { class: "actions" },
      h("button", { disabled: !ready, onclick: () => startJob({ kind: "drive", name: drive.name, video_url: drive.video.url, audio_url: drive.audio.url }) },
        ready ? "Descargar y unir" : "Faltan las dos URLs")),
    h("details", { class: "fallback" },
      h("summary", {}, "¿Falló con 403? Descarga desde el navegador"),
      h("p", { class: "small" },
        signed === 6
          ? "La URL está firmada para IPv6; si tu terminal (WSL) sale por IPv4, Google responde 403. "
          : "La URL está firmada para la IP del navegador. ",
        "Baja cada pista con estos botones (se guardan en tu carpeta de Descargas) y arrastra los dos archivos aquí abajo."),
      h("div", { class: "actions" }, browserLinks.length ? browserLinks : h("span", { class: "muted small" }, "Primero pega las URLs.")),
      dropZone()),
  );
}

function dropZone() {
  const status = h("ul", { class: "uploads" }, ["video", "audio"].map((role) => {
    const upload = drive.uploads[role];
    return h("li", {}, h("b", {}, `${role}: `),
      upload ? `${upload.filename} · ${formatBytes(upload.size)} · ${upload.kind}` : h("span", { class: "muted" }, "sin archivo"));
  }));
  const picker = h("input", { type: "file", multiple: true, hidden: true, onchange: (event) => uploadFiles(event.target.files) });
  const zone = h("div", { class: "drop", tabindex: "0", onclick: () => picker.click() },
    h("p", {}, "Suelta aquí los archivos ", h("code", {}, "videoplayback"), " descargados o haz clic para elegirlos."),
    h("p", { class: "muted small" }, "video-kit detecta solo cuál es el video y cuál el audio."),
    picker);
  zone.addEventListener("dragover", (event) => { event.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (event) => { event.preventDefault(); zone.classList.remove("over"); uploadFiles(event.dataTransfer.files); });

  const ready = drive.uploads.video && drive.uploads.audio;
  return h("div", {}, zone, status,
    h("div", { class: "actions" },
      h("button", {
        disabled: !ready,
        onclick: () => startJob({ kind: "drive-files", name: drive.name, video_upload: drive.uploads.video.id, audio_upload: drive.uploads.audio.id }),
      }, ready ? "Procesar archivos" : "Faltan los dos archivos")));
}

function uploadOne(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/uploads?filename=${encodeURIComponent(file.name)}`);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (event) => event.lengthComputable && onProgress(event.loaded / event.total);
    xhr.onload = () => {
      const data = JSON.parse(xhr.responseText || "{}");
      xhr.status < 300 ? resolve(data) : reject(new Error(data.error || `HTTP ${xhr.status}`));
    };
    xhr.onerror = () => reject(new Error("La subida falló."));
    xhr.send(file);
  });
}

async function uploadFiles(fileList) {
  const files = [...fileList];
  const fallback = result.querySelector(".fallback");
  if (fallback) fallback.open = true;
  for (const file of files) {
    const note = h("p", { class: "small" }, `Subiendo ${file.name}… 0%`);
    result.querySelector(".uploads")?.after(note);
    try {
      const upload = await uploadOne(file, (pct) => { note.textContent = `Subiendo ${file.name}… ${Math.round(pct * 100)}%`; });
      if (!upload.usable || !["video", "audio"].includes(upload.role)) {
        throw new Error(`${file.name} no parece una pista de Drive (${upload.kind}).`);
      }
      drive.uploads[upload.role] = upload;
    } catch (error) {
      alert(error.message);
    }
  }
  drawDrive();
  const details = result.querySelector(".fallback");
  if (details) details.open = true;
}

// --- Trabajos -----------------------------------------------------------------
const STATUS = {
  queued: ["En cola", "neutral"],
  downloading: ["Descargando", "info"],
  processing: ["Procesando", "info"],
  done: ["Listo", "ok"],
  error: ["Error", "bad"],
  cancelled: ["Cancelado", "neutral"],
};
const OPTION_LABEL = { video: "MP4", best: "Máxima calidad", audio: "Audio", subs: "Subtítulos", drive: "Drive" };
const ACTIVE = new Set(["queued", "downloading", "processing"]);
let pollTimer = null;
let lastDone = new Set();

async function startJob(payload) {
  try {
    await api("/api/jobs", { json: payload });
    refreshJobs();
    $("#jobs").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    alert(error.message);
  }
}

function renderJob(job) {
  const [label, tone] = STATUS[job.status] || [job.status, "neutral"];
  const active = ACTIVE.has(job.status);
  const progress = active
    ? (job.progress === null || job.progress === undefined
      ? h("progress", { class: "indeterminate" })
      : h("progress", { max: "1", value: String(job.progress) }))
    : null;

  const files = (job.files || []).map((file) =>
    h("span", { class: "file-chip" },
      h("a", { href: fileUrl(file.name), download: file.name }, `⬇ ${file.name}`),
      ` ${formatBytes(file.size)}`,
      isPlayable(file.name) ? h("a", { href: fileUrl(file.name, true), target: "_blank", class: "muted" }, " · ver") : null));

  return h("li", { class: `job ${job.status}` },
    h("div", { class: "row" },
      h("div", { class: "row-main" },
        h("span", { class: "row-title" }, job.title),
        h("span", { class: "muted small" }, [OPTION_LABEL[job.option] || job.option, job.source].filter(Boolean).join(" · "))),
      h("div", { class: "row-actions" },
        badge(label, tone),
        active
          ? h("button", { class: "secondary", onclick: () => api(`/api/jobs/${job.id}/cancel`, { json: {} }).then(refreshJobs) }, "Cancelar")
          : h("button", { class: "secondary", title: "Quitar de la lista (no borra archivos)", onclick: () => api(`/api/jobs/${job.id}`, { method: "DELETE" }).then(refreshJobs) }, "Quitar"))),
    progress,
    active || job.status === "cancelled" ? h("p", { class: "muted small message" }, job.message) : null,
    job.error ? h("p", { class: "error small" }, job.error) : null,
    files.length ? h("div", { class: "files" }, files) : null);
}

async function refreshJobs() {
  clearTimeout(pollTimer);
  let jobs = [];
  try {
    jobs = await api("/api/jobs");
  } catch {
    pollTimer = setTimeout(refreshJobs, 4000);
    return;
  }
  $("#jobs").replaceChildren(...jobs.map(renderJob));
  $("#jobs-empty").hidden = jobs.length > 0;

  const done = new Set(jobs.filter((job) => job.status === "done").map((job) => job.id));
  if ([...done].some((id) => !lastDone.has(id))) loadFiles();
  lastDone = done;

  const anyActive = jobs.some((job) => ACTIVE.has(job.status));
  pollTimer = setTimeout(refreshJobs, anyActive ? 1000 : 5000);
}

// --- Biblioteca ---------------------------------------------------------------
async function loadFiles() {
  let files = [];
  try { files = await api("/api/files"); } catch { return; }
  $("#files").replaceChildren(...files.map((file) =>
    h("li", { class: "row" },
      h("div", { class: "row-main" },
        h("span", { class: "row-title" }, file.name),
        h("span", { class: "muted small" }, `${formatBytes(file.size)} · ${new Date(file.mtime * 1000).toLocaleString()}`)),
      h("div", { class: "row-actions" },
        isPlayable(file.name) ? h("a", { class: "button secondary", href: fileUrl(file.name, true), target: "_blank" }, "Ver") : null,
        h("a", { class: "button", href: fileUrl(file.name), download: file.name }, "Descargar"),
        h("button", {
          class: "secondary danger",
          onclick: async () => {
            if (!confirm(`¿Borrar ${file.name} del disco?`)) return;
            await api(fileUrl(file.name), { method: "DELETE" }).catch((error) => alert(error.message));
            loadFiles();
          },
        }, "Borrar")))));
  $("#files-empty").hidden = files.length > 0;
}

// --- Arranque -----------------------------------------------------------------
const urlInput = $("#url");
$("#analyze-form").addEventListener("submit", (event) => {
  event.preventDefault();
  analyze(urlInput.value);
});
// Se analiza al pegar. Si pegas la URL de video y luego la de audio de Drive, se juntan.
urlInput.addEventListener("paste", () => setTimeout(() => analyze(urlInput.value), 0));

resetDrive();
loadHealth();
refreshJobs();
loadFiles();

// Atajo: http://127.0.0.1:8740/?url=<link> abre video-kit con el link ya analizado.
const preset = new URLSearchParams(location.search).get("url");
if (preset) { urlInput.value = preset; analyze(preset); }
