export interface RuntimeApiConfig {
  apiBase: string;
  wsBase: string;
  apiToken: string;
  port?: number;
  appVersion?: string;
}

export interface ApiFetchOptions extends RequestInit {
  /** Pass true ONLY after explicit user intent in Settings UI to unlock full_autonomous mode. */
  confirmAutonomous?: boolean;
}

const DEFAULT_API_BASE = "http://127.0.0.1:8765";
const DEFAULT_WS_BASE = "ws://127.0.0.1:8765/ws";

let runtimeOverride: Partial<RuntimeApiConfig> | null = null;

function stripTrailingSlash(url: string): string {
  return url.replace(/\/+$/, "");
}

function deriveWsBase(apiBase: string): string {
  const clean = stripTrailingSlash(apiBase);
  if (clean.startsWith("https://")) {
    return `wss://${clean.slice("https://".length)}/ws`;
  }
  if (clean.startsWith("http://")) {
    return `ws://${clean.slice("http://".length)}/ws`;
  }
  return DEFAULT_WS_BASE;
}

function readDesktopConfig(): Partial<RuntimeApiConfig> | null {
  try {
    if (typeof window === "undefined") return null;
    const desktop = (window as unknown as { soonyDesktop?: { getRuntimeConfig?: () => unknown } })
      .soonyDesktop;
    if (!desktop || typeof desktop.getRuntimeConfig !== "function") return null;
    const raw = desktop.getRuntimeConfig();
    if (!raw || typeof raw !== "object") return null;
    return raw as Partial<RuntimeApiConfig>;
  } catch {
    return null;
  }
}

function readEnvConfig(): Partial<RuntimeApiConfig> {
  try {
    const env = (import.meta as unknown as { env?: Record<string, string | undefined> })?.env;
    if (!env) return {};
    const out: Partial<RuntimeApiConfig> = {};
    if (typeof env.VITE_API_BASE === "string" && env.VITE_API_BASE.trim()) {
      out.apiBase = stripTrailingSlash(env.VITE_API_BASE.trim());
      out.wsBase = deriveWsBase(out.apiBase);
    }
    if (typeof env.VITE_WS_BASE === "string" && env.VITE_WS_BASE.trim()) {
      out.wsBase = stripTrailingSlash(env.VITE_WS_BASE.trim());
    }
    if (typeof env.VITE_API_TOKEN === "string" && env.VITE_API_TOKEN.trim()) {
      out.apiToken = env.VITE_API_TOKEN.trim();
    }
    return out;
  } catch {
    return {};
  }
}

export function getRuntimeConfig(): RuntimeApiConfig {
  const envCfg = readEnvConfig();
  const desktopCfg = readDesktopConfig();
  const baseCandidate =
    runtimeOverride?.apiBase ||
    desktopCfg?.apiBase ||
    envCfg.apiBase ||
    DEFAULT_API_BASE;
  const apiBase = stripTrailingSlash(baseCandidate || DEFAULT_API_BASE);
  const wsCandidate =
    runtimeOverride?.wsBase ||
    desktopCfg?.wsBase ||
    (runtimeOverride?.apiBase ? deriveWsBase(apiBase) : "") ||
    (desktopCfg?.apiBase ? deriveWsBase(apiBase) : "") ||
    envCfg.wsBase ||
    deriveWsBase(apiBase) ||
    DEFAULT_WS_BASE;
  const wsBase = stripTrailingSlash(wsCandidate);
  const apiToken = String(
    runtimeOverride?.apiToken ?? desktopCfg?.apiToken ?? envCfg.apiToken ?? ""
  ).trim();

  return {
    apiBase,
    wsBase,
    apiToken,
    port: runtimeOverride?.port ?? desktopCfg?.port,
    appVersion: runtimeOverride?.appVersion ?? desktopCfg?.appVersion,
  };
}

export function setRuntimeConfig(next: Partial<RuntimeApiConfig>): RuntimeApiConfig {
  const clean: Partial<RuntimeApiConfig> = { ...next };
  if (typeof clean.apiBase === "string" && clean.apiBase.trim()) {
    clean.apiBase = stripTrailingSlash(clean.apiBase.trim());
    if (!clean.wsBase) {
      clean.wsBase = deriveWsBase(clean.apiBase);
    }
  }
  if (typeof clean.wsBase === "string" && clean.wsBase.trim()) {
    clean.wsBase = stripTrailingSlash(clean.wsBase.trim());
  }
  runtimeOverride = { ...(runtimeOverride || {}), ...clean };
  return getRuntimeConfig();
}

