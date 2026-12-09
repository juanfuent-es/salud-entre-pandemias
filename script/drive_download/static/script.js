const state = {
  abortController: null,
  objectUrl: null,
  stopRequested: false,
  corsReadable: null,
};

const $ = (id) => document.getElementById(id);
const logNode = $("log");
const progress = $("progress");

function log(message, className = "") {
  const line = document.createElement("div");
  if (className) line.className = className;
  line.textContent = `[${new Date().toLocaleTimeString()}] ${message}`;
  logNode.appendChild(line);
  logNode.scrollTop = logNode.scrollHeight;
}

function resetLog() {
  logNode.textContent = "";
}

function normalizeUrl(raw) {
  let value = raw.trim().replace(/^['"]|['"]$/g, "");
  const markdown = value.match(/\]\((https?:\/\/.*)\)\s*$/);
  if (markdown) value = markdown[1];
  value = value.replace(/^<|>$/g, "");
  value = value.replace(/\\([^A-Za-z0-9])/g, "$1");
  return value;
}

function currentUrl() {
  return new URL(normalizeUrl($("url").value));
}

function setParam(url, key, value) {
  const next = new URL(url.toString());
  next.searchParams.set(key, value);
  return next;
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) return "-";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit++;
  }
  return `${value.toFixed(unit === 0 ? 0 : 2)} ${units[unit]}`;
}

function metadata() {
  const url = currentUrl();
  const clen = Number(url.searchParams.get("clen") || "0");
  const expire = Number(url.searchParams.get("expire") || "0");
  const signedIp = url.searchParams.get("ip") || "";
  return {
    url,
    clen,
    expire,
    signedIp,
    range: url.searchParams.get("range") || "",
    mime: url.searchParams.get("mime") || "video/mp4",
  };
}

function updateDiagnostics() {
  const meta = metadata();
  $("signedIp").textContent = meta.signedIp || "-";
  $("size").textContent = meta.clen ? `${formatBytes(meta.clen)} (${meta.clen} bytes)` : "-";
  $("range").textContent = meta.range || "-";
  $("expire").textContent = meta.expire
    ? new Date(meta.expire * 1000).toLocaleString()
    : "-";

  if (!meta.clen) log("La URL no tiene clen=. No puedo calcular el rango completo.", "danger");
  if (meta.signedIp.includes(":")) log("La URL esta firmada para IPv6. Esta pagina usara la red del navegador.", "ok");
  log("Usa Descargar completo como ruta principal. Intentar partes solo funciona si Google permite CORS.", "ok");
  if (meta.expire && Date.now() > meta.expire * 1000) log("La URL ya expiro.", "danger");

  return meta;
}

