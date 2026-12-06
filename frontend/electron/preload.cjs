const { contextBridge, ipcRenderer } = require("electron");

let cachedRuntimeConfig = null;

contextBridge.exposeInMainWorld("soonyDesktop", {
  getRuntimeConfig: () => {
    if (cachedRuntimeConfig && cachedRuntimeConfig.apiBase) {
      return cachedRuntimeConfig;
    }
    try {
      const cfg = ipcRenderer.sendSync("runtime:config");
      if (cfg && typeof cfg === "object" && cfg.apiBase) {
        cachedRuntimeConfig = cfg;
        return cfg;
      }
    } catch {
      // fallback to defaults
    }
    return {
      apiBase: "http://127.0.0.1:8765",
      wsBase: "ws://127.0.0.1:8765/ws",
      apiToken: "",
      port: 8765,
    };
  },
  minimize: () => ipcRenderer.send("window:minimize"),
  maximizeToggle: () => ipcRenderer.send("window:maximize"),
  closeToTray: () => ipcRenderer.send("window:close-to-tray"),
  openDashboard: () => ipcRenderer.send("window:open-dashboard"),
  openSilentAsk: () => ipcRenderer.send("window:open-silent-ask"),
  hideSilentAsk: () => ipcRenderer.send("window:hide-silent-ask"),
  openCrop: () => ipcRenderer.send("window:open-crop"),
  hideCrop: () => ipcRenderer.send("window:hide-crop"),
  showConfirm: (payload) => ipcRenderer.send("confirm:show", payload),
  hideConfirm: () => ipcRenderer.send("confirm:hide"),
  setOrbPosition: (x, y) => ipcRenderer.send("orb:move", { x, y }),
  resizeOrb: (width, height) => ipcRenderer.send("orb:resize", { width, height }),
  hideOrb: () => ipcRenderer.send("orb:hide"),
  showOrb: () => ipcRenderer.send("orb:show"),
  syncPhase: (phase) => ipcRenderer.send("phase:sync", phase),
  syncSettings: (settings) => ipcRenderer.send("settings:sync", settings),
  notifyReminder: (title) => ipcRenderer.send("reminder:notify", title),
  openPath: (targetPath) => ipcRenderer.send("shell:open", targetPath),
  showInFolder: (targetPath) => ipcRenderer.send("shell:reveal", targetPath),
  openExternal: (url) => ipcRenderer.send("shell:open-external", url),
  quitApp: () => ipcRenderer.send("app:quit"),
});