export function getApiBase(): string {
  return getRuntimeConfig().apiBase;
}

export function getWsBase(): string {
  return getRuntimeConfig().wsBase;
}

export function getApiToken(): string {
  return getRuntimeConfig().apiToken;
}

function resolveHttpUrl(pathOrUrl: string): string {
  if (/^https?:\/\//i.test(pathOrUrl) || /^wss?:\/\//i.test(pathOrUrl)) {
    return pathOrUrl;
  }
  const base = getApiBase();
  const suffix = pathOrUrl.startsWith("/") ? pathOrUrl : `/${pathOrUrl}`;
  return `${base}${suffix}`;
}

export function withTokenQuery(urlOrPath: string): string {
  const resolved = resolveHttpUrl(urlOrPath);
  const token = getApiToken();
  if (!token) return resolved;
  if (/[?&]token=/i.test(resolved)) return resolved;
  const sep = resolved.includes("?") ? "&" : "?";
  return `${resolved}${sep}token=${encodeURIComponent(token)}`;
}

function toHeaderRecord(raw?: HeadersInit): Record<string, string> {
  const out: Record<string, string> = {};
  if (!raw) return out;
  if (typeof Headers !== "undefined" && raw instanceof Headers) {
    raw.forEach((value, key) => {
      out[key] = value;
    });
    return out;
  }
  if (Array.isArray(raw)) {
    for (const [k, v] of raw) {
      out[String(k)] = String(v);
    }
    return out;
  }
  for (const [k, v] of Object.entries(raw)) {
    if (v !== undefined) out[k] = String(v);
  }
  return out;
}

function hasHeaderCaseInsensitive(headers: Record<string, string>, name: string): boolean {
  const target = name.toLowerCase();
  return Object.keys(headers).some((k) => k.toLowerCase() === target);
}

export async function apiFetch(pathOrUrl: string, init?: ApiFetchOptions): Promise<Response> {
  const url = resolveHttpUrl(pathOrUrl);
  const token = getApiToken();
  const confirmAutonomous = Boolean(init?.confirmAutonomous);

  if (!init && !token && !confirmAutonomous) {
    return fetch(url);
  }

  const { confirmAutonomous: _omitConfirm, headers: rawHeaders, ...restInit } = init || {};
  const mergedHeaders = toHeaderRecord(rawHeaders);

  if (token && !hasHeaderCaseInsensitive(mergedHeaders, "X-Soony-Token")) {
    mergedHeaders["X-Soony-Token"] = token;
  }
  if (confirmAutonomous && !hasHeaderCaseInsensitive(mergedHeaders, "X-Soony-Confirm")) {
    mergedHeaders["X-Soony-Confirm"] = "user-ui";
  }

  const hasRestKeys = Object.keys(restInit).length > 0;
  const hasHeaders = Object.keys(mergedHeaders).length > 0;
  if (!hasRestKeys && !hasHeaders) {
    return fetch(url);
  }

  const finalInit: RequestInit = { ...restInit };
  if (hasHeaders) {
    finalInit.headers = mergedHeaders;
  }
  return fetch(url, finalInit);
}

async function parseResponseBody(res: Response): Promise<unknown> {
  if (typeof res.json === "function") {
    try {
      if (typeof res.clone === "function") {
        const raw = await res.clone().text();
        if (!raw) return null;
        try {
          return JSON.parse(raw);
        } catch {
          return raw;
        }
      }
      return await res.json();
    } catch {
      if (typeof res.text === "function") {
        try {
          const raw = await res.text();
          if (!raw) return null;
          try {
            return JSON.parse(raw);
          } catch {
            return raw;
          }
        } catch {
          return null;
        }
      }
      return null;
    }
  }
  if (typeof res.text === "function") {
    try {
      const raw = await res.text();
      if (!raw) return null;
      try {
        return JSON.parse(raw);
      } catch {
        return raw;
      }
    } catch {
      return null;
    }
  }
  return null;
}

