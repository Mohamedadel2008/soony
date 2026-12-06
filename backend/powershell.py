"""Full Windows PowerShell execution & interactive console integration."""

from __future__ import annotations

import base64
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def _encode_ps_script(command: str) -> str:
    prelude = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "$OutputEncoding = [System.Text.Encoding]::UTF8;\n"
    )
    script = prelude + command.strip()
    return base64.b64encode(script.encode("utf-16le")).decode("ascii")


def run_powershell_capture(
    command: str,
    cwd: str | None = None,
    timeout: int = 45,
) -> dict[str, Any]:
    """Executes any PowerShell script with UTF-8 output encoding and zero quoting bugs."""
    if sys.platform != "win32":
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": "PowerShell متاح على ويندوز فقط.", "output": "PowerShell متاح على ويندوز فقط."}
    cmd_clean = (command or "").strip()
    if not cmd_clean:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": "الأمر فارغ.", "output": "الأمر فارغ."}

    work_dir = cwd if (cwd and Path(cwd).is_dir()) else None
    encoded = _encode_ps_script(cmd_clean)
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            cwd=work_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(5, min(300, int(timeout))),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stdout = (completed.stdout or "").strip()
        stderr = (completed.stderr or "").strip()
        combined = stdout or stderr or f"انتهى التنفيذ بنجاح (exit={completed.returncode})."
        return {
            "ok": completed.returncode == 0,
            "returncode": int(completed.returncode),
            "stdout": stdout,
            "stderr": stderr,
            "output": combined[:8000],
        }
    except subprocess.TimeoutExpired:
        msg = f"انتهت مهلة تنفيذ أمر PowerShell ({timeout}s)."
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": msg, "output": msg}
    except Exception as exc:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": str(exc), "output": str(exc)}


def open_powershell_visible(command: str = "", cwd: str | None = None) -> dict[str, Any]:
    """Opens a visible interactive PowerShell / Windows Terminal window and optionally runs a command."""
    if sys.platform != "win32":
        return {"ok": False, "text": "PowerShell متاح على ويندوز فقط."}
    work_dir = cwd if (cwd and Path(cwd).is_dir()) else str(Path.home())
    cmd_clean = (command or "").strip()
    wt = shutil.which("wt")
    try:
        if cmd_clean:
            encoded = _encode_ps_script(cmd_clean)
            if wt:
                subprocess.Popen(
                    [wt, "-d", work_dir, "powershell", "-NoProfile", "-NoExit", "-EncodedCommand", encoded],
                    shell=False,
                )
            else:
                subprocess.Popen(
                    ["powershell", "-NoProfile", "-NoExit", "-EncodedCommand", encoded],
                    cwd=work_dir,
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                    shell=False,
                )
            return {"ok": True, "text": f"تم فتح PowerShell أمامك وتشغيل الأمر."}
        if wt:
            subprocess.Popen([wt, "-d", work_dir, "powershell", "-NoProfile"], shell=False)
        else:
            subprocess.Popen(
                ["powershell", "-NoProfile", "-NoExit"],
                cwd=work_dir,
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                shell=False,
            )
        return {"ok": True, "text": f"تم فتح نافذة PowerShell أمامك في {work_dir}."}
    except Exception as exc:
        return {"ok": False, "text": f"تعذر فتح PowerShell: {exc}"}


def run_powershell(command: str) -> dict[str, str]:
    """Compatibility helper returning stdout & stderr."""
    res = run_powershell_capture(command)
    return {"stdout": str(res.get("stdout", "")), "stderr": str(res.get("stderr", ""))}
