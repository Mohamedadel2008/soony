const {
  app,
  BrowserWindow,
  Tray,
  Menu,
  globalShortcut,
  ipcMain,
  screen,
  nativeImage,
  Notification,
  shell,
} = require("electron");
const path = require("path");
const http = require("http");
const net = require("net");
const crypto = require("crypto");
const fs = require("fs");
const { spawn } = require("child_process");

// Balanced memory and raster settings: smooth GPU compositing while keeping total Soony RAM < 1 GB
app.commandLine.appendSwitch("js-flags", "--max-old-space-size=256");
app.commandLine.appendSwitch("renderer-process-limit", "2");
app.commandLine.appendSwitch("num-raster-threads", "2");
app.commandLine.appendSwitch("disk-cache-size", "20971520");
app.commandLine.appendSwitch("media-cache-size", "8388608");
app.commandLine.appendSwitch("disable-gpu-shader-disk-cache");
app.commandLine.appendSwitch("proxy-bypass-list", "127.0.0.1;localhost;<local>");

const DEFAULT_PORT = 8765;
const VITE_DEV_URL = "http://127.0.0.1:5179";
const APP_DIST_DIR = path.resolve(__dirname, "..", "dist");
let useViteServer = false;

let backendPort = DEFAULT_PORT;
let backendUrl = `http://127.0.0.1:${DEFAULT_PORT}`;
let backendWsUrl = `ws://127.0.0.1:${DEFAULT_PORT}/ws`;
let apiToken = "";
let appVersion = "1.4.8";
try {
  const pkg = require("../package.json");
  if (pkg && pkg.version) appVersion = String(pkg.version);
} catch {
  // fallback
}

let mainWindow = null;
let edgeGlowWindow = null;
let edgeGlowDestroyTimer = null;
let orbWindow = null;
let lastOrbDims = { width: 380, height: 68 };
let silentAskWindow = null;
let confirmWindow = null;
let cropWindow = null;
let tray = null;
let backendProc = null;
let telemetryTimer = null;
let updateCheckTimer = null;
let isQuitting = false;

function setBackendTarget(port, token) {
  backendPort = Number(port) || DEFAULT_PORT;
  backendUrl = `http://127.0.0.1:${backendPort}`;
  backendWsUrl = `ws://127.0.0.1:${backendPort}/ws`;
  if (typeof token === "string" && token.trim()) {
    apiToken = token.trim();
  }
}

function getCandidateDataDirs() {
  const dirs = [];
  if (process.env.SOONY_DATA_DIR) {
    dirs.push(path.resolve(process.env.SOONY_DATA_DIR));
  }
  if (app.isPackaged) {
    dirs.push(path.join(path.dirname(process.execPath), "data"));
  }
  if (process.env.LOCALAPPDATA) {
    dirs.push(path.join(process.env.LOCALAPPDATA, "Soony", "data"));
  }
  dirs.push(path.resolve(__dirname, "..", "..", "data"));
  return Array.from(new Set(dirs));
}

function readRuntimeMetadata() {
  for (const dir of getCandidateDataDirs()) {
    const rtFile = path.join(dir, ".runtime.json");
    try {
      if (fs.existsSync(rtFile)) {
        const parsed = JSON.parse(fs.readFileSync(rtFile, "utf-8"));
        if (parsed && typeof parsed === "object" && Number(parsed.port) > 0) {
          return parsed;
        }
      }
    } catch {
      // ignore malformed file
    }
  }
  return null;
}

function readPersistedToken() {
  for (const dir of getCandidateDataDirs()) {
    const tokFile = path.join(dir, ".api_token");
    try {
      if (fs.existsSync(tokFile)) {
        const t = fs.readFileSync(tokFile, "utf-8").trim();
        if (t.length >= 16) return t;
      }
    } catch {
      // ignore
    }
  }
  return "";
}

function isPortAvailable(port) {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.unref();
    srv.once("error", () => resolve(false));
    srv.once("listening", () => {
      srv.close(() => resolve(true));
    });
    srv.listen(port, "127.0.0.1");
  });
}

function reserveFreePort() {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.unref();
    srv.once("error", () => resolve(DEFAULT_PORT));
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      const port = addr && typeof addr === "object" ? addr.port : DEFAULT_PORT;
      srv.close(() => resolve(port));
    });
  });
}

function isAllowedExternalUrl(rawUrl) {
  try {
    const parsed = new URL(String(rawUrl || ""));
    return parsed.protocol === "https:";
  } catch {
    return false;
  }
}

