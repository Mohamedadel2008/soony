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
const { spawn } = require("child_process");

// Enforce strict memory and raster caps to keep total Soony RAM well below 1 GB and CPU < 1%
app.commandLine.appendSwitch("js-flags", "--max-old-space-size=96");
app.commandLine.appendSwitch("num-raster-threads", "1");
app.commandLine.appendSwitch("renderer-process-limit", "2");
app.commandLine.appendSwitch("disable-gpu-shader-disk-cache");
app.commandLine.appendSwitch("proxy-bypass-list", "127.0.0.1;localhost;<local>");

const BACKEND_URL = "http://127.0.0.1:8765";
const VITE_DEV_URL = "http://127.0.0.1:5179";
const fs = require("fs");
let useViteServer = false;

let mainWindow = null;
let edgeGlowWindow = null;
let edgeGlowDestroyTimer = null;
let orbWindow = null;
let silentAskWindow = null;
let confirmWindow = null;
let cropWindow = null;
let tray = null;
let backendProc = null;
let telemetryTimer = null;
let isQuitting = false;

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
        // Cyan-indigo glowing orb icon
        buf[off] = Math.round(35 + (1 - t) * 80); // R
        buf[off + 1] = Math.round(170 + (1 - t) * 75); // G
        buf[off + 2] = Math.round(245); // B
        buf[off + 3] = d > 12.5 ? Math.round((14 - d) * 170) : 255; // A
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

function apiRequest(method, apiPath, bodyObj = null) {
  return new Promise((resolve) => {
    const payload = bodyObj ? JSON.stringify(bodyObj) : null;
    const req = http.request(
      `${BACKEND_URL}${apiPath}`,
      {
        method,
        headers: payload
          ? {
              "Content-Type": "application/json",
              "Content-Length": Buffer.byteLength(payload),
            }
          : {},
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

async function ensureBackendRunning() {
  const ping = await apiRequest("GET", "/health");
  if (ping.status === 200) {
    return;
  }

  if (app.isPackaged) {
    const packagedBackendDir = path.join(process.resourcesPath, "backend");
    const packagedExe = path.join(packagedBackendDir, "soony-backend.exe");
    if (fs.existsSync(packagedExe)) {
      backendProc = spawn(packagedExe, [], {
        cwd: packagedBackendDir,
        windowsHide: true,
        stdio: "ignore",
      });
    }
  } else {
    const backendDir = path.join(__dirname, "..", "..", "backend");
    const uvExe = path.join(process.env.USERPROFILE || "", ".local", "bin", "uv.exe");
    const pythonVenv = path.join(backendDir, ".venv", "Scripts", "python.exe");

    const cmd = fs.existsSync(pythonVenv) ? pythonVenv : uvExe;
    const args = fs.existsSync(pythonVenv)
      ? ["-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8765"]
      : ["run", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8765"];

    backendProc = spawn(cmd, args, {
      cwd: backendDir,
      windowsHide: true,
      stdio: "ignore",
    });
  }

  for (let i = 0; i < 30; i++) {
    await new Promise((r) => setTimeout(r, 400));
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
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: true,
    },
  });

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
  const w = 360;
  const h = 62;
  orbWindow = new BrowserWindow({
    x: Math.round(primary.x + (primary.width - w) / 2),
    y: primary.y + 8,
    width: w,
    height: h,
    transparent: true,
    frame: false,
    skipTaskbar: true,
    resizable: false,
    hasShadow: false,
    alwaysOnTop: true,
    show: currentSettings.dynamic_island !== false,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: false,
    },
  });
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
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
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

function updateOrbLayout(settings) {
  if (!orbWindow || orbWindow.isDestroyed()) return;
  const showOrb = settings.dynamic_island !== false;
  if (!showOrb) {
    orbWindow.hide();
    return;
  }
  const display = screen.getPrimaryDisplay().workArea;
  if (settings.gaming_mode) {
    const hudW = 230;
    const hudX =
      settings.hud_position === "top-right"
        ? display.x + display.width - hudW - 14
        : display.x + 14;
    orbWindow.setBounds({ x: Math.round(hudX), y: display.y + 14, width: hudW, height: 50 });
  } else {
    orbWindow.setBounds({
      x: Math.round(display.x + (display.width - 310) / 2),
      y: display.y + 8,
      width: 310,
      height: 62,
    });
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
          webPreferences: {
            preload: path.join(__dirname, "preload.cjs"),
            contextIsolation: true,
            nodeIntegration: false,
          },
        });
        cropWindow.setAlwaysOnTop(true, "screen-saver");
        cropWindow.loadURL(viewUrl("crop"));
      }
      cropWindow.setBounds(display.bounds);
      cropWindow.show();
      cropWindow.focus();
    });
    ipcMain.on("window:hide-crop", () => cropWindow?.hide());
    ipcMain.on("confirm:show", (_ev, payload) => {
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
          webPreferences: {
            preload: path.join(__dirname, "preload.cjs"),
            contextIsolation: true,
            nodeIntegration: false,
          },
        });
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

    // Direct main-process backend phase listener: guarantees Island pops on top even if mainWindow is minimized/hidden to tray
    if (typeof WebSocket !== "undefined") {
      const connectMainWs = () => {
        if (isQuitting) return;
        try {
          const ws = new WebSocket("ws://127.0.0.1:8765/ws");
          ws.addEventListener("message", (ev) => {
            try {
              const msg = JSON.parse(String(ev.data || ""));
              if (msg?.type === "phase" && msg?.payload?.phase) {
                const ph = msg.payload.phase;
                updateEdgeGlowForPhase(ph);
                if (ph !== "standby") {
                  ensureOrbTopmost(true);
                } else if (currentSettings.dynamic_island === false && orbWindow && !orbWindow.isDestroyed()) {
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
            if (!isQuitting) setTimeout(connectMainWs, 3000);
          });
          ws.addEventListener("error", () => {
            try {
              ws.close();
            } catch {
              // ignore
            }
          });
        } catch {
          if (!isQuitting) setTimeout(connectMainWs, 3000);
        }
      };
      connectMainWs();
    }
    ipcMain.on("orb:resize", (_ev, dims) => {
      if (!orbWindow || orbWindow.isDestroyed() || currentSettings.gaming_mode) return;
      const w = Math.max(240, Math.min(460, Math.round(Number(dims?.width) || 310)));
      const h = Math.max(54, Math.min(180, Math.round(Number(dims?.height) || 62)));
      const display = screen.getPrimaryDisplay().workArea;
      const cur = orbWindow.getBounds();
      const nx = Math.max(display.x, Math.min(display.x + display.width - w, Math.round(cur.x + (cur.width - w) / 2)));
      orbWindow.setBounds({ x: nx, y: cur.y, width: w, height: h });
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
      if (targetPath) shell.openPath(String(targetPath));
    });
    ipcMain.on("shell:reveal", (_ev, targetPath) => {
      if (targetPath) shell.showItemInFolder(String(targetPath));
    });

    // Report true Electron combined RAM working set every 5 seconds
    telemetryTimer = setInterval(() => {
      const metrics = app.getAppMetrics();
      const totalKb = metrics.reduce((acc, m) => acc + (m.memory?.workingSetSize || 0), 0);
      apiRequest("POST", "/telemetry/electron", {
        electron_rss_mb: Math.round((totalKb / 1024) * 10) / 10,
      }).then((res) => {
        if (res && res.data && res.data.app_quitting) {
          quitApplication();
        }
      });
    }, 8000);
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

  app.on("will-quit", () => {
    globalShortcut.unregisterAll();
    killBackendProcess();
  });
}