export async function apiJson<T = unknown>(pathOrUrl: string, init?: ApiFetchOptions): Promise<T> {
  const res = await apiFetch(pathOrUrl, init);
  const data = await parseResponseBody(res);

  if (!res.ok) {
    const obj = data && typeof data === "object" ? (data as Record<string, unknown>) : null;
    const rawDetail = obj
      ? obj.detail ?? obj.error ?? obj.message
      : typeof data === "string"
      ? data
      : "";
    const detail = typeof rawDetail === "string" ? rawDetail.trim() : "";
    const statusText = res.status ? `HTTP ${res.status}` : "خطأ غير معروف";

    if (res.status === 401) {
      throw new Error(detail || "غير مصرح: رمز التحقق غير مطابق (HTTP 401)");
    }
    if (res.status === 403) {
      throw new Error(detail || "الإجراء محظور أو يتطلب تأكيداً صريحاً (HTTP 403)");
    }
    if (res.status === 413) {
      throw new Error(detail || "حجم الملف أو الطلب أكبر من الحد المسموح (15 ميجابايت)");
    }
    throw new Error(detail || `تعذر إتمام الطلب (${statusText})`);
  }

  return (data ?? {}) as T;
}

export function formatArabicNumber(n: number | null | undefined, decimals?: number): string {
  if (n === null || n === undefined || Number.isNaN(Number(n)) || !Number.isFinite(Number(n))) {
    return "0";
  }
  const num = Number(n);
  try {
    const opts: Intl.NumberFormatOptions = {
      numberingSystem: "latn",
    };
    if (typeof decimals === "number" && decimals >= 0) {
      opts.minimumFractionDigits = decimals;
      opts.maximumFractionDigits = decimals;
    } else {
      opts.maximumFractionDigits = 2;
    }
    return new Intl.NumberFormat("ar-EG", opts).format(num);
  } catch {
    return typeof decimals === "number" ? num.toFixed(decimals) : String(num);
  }
}

export function formatArabicTime(date?: Date | string | number): string {
  const d =
    date === undefined
      ? new Date()
      : date instanceof Date
      ? date
      : new Date(date);
  if (Number.isNaN(d.getTime())) {
    return typeof date === "string" ? date : "";
  }
  try {
    return new Intl.DateTimeFormat("ar-EG", {
      hour: "numeric",
      minute: "2-digit",
      numberingSystem: "latn",
    }).format(d);
  } catch {
    return d.toLocaleTimeString();
  }
}

export async function copyTextToClipboard(
  text: string,
  onToast?: (msg: string) => void,
  successMsg = "تم النسخ إلى الحافظة ✓",
  failMsg = "تعذر النسخ التلقائي — انسخ النص يدوياً"
): Promise<boolean> {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      if (successMsg) onToast?.(successMsg);
      return true;
    }
    if (typeof document !== "undefined" && typeof document.execCommand === "function") {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      if (ok) {
        if (successMsg) onToast?.(successMsg);
        return true;
      }
    }
  } catch {
    // Fall through to fail toast
  }
  if (failMsg) onToast?.(failMsg);
  return false;
}

export async function openExternalUrl(
  rawUrl: string,
  onToast?: (msg: string) => void
): Promise<boolean> {
  const clean = String(rawUrl || "").trim();
  if (!/^https?:\/\//i.test(clean)) {
    onToast?.("رابط غير صالح للفتح الخارجي");
    return false;
  }

  try {
    if (typeof window !== "undefined") {
      const win = window as unknown as {
        soonyDesktop?: { openExternal?: (u: string) => void };
        soony?: { openExternal?: (u: string) => void };
      };
      const extFn = win.soonyDesktop?.openExternal || win.soony?.openExternal;
      if (typeof extFn === "function") {
        extFn(clean);
        onToast?.("تم فتح الرابط في المتصفح ✓");
        return true;
      }
    }
  } catch {
    // Continue to backend / browser fallbacks
  }

  try {
    const res = await apiFetch("/skills/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ skill_id: "web.open_url", args: { url: clean } }),
    });
    if (res && res.ok) {
      const d = (await res.json().catch(() => null)) as { ok?: boolean } | null;
      if (!d || d.ok !== false) {
        onToast?.("تم فتح الرابط في المتصفح ✓");
        return true;
      }
    }
  } catch {
    // Fallback to browser window.open or clipboard
  }

  try {
    if (typeof window !== "undefined" && typeof window.open === "function") {
      const opened = window.open(clean, "_blank", "noopener,noreferrer");
      if (opened) {
        onToast?.("تم فتح الرابط ✓");
        return true;
      }
    }
  } catch {
    // Fallback to clipboard copy
  }

  const copied = await copyTextToClipboard(
    clean,
    onToast,
    "تعذر فتح المتصفح — تم نسخ الرابط للحافظة ✓",
    `تعذر فتح الرابط: ${clean}`
  );
  return copied;
}