function isAllowedAppNavigation(rawUrl) {
  try {
    const parsed = new URL(String(rawUrl || ""));
    if (useViteServer && parsed.origin === new URL(VITE_DEV_URL).origin) {
      return true;
    }
    if (parsed.protocol === "file:") {
      const localPath = path.resolve(decodeURIComponent(parsed.pathname.replace(/^\/([A-Za-z]:)/, "$1")));
      const rel = path.relative(APP_DIST_DIR, localPath);
      return !rel.startsWith("..") && !path.isAbsolute(rel);
    }
    return false;
  } catch {
    return false;
  }
}

function baseWebPreferences(extra = {}) {
  return {
    preload: path.join(__dirname, "preload.cjs"),
    contextIsolation: true,
    nodeIntegration: false,
    sandbox: true,
    webSecurity: true,
    ...extra,
  };
}

function hardenWindow(win) {
  if (!win || win.isDestroyed()) return win;
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (isAllowedExternalUrl(url)) {
      shell.openExternal(url).catch(() => {});
    }
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, url) => {
    if (!isAllowedAppNavigation(url)) {
      event.preventDefault();
      if (isAllowedExternalUrl(url)) {
        shell.openExternal(url).catch(() => {});
      }
    }
  });
  return win;
}

function killBackendProcess() {
  if (backendProc && !backendProc.killed) {
    const pid = backendProc.pid;
    try {
      backendProc.kill();
    } catch {
      // ignore
    }
    if (process.platform === "win32" && pid) {
      try {
        spawn("taskkill", ["/pid", String(pid), "/T", "/F"], {
          windowsHide: true,
          stdio: "ignore",
          detached: true,
        });
      } catch {
        // ignore
      }
    }
    backendProc = null;
  }
}

function quitApplication() {
  if (isQuitting) return;
  isQuitting = true;
  if (telemetryTimer) {
    clearInterval(telemetryTimer);
    telemetryTimer = null;
  }
  if (updateCheckTimer) {
    clearTimeout(updateCheckTimer);
    updateCheckTimer = null;
  }
  try {
    globalShortcut.unregisterAll();
  } catch {
    // ignore
  }
  if (!backendProc) {
    apiRequest("POST", "/app/quit", { reason: "Electron quit" });
  }
  killBackendProcess();
  try {
    if (tray) {
      tray.destroy();
      tray = null;
    }
  } catch {
    // ignore
  }
  for (const win of BrowserWindow.getAllWindows()) {
    try {
      if (!win.isDestroyed()) win.destroy();
    } catch {
      // ignore
    }
  }
  app.quit();
  setTimeout(() => {
    try {
      app.exit(0);
    } catch {
      // ignore
    }
  }, 450);
}

function applyLoginItemSettings(cfg = currentSettings) {
  try {
    const enabled = Boolean(cfg.auto_launch ?? cfg.startup_with_windows);
    const loginOpts =
      app.isPackaged && enabled
        ? { openAtLogin: true, args: ["--background"] }
        : { openAtLogin: enabled };
    app.setLoginItemSettings(loginOpts);
  } catch {
    // ignore
  }
}

let currentSettings = {
  incognito: false,
  mic_muted: false,
  gaming_mode: false,
  dynamic_island: true,
  startup_with_windows: true,
  auto_launch: true,
  background_mode: true,
  hotkeys: {
    toggle_window: "CommandOrControl+Shift+H",
    wake: "CommandOrControl+Shift+Space",
    silent_ask: "Alt+Shift+S",
    incognito: "CommandOrControl+Shift+P",
    mute_mic: "CommandOrControl+Shift+M",
    gaming_mode: "CommandOrControl+Shift+G",
  },
};

function makeFallbackTrayIcon() {
  const size = 32;
  const buf = Buffer.alloc(size * size * 4);
  const cx = size / 2;
  const cy = size / 2;
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const dx = x - cx + 0.5;
      const dy = y - cy + 0.5;
      const d = Math.sqrt(dx * dx + dy * dy);
      const off = (y * size + x) * 4;
      if (d <= 14) {
        const t = d / 14;
        buf[off] = Math.round(35 + (1 - t) * 80);
        buf[off + 1] = Math.round(170 + (1 - t) * 75);
        buf[off + 2] = Math.round(245);
        buf[off + 3] = d > 12.5 ? Math.round((14 - d) * 170) : 255;
      } else {
        buf[off + 3] = 0;
      }
    }
  }
  return nativeImage.createFromBuffer(buf, { width: size, height: size });
}

