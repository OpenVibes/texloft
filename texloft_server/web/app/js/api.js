// REST client (cookie auth + X-Texloft: 1 on writes) and single SSE live stream with backoff.

export class ApiError extends Error {
  constructor(status, detail, code = null, data = null) {
    super(detail);
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

let onSignedOut = () => {};
export const whenSignedOut = (fn) => { onSignedOut = fn; };

export async function api(path, { method = "GET", body, form, raw = false, signal } = {}) {
  const headers = { "X-Texloft": "1" };
  let payload = form;
  if (!form && body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let r;
  try {
    r = await fetch("/api/v1" + path, {
      method,
      headers,
      body: payload,
      credentials: "same-origin",
      signal,
    });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError(0, "Cannot reach Texloft. Check that the server is running.");
  }
  if (!r.ok) {
    let detail = `Request failed (${r.status}).`;
    let code = null;
    let data = null;
    try {
      const j = await r.json();
      data = j;
      code = j.code || null;
      if (typeof j.detail === "string") detail = j.detail;
      else if (Array.isArray(j.detail) && j.detail[0]?.msg) detail = j.detail[0].msg;
    } catch { /* non-JSON error */ }
    if (r.status === 401 && !path.startsWith("/auth/")) onSignedOut();
    throw new ApiError(r.status, detail, code, data);
  }
  if (raw) return r;
  const ct = r.headers.get("content-type") || "";
  if (ct.includes("application/json")) return r.json();
  return r.text();
}

export const get = (p, o) => api(p, o);
export const post = (p, body = {}) => api(p, { method: "POST", body });
export const put = (p, body) => api(p, { method: "PUT", body });
export const patch = (p, body) => api(p, { method: "PATCH", body });
export const del = (p, body) => api(p, { method: "DELETE", ...(body !== undefined ? { body } : {}) });

export function uploadForm(path, formData, signal) {
  return api(path, { method: "POST", form: formData, signal });
}

export function qs(params) {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== undefined && v !== null && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? "?" + s : "";
}

// Stream SSE over POST (used for AI rewrite streaming).
export async function streamPost(path, body, onChunk, signal) {
  const r = await fetch("/api/v1" + path, {
    method: "POST",
    headers: { "X-Texloft": "1", "Content-Type": "application/json" },
    body: JSON.stringify(body),
    credentials: "same-origin",
    signal,
  });
  if (!r.ok) {
    let detail = `Request failed (${r.status}).`;
    let code = null;
    let data = null;
    try {
      const j = await r.json();
      data = j;
      code = j.code || null;
      if (typeof j.detail === "string") detail = j.detail;
    } catch { /* non-JSON */ }
    throw new ApiError(r.status, detail, code, data);
  }
  const ct = r.headers.get("content-type") || "";
  if (!ct.includes("text/event-stream")) {
    const j = await r.json();
    if (j.text) onChunk({ t: j.text });
    onChunk({ done: true, model: j.model });
    return;
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) !== -1) {
      const raw = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      for (const line of raw.split("\n")) {
        if (line.startsWith("data:")) {
          try { onChunk(JSON.parse(line.slice(5).trim())); } catch { /* skip malformed */ }
        }
      }
    }
  }
}

// Single SSE live event connection with exponential backoff reconnect.
const handlers = new Map();
let es = null;
let timer = null;
let backoff = 1000;
let running = false;
let connectedOnce = false;

export const live = {
  on(type, fn) {
    if (!handlers.has(type)) handlers.set(type, new Set());
    handlers.get(type).add(fn);
    return () => handlers.get(type)?.delete(fn);
  },
  start() {
    running = true;
    if (es) return;
    clearTimeout(timer);
    es = new EventSource("/api/v1/stream");
    es.onopen = () => {
      backoff = 1000;
      fire({ type: "stream.open", reconnect: connectedOnce });
      connectedOnce = true;
    };
    es.onmessage = (m) => {
      if (!m.data) return;
      try { fire(JSON.parse(m.data)); } catch { /* ignore */ }
    };
    es.onerror = () => {
      if (es) {
        es.close();
        es = null;
      }
      fire({ type: "stream.error" });
      if (running) {
        const wait = backoff;
        backoff = Math.min(backoff * 2, 30000);
        clearTimeout(timer);
        timer = setTimeout(() => { if (running) live.start(); }, wait);
      }
    };
  },
  stop() {
    running = false;
    connectedOnce = false;
    backoff = 1000;
    clearTimeout(timer);
    if (es) { es.close(); es = null; }
  },
};

export function fire(ev) {
  for (const fn of [...(handlers.get(ev.type) || []), ...(handlers.get("*") || [])]) {
    try { fn(ev); } catch (err) { console.error(err); }
  }
}
