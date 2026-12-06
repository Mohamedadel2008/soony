const fs = require("fs");
const path = require("path");

/**
 * Ensures the packaged Python backend binary exists before electron-builder bundles extraResources.
 */
exports.default = async function beforePack(context) {
  const frontendDir = context && context.appDir ? context.appDir : path.resolve(__dirname, "..");
  const repoRoot = path.resolve(frontendDir, "..");
  const backendExe = path.join(repoRoot, "backend", "dist", "soony-backend", "soony-backend.exe");

  if (!fs.existsSync(backendExe)) {
    throw new Error(
      `[Soony beforePack] Missing packaged backend binary: ${backendExe}\n` +
        "Run backend PyInstaller build or scripts/build_all.ps1 first.\n" +
        "Example: backend\\.venv\\Scripts\\pyinstaller.exe -y backend\\soony-backend.spec"
    );
  }

  const stat = fs.statSync(backendExe);
  if (!stat.isFile() || stat.size < 1024) {
    throw new Error(
      `[Soony beforePack] Invalid backend binary (${stat.size} bytes): ${backendExe}\n` +
        "Run backend PyInstaller build or scripts/build_all.ps1 first."
    );
  }
};