function getAppIcon() {
  const iconPath = path.join(__dirname, "..", "assets", "soony-icon.png");
  const img = nativeImage.createFromPath(iconPath);
  return img.isEmpty() ? makeFallbackTrayIcon() : img;
}

function viewUrl(viewName) {
  if (useViteServer) {
    return `${VITE_DEV_URL}/?view=${viewName}`;
  }
  const distFile = path.join(__dirname, "..", "dist", "index.html");
  return `file://${distFile.replace(/\\/g, "/")}?view=${viewName}`;
}

function checkViteRunning() {
  return new Promise((resolve) => {
    const req = http.get(VITE_DEV_URL, { timeout: 400 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

function apiRequest(method, apiPath, bodyObj = null, overrideUrl = null, overrideToken = null) {
  return new Promise((resolve) => {
    const payload = bodyObj ? JSON.stringify(bodyObj) : null;
    const base = overrideUrl || backendUrl;
    const tok = overrideToken !== null ? overrideToken : apiToken;
    const headers = {};
    if (tok) {
      headers["X-Soony-Token"] = tok;
    }
    if (payload) {
      headers["Content-Type"] = "application/json";
      headers["Content-Length"] = Buffer.byteLength(payload);
    }

    const req = http.request(
      `${base}${apiPath}`,
      {
        method,
        headers,
        timeout: 2500,
      },
      (res) => {
        let data = "";
        res.on("data", (c) => (data += c));
        res.on("end", () => {
          try {
            resolve({ status: res.statusCode, data: JSON.parse(data) });
          } catch {
            resolve({ status: res.statusCode, data: null });
          }
        });
      }
    );
    req.on("error", () => resolve({ status: 0, data: null }));
    req.on("timeout", () => {
      req.destroy();
      resolve({ status: 0, data: null });
    });
    if (payload) req.write(payload);
    req.end();
  });
}

async function tryReuseHealthyInstance() {
  const meta = readRuntimeMetadata();
  const candidates = [];
  if (meta && Number(meta.port) > 0) {
    candidates.push({
      port: Number(meta.port),
      token: String(meta.token || "").trim(),
    });
  }
  candidates.push({
    port: DEFAULT_PORT,
    token: (process.env.SOONY_API_TOKEN || "").trim() || readPersistedToken(),
  });

  for (const cand of candidates) {
    const url = `http://127.0.0.1:${cand.port}`;
    const ping = await apiRequest("GET", "/health", null, url, cand.token);
    if (ping.status === 200 && ping.data && ("phase" in ping.data || "ram_budget_mb" in ping.data)) {
      if (cand.token) {
        const authCheck = await apiRequest("GET", "/settings", null, url, cand.token);
        if (authCheck.status === 200) {
          setBackendTarget(cand.port, cand.token);
          return true;
        }
      } else {
        setBackendTarget(cand.port, "");
        return true;
      }
    }
  }
  return false;
}

async function ensureBackendRunning() {
  if (await tryReuseHealthyInstance()) {
    return;
  }

  const defaultFree = await isPortAvailable(DEFAULT_PORT);
  const chosenPort = defaultFree ? DEFAULT_PORT : await reserveFreePort();
  const generatedToken =
    (process.env.SOONY_API_TOKEN || "").trim() || crypto.randomBytes(24).toString("hex");
  setBackendTarget(chosenPort, generatedToken);

  const spawnEnv = {
    ...process.env,
    SOONY_PORT: String(chosenPort),
    SOONY_API_TOKEN: generatedToken,
    SOONY_ELECTRON_PID: String(process.pid),
    PYTHONIOENCODING: "utf-8",
  };

  if (app.isPackaged) {
    const packagedBackendDir = path.join(process.resourcesPath, "backend");
    const packagedExe = path.join(packagedBackendDir, "soony-backend.exe");
    if (fs.existsSync(packagedExe)) {
      backendProc = spawn(packagedExe, ["--port", String(chosenPort)], {
        cwd: packagedBackendDir,
        env: spawnEnv,
        windowsHide: true,
        stdio: ["ignore", "pipe", "pipe"],
      });
    }
  } else {
    const backendDir = path.join(__dirname, "..", "..", "backend");
    const uvExe = path.join(process.env.USERPROFILE || "", ".local", "bin", "uv.exe");
    const pythonVenv = path.join(backendDir, ".venv", "Scripts", "python.exe");
    const hasRunServer = fs.existsSync(path.join(backendDir, "run_server.py"));

    const cmd = fs.existsSync(pythonVenv) ? pythonVenv : uvExe;
    const args = fs.existsSync(pythonVenv)
      ? hasRunServer
        ? ["run_server.py", "--port", String(chosenPort)]
        : ["-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", String(chosenPort)]
      : hasRunServer
      ? ["run", "python", "run_server.py", "--port", String(chosenPort)]
      : ["run", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", String(chosenPort)];

    backendProc = spawn(cmd, args, {
      cwd: backendDir,
      env: spawnEnv,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });
  }

  if (backendProc) {
    let stdoutBuf = "";
    backendProc.stdout?.on("data", (chunk) => {
      stdoutBuf += String(chunk || "");
      const m = stdoutBuf.match(/SOONY_READY\s+port=(\d+)/);
      if (m) {
        setBackendTarget(Number(m[1]), generatedToken);
      }
      if (stdoutBuf.length > 4096) {
        stdoutBuf = stdoutBuf.slice(-1024);
      }
    });
    // Drain stderr continuously so pipe buffers never block child process
    backendProc.stderr?.on("data", () => {});
  }

  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 350));
    const meta = readRuntimeMetadata();
    if (meta && Number(meta.port) > 0 && meta.token === generatedToken) {
      setBackendTarget(Number(meta.port), generatedToken);
    }
    const check = await apiRequest("GET", "/health");
    if (check.status === 200) break;
  }
}

function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1160,
    height: 760,
    minWidth: 920,
    minHeight: 640,
    frame: false,
    show: false,
    icon: getAppIcon(),
    backgroundColor: "#0c1324",
    webPreferences: baseWebPreferences({ backgroundThrottling: true }),
  });
  hardenWindow(mainWindow);

  mainWindow.loadURL(viewUrl("dashboard"));
  mainWindow.once("ready-to-show", () => {
    if (!process.argv.includes("--background")) {
      mainWindow.show();
    }
  });

  mainWindow.on("minimize", () => {
    ensureOrbTopmost(false);
  });

  mainWindow.on("hide", () => {
    ensureOrbTopmost(false);
  });

  mainWindow.on("close", (e) => {
    if (!isQuitting && currentSettings.background_mode !== false) {
      e.preventDefault();
      mainWindow.hide();
      ensureOrbTopmost(false);
      return;
    }
    if (!isQuitting) {
      e.preventDefault();
      quitApplication();
    }
  });
}

