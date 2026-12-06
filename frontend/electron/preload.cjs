const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("soonyDesktop", {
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
  quitApp: () => ipcRenderer.send("app:quit"),
});
