const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");

function buildBackendIfMissingOrRequested(repoRoot, backendExe) {
  const forceRebuild = process.env.SOONY_REBUILD_BACKEND === "1";
  if (!forceRebuild && fs.existsSync(backendExe) && fs.statSync(backendExe).size >= 1024) {
    return;
  }

  const backendDir = path.join(repoRoot, "backend");
  const specPath = path.join(backendDir, "soony-backend.spec");
  if (!fs.existsSync(specPath)) {
    throw new Error(`[Soony beforePack] Missing PyInstaller spec file: ${specPath}`);
  }

  const venvPyInstaller = path.join(backendDir, ".venv", "Scripts", "pyinstaller.exe");
  const commands = [];
  if (fs.existsSync(venvPyInstaller)) {
    commands.push([venvPyInstaller, ["-y", specPath]]);
  }
  commands.push(["uv", ["run", "--project", backendDir, "pyinstaller", "-y", specPath]]);
  commands.push(["pyinstaller", ["-y", specPath]]);

  let lastErr = null;
  for (const [cmd, args] of commands) {
    try {
      console.log(`[Soony beforePack] Building backend standalone via ${cmd}...`);
      execFileSync(cmd, args, { cwd: backendDir, stdio: "inherit" });
      if (fs.existsSync(backendExe) && fs.statSync(backendExe).size >= 1024) {
        return;
      }
    } catch (err) {
      lastErr = err;
    }
  }

  throw new Error(
    `[Soony beforePack] Could not find or build ${backendExe}.\n` +
      `Ensure Python/.venv or 'uv' with PyInstaller is installed in backend/ (${lastErr ? lastErr.message : "unknown error"}).`
  );
}

/**
 * Automatically builds the standalone Python backend if absent, then verifies it before electron-builder packs extraResources.
 */
exports.default = async function beforePack(context) {
  const frontendDir = context && context.appDir ? context.appDir : path.resolve(__dirname, "..");
  const repoRoot = path.resolve(frontendDir, "..");
  const backendExe = path.join(repoRoot, "backend", "dist", "soony-backend", "soony-backend.exe");

  buildBackendIfMissingOrRequested(repoRoot, backendExe);

  const stat = fs.statSync(backendExe);
  if (!stat.isFile() || stat.size < 1024) {
    throw new Error(
      `[Soony beforePack] Invalid backend binary (${stat.size} bytes): ${backendExe}`
    );
  }
};