function createEdgeGlowWindow() {
  return null;
}

function createOrbWindow() {
  if (orbWindow && !orbWindow.isDestroyed()) return orbWindow;
  const primary = screen.getPrimaryDisplay().workArea;
  const w = Math.max(360, lastOrbDims.width || 380);
  const h = Math.max(66, lastOrbDims.height || 68);
  lastOrbDims = { width: w, height: h };
  orbWindow = new BrowserWindow({
    x: Math.round(primary.x + (primary.width - w) / 2),
    y: primary.y + 8,
    width: w,
    height: h,
    minWidth: 220,
    maxWidth: 520,
    minHeight: 48,
    maxHeight: 260,
    transparent: true,
    frame: false,
    skipTaskbar: true,
    resizable: true,
    maximizable: false,
    minimizable: false,
    fullscreenable: false,
    hasShadow: false,
    alwaysOnTop: true,
    show: currentSettings.dynamic_island !== false,
    webPreferences: baseWebPreferences({ backgroundThrottling: true }),
  });
  hardenWindow(orbWindow);
  orbWindow.setAlwaysOnTop(true, "screen-saver");
  try {
    orbWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  } catch {
    // ignore on older OS builds
  }
  orbWindow.loadURL(viewUrl("orb"));
  return orbWindow;
}

function ensureOrbTopmost(forceShow = true) {
  if (currentSettings.dynamic_island === false && !forceShow) return;
  const win = createOrbWindow();
  if (!win || win.isDestroyed()) return;
  try {
    win.setAlwaysOnTop(true, "screen-saver");
    win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    if (forceShow && !win.isVisible()) {
      win.showInactive();
    }
    if (win.isVisible()) {
      win.moveTop();
    }
  } catch {
    // ignore
  }
}

function createSilentAskWindow() {
  if (silentAskWindow && !silentAskWindow.isDestroyed()) return silentAskWindow;
  const primary = screen.getPrimaryDisplay().workArea;
  const w = 700;
  const h = 210;
  silentAskWindow = new BrowserWindow({
    x: Math.round(primary.x + (primary.width - w) / 2),
    y: Math.round(primary.y + primary.height * 0.24),
    width: w,
    height: h,
    transparent: true,
    frame: false,
    skipTaskbar: true,
    resizable: false,
    hasShadow: false,
    alwaysOnTop: true,
    show: false,
    webPreferences: baseWebPreferences(),
  });
  hardenWindow(silentAskWindow);
  silentAskWindow.setAlwaysOnTop(true, "screen-saver");
  silentAskWindow.loadURL(viewUrl("silent-ask"));
  silentAskWindow.on("blur", () => {
    if (silentAskWindow && silentAskWindow.isVisible()) {
      silentAskWindow.hide();
    }
  });
  return silentAskWindow;
}