async function testOneByte() {
  resetLog();
  const meta = updateDiagnostics();
  if (!meta.clen) return;

  const testUrl = setParam(meta.url, "range", "0-0");
  state.abortController = new AbortController();
  log("Probando fetch desde el navegador con range=0-0...");

  try {
    const response = await fetch(testUrl, {
      credentials: "include",
      cache: "no-store",
      signal: state.abortController.signal,
    });
    log(`HTTP ${response.status} ${response.statusText}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const buffer = await response.arrayBuffer();
    state.corsReadable = true;
    log(`OK: el navegador pudo leer ${buffer.byteLength} byte(s). Intentar partes puede funcionar.`, "ok");
  } catch (error) {
    if (error.name === "AbortError") {
      log("Prueba detenida.");
    } else {
      state.corsReadable = false;
      log(`CORS bloquea lectura desde JavaScript: ${error.message}`, "danger");
      log("Esto no impide la descarga completa: el navegador puede descargar por navegacion directa aunque fetch no pueda leer bytes.", "ok");
    }
  } finally {
    state.abortController = null;
  }
}

function directDownload() {
  resetLog();
  const meta = updateDiagnostics();
  if (!meta.clen) return;

  const fullUrl = setParam(meta.url, "range", `0-${meta.clen - 1}`);
  const filename = $("filename").value.trim() || "video-completo.mp4";
  const link = document.createElement("a");
  link.href = fullUrl.toString();
  link.download = filename;
  link.target = "_blank";
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();

  log("Se lanzo la descarga directa desde el navegador.", "ok");
  log("Este modo evita el problema de CORS porque no intenta leer los bytes desde JavaScript.", "ok");
  log("Si el navegador abre una pestana en vez de descargar, usa Guardar como desde esa pestana.");
}

async function fetchPart(url, expectedBytes, signal) {
  const response = await fetch(url, {
    credentials: "include",
    cache: "no-store",
    signal,
  });

  if (!response.ok) throw new Error(`HTTP ${response.status}`);

  const buffer = await response.arrayBuffer();
  if (buffer.byteLength !== expectedBytes) {
    throw new Error(`Parte incompleta: esperaba ${expectedBytes}, recibio ${buffer.byteLength}`);
  }
  return buffer;
}

async function chunkDownload() {
  resetLog();
  const meta = updateDiagnostics();
  if (!meta.clen) return;
  if (state.corsReadable === false) {
    log("No intento partes porque la prueba CORS ya fallo. Usa Descargar completo.", "danger");
    return;
  }

  const chunkSize = Number($("chunkSize").value || "1048576");
  const jobs = Math.max(1, Math.min(8, Number($("jobs").value || "3")));
  const filename = $("filename").value.trim() || "video-completo.mp4";
  const totalParts = Math.ceil(meta.clen / chunkSize);
  const parts = new Array(totalParts);
  let nextIndex = 0;
  let completed = 0;
  let downloaded = 0;

  state.stopRequested = false;
  state.abortController = new AbortController();
  $("stop").disabled = false;
  progress.max = meta.clen;
  progress.value = 0;
  $("progressText").textContent = "0%";

  log(`Descargando ${totalParts} partes desde el navegador con ${jobs} conexiones...`);
  log("Este modo requiere que Google permita CORS para leer los bytes en JavaScript.");
  log("Si falla con Failed to fetch, no es un problema del rango: es politica CORS del servidor remoto.");

  async function worker() {
    while (nextIndex < totalParts && !state.stopRequested) {
      const index = nextIndex++;
      const start = index * chunkSize;
      const end = Math.min(meta.clen - 1, start + chunkSize - 1);
      const expected = end - start + 1;
      const partUrl = setParam(meta.url, "range", `${start}-${end}`);

      const buffer = await fetchPart(partUrl, expected, state.abortController.signal);
      parts[index] = buffer;
      completed++;
      downloaded += buffer.byteLength;
      progress.value = downloaded;
      $("progressText").textContent =
        `${Math.floor((downloaded / meta.clen) * 100)}% (${completed}/${totalParts})`;
    }
  }

  try {
    await Promise.all(Array.from({ length: jobs }, () => worker()));
    if (state.stopRequested) throw new Error("Descarga detenida.");

    const blob = new Blob(parts, { type: meta.mime });
    if (state.objectUrl) URL.revokeObjectURL(state.objectUrl);
    state.objectUrl = URL.createObjectURL(blob);

    const link = document.createElement("a");
    link.href = state.objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();

    log(`OK: archivo ensamblado en memoria (${formatBytes(blob.size)}).`, "ok");
  } catch (error) {
    if (error.name === "AbortError") {
      log("Descarga detenida.");
    } else {
      log(`No se pudo descargar por partes: ${error.message}`, "danger");
      log("Usa Descarga directa o regenera una URL que funcione desde esta red/navegador.");
    }
  } finally {
    state.abortController = null;
    $("stop").disabled = true;
  }
}

function stopDownload() {
  state.stopRequested = true;
  if (state.abortController) state.abortController.abort();
}

$("diagnose").addEventListener("click", () => {
  resetLog();
  updateDiagnostics();
});
$("testFetch").addEventListener("click", testOneByte);
$("directDownload").addEventListener("click", directDownload);
$("chunkDownload").addEventListener("click", chunkDownload);
$("stop").addEventListener("click", stopDownload);
updateDiagnostics();