function updateEdgeGlowForPhase(phase) {
  if (edgeGlowDestroyTimer) {
    clearTimeout(edgeGlowDestroyTimer);
    edgeGlowDestroyTimer = null;
  }
  if (edgeGlowWindow && !edgeGlowWindow.isDestroyed()) {
    edgeGlowWindow.close();
    edgeGlowWindow = null;
  }
  if (phase && phase !== "standby") {
    ensureOrbTopmost(true);
  }
}

function applyOrbWindowBounds(targetX, targetY, targetW, targetH) {
  if (!orbWindow || orbWindow.isDestroyed()) return;
  const w = Math.max(220, Math.min(520, Math.round(targetW)));
  const h = Math.max(48, Math.min(260, Math.round(targetH)));
  const x = Math.round(targetX);
  const y = Math.round(targetY);
  try {
    if (!orbWindow.isResizable()) {
      orbWindow.setResizable(true);
    }
    orbWindow.setMinimumSize(220, 48);
    orbWindow.setMaximumSize(520, 260);
    orbWindow.setBounds({ x, y, width: w, height: h }, false);
    orbWindow.setContentSize(w, h);
  } catch {
    try {
      orbWindow.setBounds({ x, y, width: w, height: h });
    } catch {
      // ignore
    }
  }
}

function updateOrbLayout(settings) {
  if (!orbWindow || orbWindow.isDestroyed()) return;
  const showOrb = settings.dynamic_island !== false;
  if (!showOrb) {
    orbWindow.hide();
    return;
  }
  const cur = orbWindow.getBounds();
  const display = screen.getDisplayMatching(cur).workArea || screen.getPrimaryDisplay().workArea;
  if (settings.gaming_mode) {
    const hudW = 248;
    const hudH = 56;
    const hudX =
      settings.hud_position === "top-right"
        ? display.x + display.width - hudW - 14
        : display.x + 14;
    applyOrbWindowBounds(hudX, display.y + 14, hudW, hudH);
  } else {
    const w = Math.max(380, Math.min(520, lastOrbDims.width || 380));
    const h = Math.max(68, Math.min(260, lastOrbDims.height || 68));
    const nx = Math.max(
      display.x + 8,
      Math.min(display.x + display.width - w - 8, Math.round(display.x + (display.width - w) / 2))
    );
    const ny = Math.max(display.y + 4, Math.min(display.y + display.height - h - 8, cur.y || display.y + 8));
    applyOrbWindowBounds(nx, ny, w, h);
  }
  if (!orbWindow.isVisible()) orbWindow.showInactive();
}

function toggleSilentAsk() {
  const win = createSilentAskWindow();
  if (win.isVisible()) {
    win.hide();
    return;
  }
  const cursor = screen.getCursorScreenPoint();
  const wa = screen.getDisplayNearestPoint(cursor).workArea;
  win.setBounds({
    x: Math.round(wa.x + (wa.width - 700) / 2),
    y: Math.round(wa.y + wa.height * 0.22),
    width: 700,
    height: 210,
  });
  win.show();
  win.focus();
}

function registerHotkeys() {
  globalShortcut.unregisterAll();
  const hk = currentSettings.hotkeys || {};

  const tryReg = (combo, fn) => {
    if (!combo || combo === "Escape") return;
    try {
      globalShortcut.register(combo, fn);
    } catch {
      // Ignore invalid/taken shortcut gracefully
    }
  };

  tryReg(hk.toggle_window || "CommandOrControl+Shift+H", () => {
    if (!mainWindow) return;
    if (mainWindow.isVisible()) {
      mainWindow.hide();
    } else {
      mainWindow.show();
      mainWindow.focus();
    }
  });
  tryReg(hk.wake || "CommandOrControl+Shift+Space", () => apiRequest("POST", "/voice/wake"));
  tryReg(hk.silent_ask || "Alt+Shift+S", () => toggleSilentAsk());
  tryReg(hk.incognito || "CommandOrControl+Shift+P", () =>
    apiRequest("PATCH", "/settings", { incognito: !currentSettings.incognito })
  );
  tryReg(hk.mute_mic || "CommandOrControl+Shift+M", () => apiRequest("POST", "/voice/mute"));
  tryReg(hk.gaming_mode || "CommandOrControl+Shift+G", () =>
    apiRequest("PATCH", "/settings", { gaming_mode: !currentSettings.gaming_mode })
  );
}

function createTray() {
  tray = new Tray(getAppIcon());
  tray.setToolTip("Soony · سوني — مساعدك الذكي");
  const rebuildMenu = () =>
    Menu.buildFromTemplate([
      {
        label: "فتح لوحة سوني (Soony)",
        click: () => {
          mainWindow?.show();
          mainWindow?.focus();
        },
      },
      {
        label: "إخفاء في الخلفية (System Tray)",
        click: () => {
          mainWindow?.hide();
          ensureOrbTopmost(false);
        },
      },
      {
        label: "نادي سوني صوتياً",
        click: () => apiRequest("POST", "/voice/wake"),
      },
      {
        label: "إظهار/إخفاء الجزيرة العائمة",
        click: () => {
          if (orbWindow && !orbWindow.isDestroyed()) {
            orbWindow.isVisible() ? orbWindow.hide() : orbWindow.showInactive();
          }
        },
      },
      {
        label: "السؤال الصامت (Alt+Shift+S)",
        click: () => toggleSilentAsk(),
      },
      { type: "separator" },
      {
        label: currentSettings.mic_muted ? "فتح المايك" : "كتم المايك",
        click: () => apiRequest("POST", "/voice/mute"),
      },
      {
        label: currentSettings.incognito ? "إيقاف الوضع الخفي" : "تفعيل الوضع الخفي",
        click: () =>
          apiRequest("PATCH", "/settings", { incognito: !currentSettings.incognito }),
      },
      { type: "separator" },
      {
        label: "خروج نهائي (إغلاق سوني)",
        click: () => {
          quitApplication();
        },
      },
    ]);

  tray.setContextMenu(rebuildMenu());
  tray.on("click", () => {
    if (!mainWindow) return;
    if (mainWindow.isVisible()) {
      mainWindow.focus();
    } else {
      mainWindow.show();
    }
  });
  return rebuildMenu;
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (!mainWindow.isVisible()) mainWindow.show();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    useViteServer = await checkViteRunning();
    await ensureBackendRunning();

    // Register runtime:config synchronously BEFORE creating any BrowserWindow
    ipcMain.on("runtime:config", (ev) => {
      ev.returnValue = {
        apiBase: backendUrl,
        wsBase: backendWsUrl,
        apiToken,
        port: backendPort,
        appVersion,
      };
    });

    const res = await apiRequest("GET", "/settings");
    if (res.data) {
      currentSettings = { ...currentSettings, ...res.data };
      applyLoginItemSettings(currentSettings);
    }

    createMainWindow();
    createOrbWindow();
    const rebuildTray = createTray();
    registerHotkeys();

    const syncRuntimeSettings = (next) => {
      if (!next || typeof next !== "object") return;
      const merged = { ...currentSettings, ...next };
      if ("auto_launch" in next && !("startup_with_windows" in next)) {
        merged.startup_with_windows = Boolean(next.auto_launch);
      } else if ("startup_with_windows" in next && !("auto_launch" in next)) {
        merged.auto_launch = Boolean(next.startup_with_windows);
      }
      currentSettings = merged;
      applyLoginItemSettings(currentSettings);
      updateOrbLayout(currentSettings);
      if (currentSettings.dynamic_island === false && orbWindow && !orbWindow.isDestroyed()) {
        try {
          orbWindow.hide();
        } catch {
          // ignore
        }
      }
      registerHotkeys();
      tray?.setContextMenu(rebuildTray());
    };

    ipcMain.on("window:minimize", () => mainWindow?.minimize());
    ipcMain.on("window:maximize", () => {
      if (!mainWindow) return;
      mainWindow.isMaximized() ? mainWindow.unmaximize() : mainWindow.maximize();
    });
    ipcMain.on("window:close-to-tray", () => {
      if (!isQuitting && currentSettings.background_mode !== false) {
        mainWindow?.hide();
        ensureOrbTopmost(false);
      } else {
        quitApplication();
      }
    });
    ipcMain.on("window:open-dashboard", () => {
      mainWindow?.show();
      mainWindow?.focus();
    });
    ipcMain.on("window:open-silent-ask", () => toggleSilentAsk());
    ipcMain.on("window:hide-silent-ask", () => silentAskWindow?.hide());
    ipcMain.on("window:open-crop", () => {
      silentAskWindow?.hide();
      const cursor = screen.getCursorScreenPoint();
      const display = screen.getDisplayNearestPoint(cursor);
      if (!cropWindow || cropWindow.isDestroyed()) {
        cropWindow = new BrowserWindow({
          x: display.bounds.x,
          y: display.bounds.y,
          width: display.bounds.width,
          height: display.bounds.height,
          transparent: true,
          frame: false,
          skipTaskbar: true,
          alwaysOnTop: true,
          show: false,
          webPreferences: baseWebPreferences(),
        });
        hardenWindow(cropWindow);
        cropWindow.setAlwaysOnTop(true, "screen-saver");
        cropWindow.loadURL(viewUrl("crop"));
      }
      cropWindow.setBounds(display.bounds);
      cropWindow.show();
      cropWindow.focus();
    });
    ipcMain.on("window:hide-crop", () => cropWindow?.hide());
    ipcMain.on("confirm:show", () => {
      const wa = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea;
      if (!confirmWindow || confirmWindow.isDestroyed()) {
        confirmWindow = new BrowserWindow({
          x: Math.round(wa.x + (wa.width - 520) / 2),
          y: Math.round(wa.y + wa.height * 0.25),
          width: 520,
          height: 260,
          transparent: true,
          frame: false,
          skipTaskbar: true,
          alwaysOnTop: true,
          show: false,
          webPreferences: baseWebPreferences(),
        });
        hardenWindow(confirmWindow);
        confirmWindow.setAlwaysOnTop(true, "screen-saver");
        confirmWindow.loadURL(viewUrl("confirm"));
      }
      confirmWindow.setBounds({
        x: Math.round(wa.x + (wa.width - 520) / 2),
        y: Math.round(wa.y + wa.height * 0.25),
        width: 520,
        height: 260,
      });
      confirmWindow.show();
      confirmWindow.focus();
    });
    ipcMain.on("confirm:hide", () => confirmWindow?.hide());
    ipcMain.on("phase:sync", (_ev, phase) => updateEdgeGlowForPhase(phase));
    ipcMain.on("orb:move", (_ev, { x, y }) => {
      if (orbWindow && !orbWindow.isDestroyed()) {
        orbWindow.setPosition(Math.round(x), Math.round(y));
      }
    });
    ipcMain.on("orb:hide", () => orbWindow?.hide());
    ipcMain.on("orb:show", () => ensureOrbTopmost(true));

    // Direct main-process backend phase listener with token & exponential backoff
    if (typeof WebSocket !== "undefined") {
      let wsAttempt = 0;
      const WS_DELAYS = [1000, 2000, 4000, 8000, 15000, 30000];
      const connectMainWs = () => {
        if (isQuitting) return;
        try {
          const wsTarget = apiToken
            ? `${backendWsUrl}?token=${encodeURIComponent(apiToken)}`
            : backendWsUrl;
          const ws = new WebSocket(wsTarget);
          ws.addEventListener("open", () => {
            wsAttempt = 0;
          });
          ws.addEventListener("message", (ev) => {
            try {
              const msg = JSON.parse(String(ev.data || ""));
              if (msg?.type === "phase" && msg?.payload?.phase) {
                const ph = msg.payload.phase;
                updateEdgeGlowForPhase(ph);
                if (ph !== "standby") {
                  ensureOrbTopmost(true);
                } else if (
                  currentSettings.dynamic_island === false &&
                  orbWindow &&
                  !orbWindow.isDestroyed()
                ) {
                  orbWindow.hide();
                }
              } else if (msg?.type === "settings" && msg?.payload) {
                syncRuntimeSettings(msg.payload);
              } else if (msg?.type === "app_quit") {
                quitApplication();
              }
            } catch {
              // ignore
            }
          });
          ws.addEventListener("close", () => {
            if (!isQuitting) {
              const delay = WS_DELAYS[Math.min(wsAttempt, WS_DELAYS.length - 1)];
              wsAttempt += 1;
              setTimeout(connectMainWs, delay);
            }
          });
          ws.addEventListener("error", () => {
            try {
              ws.close();
            } catch {
              // ignore
            }
          });
        } catch {
          if (!isQuitting) {
            const delay = WS_DELAYS[Math.min(wsAttempt, WS_DELAYS.length - 1)];
            wsAttempt += 1;
            setTimeout(connectMainWs, delay);
          }
        }
      };
      connectMainWs();
    }

    ipcMain.on("orb:resize", (_ev, dims) => {
      if (!orbWindow || orbWindow.isDestroyed() || currentSettings.gaming_mode) return;
      const w = Math.max(260, Math.min(520, Math.round(Number(dims?.width) || 380)));
      const h = Math.max(60, Math.min(260, Math.round(Number(dims?.height) || 68)));
      const cur = orbWindow.getBounds();
      const display = screen.getDisplayMatching(cur).workArea || screen.getPrimaryDisplay().workArea;
      const centerX = cur.x + cur.width / 2;
      const nx = Math.max(
        display.x + 8,
        Math.min(display.x + display.width - w - 8, Math.round(centerX - w / 2))
      );
      const ny = Math.max(
        display.y + 4,
        Math.min(display.y + display.height - h - 8, cur.y)
      );
      lastOrbDims = { width: w, height: h };
      applyOrbWindowBounds(nx, ny, w, h);
    });
    ipcMain.on("settings:sync", (_ev, next) => {
      syncRuntimeSettings(next);
    });
    ipcMain.on("app:quit", () => {
      quitApplication();
    });
    ipcMain.on("reminder:notify", (_ev, title) => {
      try {
        if (Notification.isSupported()) {
          const n = new Notification({
            title: "تذكير من سوني (Soony)",
            body: String(title || "حان موعد التذكير"),
            icon: getAppIcon(),
          });
          n.on("click", () => {
            mainWindow?.show();
            mainWindow?.focus();
          });
          n.show();
        }
      } catch {
        // ignore
      }
    });
    ipcMain.on("shell:open", (_ev, targetPath) => {
      const p = String(targetPath || "").trim();
      if (!p || /^[a-z]+:\/\//i.test(p)) return;
      const resolved = path.resolve(p);
      if (fs.existsSync(resolved)) {
        shell.openPath(resolved);
      }
    });
    ipcMain.on("shell:reveal", (_ev, targetPath) => {
      const p = String(targetPath || "").trim();
      if (!p || /^[a-z]+:\/\//i.test(p)) return;
      const resolved = path.resolve(p);
      if (fs.existsSync(resolved)) {
        shell.showItemInFolder(resolved);
      }
    });
    ipcMain.on("shell:open-external", (_ev, rawUrl) => {
      if (isAllowedExternalUrl(rawUrl)) {
        shell.openExternal(String(rawUrl)).catch(() => {});
      }
    });

    // Background startup check for newer releases
    updateCheckTimer = setTimeout(async () => {
      if (isQuitting) return;
      const upd = await apiRequest("GET", "/app/check-updates");
      if (upd.status === 200 && upd.data?.update_available && Notification.isSupported()) {
        try {
          const n = new Notification({
            title: `تحديث جديد لـ سوني (v${upd.data.latest_version})`,
            body: String(upd.data.message || "يتوفر إصدار أحدث على GitHub Releases"),
            icon: getAppIcon(),
          });
          n.on("click", () => {
            if (isAllowedExternalUrl(upd.data.release_url)) {
              shell.openExternal(upd.data.release_url).catch(() => {});
            } else {
              mainWindow?.show();
              mainWindow?.focus();
            }
          });
          n.show();
        } catch {
          // ignore notification error
        }
      }
    }, 4500);

    // Report Electron combined RAM working set every 15 seconds (never lock Electron/GPU into 1% CPU cap)
    let lastCacheClearAt = 0;
    const CACHE_CLEAR_COOLDOWN_MS = 120000;
    telemetryTimer = setInterval(() => {
      const metrics = app.getAppMetrics();
      const totalKb = metrics.reduce((acc, m) => acc + (m.memory?.workingSetSize || 0), 0);
      const totalMb = Math.round((totalKb / 1024) * 10) / 10;
      apiRequest("POST", "/telemetry/electron", {
        electron_rss_mb: totalMb,
      }).then((res) => {
        const now = Date.now();
        if (
          (totalMb >= 740 || (res && res.data && res.data.trim_memory === true)) &&
          now - lastCacheClearAt >= CACHE_CLEAR_COOLDOWN_MS
        ) {
          lastCacheClearAt = now;
          for (const win of BrowserWindow.getAllWindows()) {
            try {
              if (!win.isDestroyed() && win.webContents?.session) {
                win.webContents.session.clearCache().catch(() => {});
              }
            } catch {
              // ignore
            }
          }
        }
        if (res && res.data && res.data.app_quitting) {
          quitApplication();
        }
      });
    }, 15000);
  });

  app.on("window-all-closed", (e) => {
    if (!isQuitting && currentSettings.background_mode !== false) {
      e.preventDefault();
      return;
    }
    if (!isQuitting) {
      quitApplication();
    }
  });
}
