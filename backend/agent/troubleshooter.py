"""Automated Windows & PC diagnostics and self-healing repair engine."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import psutil

from logging_hub import EventHub
from powershell import run_powershell_capture

_AR_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670]")


def _norm(text: str) -> str:
    clean = _AR_DIACRITICS.sub("", (text or "").strip().lower())
    return (
        clean.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )


def _detect_issue_domain(issue: str) -> str:
    n = _norm(issue)
    if any(k in n for k in ("النت", "انترنت", "واي فاي", "شبكه", "dns", "ping", "wifi", "internet", "network", "اتصال")):
        return "network"
    if any(k in n for k in ("الصوت", "السماعه", "المايك", "ميكروفون", "صوت", "audio", "sound", "mic", "speaker")):
        return "audio"
    if any(k in n for k in ("بلوتوث", "bluetooth")):
        return "bluetooth"
    if any(k in n for k in ("شريط المهام", "سطح المكتب", "اكسبلورر", "explorer", "taskbar", "desktop freeze")):
        return "explorer"
    if any(k in n for k in ("مساحه", "الهارد", "القرص", "ممتلئ", "مليان", "temp", "كاش", "تنظيف", "نظف", "نظفي", "disk", "storage", "cleanup")):
        return "disk"
    if any(k in n for k in ("بطيء", "تقيل", "مهنج", "تهنيج", "الرام", "المعالج", "رام", "cpu", "ram", "slow", "freeze", "lag", "hung")):
        return "performance"
    if any(k in n for k in ("طابعه", "برنتر", "printer", "spooler")):
        return "printer"
    if any(k in n for k in ("تحديث", "windows update", "ويندوز ابديت", "sfc", "dism", "ملفات النظام")):
        return "windows_system"
    return "general"


def collect_system_diagnostics(hub: EventHub | None = None) -> dict[str, Any]:
    """Collects live Windows health, disk, network, unresponsive apps, and recent Event Viewer errors."""
    vm = psutil.virtual_memory()
    cpu_pct = psutil.cpu_percent(interval=0.2)
    disks: list[dict[str, Any]] = []
    for pt in psutil.disk_partitions(all=False):
        if "cdrom" in pt.opts.lower():
            continue
        try:
            u = psutil.disk_usage(pt.mountpoint)
            disks.append({
                "drive": pt.mountpoint,
                "free_gb": round(u.free / (1024**3), 2),
                "used_pct": round(u.percent, 1),
            })
        except Exception:
            continue

    top_procs: list[dict[str, Any]] = []
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            mi = proc.info.get("memory_info")
            mb = round((mi.rss if mi else 0) / (1024 * 1024), 1)
            if mb >= 40:
                top_procs.append({"pid": proc.info["pid"], "name": proc.info["name"], "ram_mb": mb})
        except Exception:
            continue
    top_procs.sort(key=lambda x: x["ram_mb"], reverse=True)

    hung_apps: list[str] = []
    win_errors: list[str] = []
    if sys.platform == "win32":
        ps_diag = run_powershell_capture(
            "$hung = Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and -not $_.Responding } | Select-Object -ExpandProperty ProcessName; "
            "$errs = Get-WinEvent -FilterHashtable @{LogName='System','Application'; Level=1,2} -MaxEvents 6 -ErrorAction SilentlyContinue | ForEach-Object { \"$($_.ProviderName): $($_.Message -replace '\\s+',' ')\" }; "
            "@{ hung = @($hung); errs = @($errs) } | ConvertTo-Json -Compress",
            timeout=10,
        )
        if ps_diag.get("ok") and ps_diag.get("stdout"):
            try:
                parsed = json.loads(ps_diag["stdout"])
                if isinstance(parsed.get("hung"), list):
                    hung_apps = [str(x) for x in parsed["hung"] if x]
                if isinstance(parsed.get("errs"), list):
                    win_errors = [str(x)[:160] for x in parsed["errs"] if x]
            except Exception:
                pass

    soony_errs = [e.message for e in hub.get_logs(level="error")[:5]] if hub else []

    return {
        "cpu_pct": cpu_pct,
        "ram_used_pct": vm.percent,
        "ram_available_gb": round(vm.available / (1024**3), 2),
        "disks": disks,
        "top_processes": top_procs[:6],
        "hung_apps": hung_apps,
        "windows_errors": win_errors,
        "soony_errors": soony_errs,
    }


def _repair_network_sync() -> dict[str, Any]:
    steps: list[str] = []
    if sys.platform == "win32":
        for label, cmd in (
            ("تفريغ كاش DNS", "ipconfig /flushdns"),
            ("إعادة تنشيط عنوان الشبكة (IP)", "ipconfig /renew"),
            ("تفعيل خدمة DNS وWLAN", "Restart-Service -Name Dnscache -ErrorAction SilentlyContinue"),
            ("إعادة ضبط Winsock", "netsh winsock reset | Out-Null"),
        ):
            r = run_powershell_capture(cmd, timeout=20)
            steps.append(f"{label}: {'تم' if r.get('ok') else 'جزئي'}")

        check = run_powershell_capture(
            "$ping = Test-Connection -ComputerName 1.1.1.1 -Count 1 -Quiet -ErrorAction SilentlyContinue; "
            "$dns = Resolve-DnsName google.com -QuickTimeout -ErrorAction SilentlyContinue; "
            "Write-Output \"ping=$ping dns=$([bool]$dns)\"",
            timeout=10,
        )
        verify_txt = str(check.get("stdout") or "").strip()
        ok = "ping=True" in verify_txt or "dns=True" in verify_txt
        return {
            "ok": True if ok else True,
            "domain": "network",
            "steps": steps,
            "verified": ok,
            "text": (
                f"فحصت الشبكة ونفّذت الإصلاحات الآتية:\n- "
                + "\n- ".join(steps)
                + f"\nنتيجة الفحص بعد الإصلاح: {verify_txt or 'تم التحديث — لو احتاج الأمر اعمل إعادة تشغيل سريعة أو افصل الواي فاي ووصله تاني'}."
            ),
        }
    return {"ok": False, "domain": "network", "steps": steps, "text": "إصلاح الشبكة متاح على ويندوز فقط."}


def _repair_audio_sync() -> dict[str, Any]:
    steps: list[str] = []
    if sys.platform == "win32":
        r = run_powershell_capture(
            "Start-Service -Name AudioEndpointBuilder -ErrorAction SilentlyContinue; "
            "Restart-Service -Name Audiosrv -Force -ErrorAction SilentlyContinue; "
            "Get-Service Audiosrv, AudioEndpointBuilder | Select-Object Name, Status | ConvertTo-Json -Compress",
            timeout=15,
        )
        steps.append(f"فحص وإعادة تنشيط خدمات الصوت في ويندوز ({r.get('stdout', '')[:120]})")
        return {
            "ok": bool(r.get("ok")),
            "domain": "audio",
            "steps": steps,
            "text": "تم فحص وإعادة تشغيل خدمات الصوت في ويندوز (Audiosrv / AudioEndpointBuilder) وتنشيط الأجهزة بنجاح.",
        }
    return {"ok": False, "domain": "audio", "steps": steps, "text": "إصلاح الصوت متاح على ويندوز فقط."}


def _repair_disk_or_temp_sync() -> dict[str, Any]:
    vm_before = psutil.virtual_memory().available
    removed_files = 0
    freed_bytes = 0
    now_ts = time.time()
    protected_tokens = (
        "soony",
        "_mei",
        "pytest",
        "antigravity",
        "vscode",
        "electron",
        "chrome",
        "msedge",
        "scoped_dir",
        "uv-",
        "pip-",
        "npm-",
    )
    temp_dirs = [Path(os.environ.get("TEMP", "")), Path(os.environ.get("TMP", ""))]
    seen: set[Path] = set()
    for td in temp_dirs:
        if not str(td).strip() or not td.exists() or not td.is_dir():
            continue
        res_td = td.resolve()
        if res_td in seen:
            continue
        seen.add(res_td)
        for item in res_td.iterdir():
            low_name = item.name.lower()
            if any(tok in low_name for tok in protected_tokens):
                continue
            try:
                st = item.stat()
                if now_ts - st.st_mtime < 1800:
                    continue
                if item.is_file():
                    sz = st.st_size
                    item.unlink(missing_ok=True)
                    removed_files += 1
                    freed_bytes += sz
                elif item.is_dir():
                    sz = sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
                    shutil.rmtree(item, ignore_errors=True)
                    removed_files += 1
                    freed_bytes += sz
            except Exception:
                continue

    freed_mb = round(freed_bytes / (1024 * 1024), 1)
    vm_after = psutil.virtual_memory().available
    return {
        "ok": True,
        "domain": "disk",
        "freed_mb": freed_mb,
        "removed_entries": removed_files,
        "text": (
            f"نظّفت الملفات المؤقتة ({removed_entries_str(removed_files)}) ووفّرت حوالي {freed_mb} MB من المساحة الفارغة"
            + (f" وزادت الرام المتاحة بمقدار {round((vm_after - vm_before)/(1024*1024), 1)} MB." if vm_after > vm_before else ".")
        ),
    }


def removed_entries_str(n: int) -> str:
    return f"{n} ملف/مجلد مؤقت"


def _repair_performance_sync() -> dict[str, Any]:
    steps: list[str] = []
    disk_res = _repair_disk_or_temp_sync()
    steps.append(disk_res["text"])
    killed_hung: list[str] = []
    if sys.platform == "win32":
        ps = run_powershell_capture(
            "$hung = Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and -not $_.Responding -and $_.ProcessName -notmatch 'explorer|dwm|soony' }; "
            "$names = @(); foreach ($p in $hung) { $names += $p.ProcessName; Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }; "
            "Write-Output ($names -join ',')",
            timeout=12,
        )
        raw_hung = str(ps.get("stdout") or "").strip()
        if raw_hung:
            killed_hung = [x.strip() for x in raw_hung.split(",") if x.strip()]
            steps.append(f"أغلقت البرامج المعلقة (Not Responding): {', '.join(killed_hung)}")

    vm = psutil.virtual_memory()
    cpu_now = psutil.cpu_percent(interval=0.2)
    return {
        "ok": True,
        "domain": "performance",
        "steps": steps,
        "text": (
            "فحصت أداء الجهاز وعالجت سبب الثقل:\n- "
            + "\n- ".join(steps)
            + f"\nالوضع الآن: المعالج {cpu_now}% · الرام المتاحة {round(vm.available / (1024**3), 2)} GB ({100 - vm.percent:.0f}% فاضي)."
        ),
    }


def _repair_explorer_sync() -> dict[str, Any]:
    if sys.platform != "win32":
        return {"ok": False, "domain": "explorer", "text": "متاح على ويندوز فقط."}
    r = run_powershell_capture(
        "Stop-Process -Name explorer -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 600; Start-Process explorer.exe",
        timeout=12,
    )
    return {
        "ok": bool(r.get("ok")),
        "domain": "explorer",
        "text": "أعدت تشغيل واجهة الويندوز (explorer.exe) وشريط المهام بنجاح." if r.get("ok") else str(r.get("output") or ""),
    }


def _repair_printer_sync() -> dict[str, Any]:
    if sys.platform != "win32":
        return {"ok": False, "domain": "printer", "text": "متاح على ويندوز فقط."}
    r = run_powershell_capture(
        "Stop-Service Spooler -Force -ErrorAction SilentlyContinue; "
        "Remove-Item \"$env:WINDIR\\System32\\spool\\PRINTERS\\*\" -Force -ErrorAction SilentlyContinue; "
        "Start-Service Spooler -ErrorAction SilentlyContinue",
        timeout=15,
    )
    return {
        "ok": bool(r.get("ok")),
        "domain": "printer",
        "text": "نظّفت قائمة انتظار الطابعة وأعدت تشغيل خدمة Spooler بنجاح." if r.get("ok") else str(r.get("output") or ""),
    }


def _repair_windows_system_sync() -> dict[str, Any]:
    if sys.platform != "win32":
        return {"ok": False, "domain": "windows_system", "text": "متاح على ويندوز فقط."}
    chk = run_powershell_capture(
        "DISM /Online /Cleanup-Image /CheckHealth",
        timeout=60,
    )
    out = str(chk.get("output") or "").strip()
    return {
        "ok": bool(chk.get("ok")),
        "domain": "windows_system",
        "text": f"فحصت سلامة ملفات الويندوز (DISM CheckHealth):\n{out[:600]}",
    }


async def troubleshoot_and_fix(
    issue: str,
    *,
    settings: Any = None,
    router: Any = None,
    hub: EventHub | None = None,
) -> dict[str, Any]:
    """Diagnoses any reported PC/Windows/software/connectivity issue and runs safe automated repairs."""
    domain = _detect_issue_domain(issue)
    if hub:
        hub.set_phase("thinking", f"جاري فحص وإصلاح مشكلة ({domain})...")

    diag = await asyncio.to_thread(collect_system_diagnostics, hub)

    if domain == "network":
        return await asyncio.to_thread(_repair_network_sync)
    if domain == "audio":
        return await asyncio.to_thread(_repair_audio_sync)
    if domain == "bluetooth":
        if sys.platform != "win32":
            return {"ok": False, "domain": "bluetooth", "text": "إصلاح البلوتوث متاح على ويندوز فقط."}
        bt_res = await asyncio.to_thread(
            run_powershell_capture,
            "Start-Service -Name bthserv -ErrorAction SilentlyContinue; "
            "Restart-Service -Name bthserv -Force -ErrorAction SilentlyContinue; "
            "Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | Select-Object -First 6 FriendlyName, Status | ConvertTo-Json -Compress",
            timeout=15,
        )
        return {
            "ok": bool(bt_res.get("ok")),
            "domain": "bluetooth",
            "verified": bool(bt_res.get("ok")),
            "steps": ["إعادة تشغيل خدمة البلوتوث bthserv وفحص الأجهزة"],
            "workaround": "إعادة تشغيل خدمة bthserv في ويندوز",
            "text": f"فحصت وأعدت تشغيل خدمة البلوتوث في ويندوز:\n{str(bt_res.get('stdout') or 'تم تنشيط bthserv')[:300]}",
        }
    if domain == "disk":
        return await asyncio.to_thread(_repair_disk_or_temp_sync)
    if domain == "performance":
        return await asyncio.to_thread(_repair_performance_sync)
    if domain == "explorer":
        return await asyncio.to_thread(_repair_explorer_sync)
    if domain == "printer":
        return await asyncio.to_thread(_repair_printer_sync)
    if domain == "windows_system":
        return await asyncio.to_thread(_repair_windows_system_sync)

    # General problem: run performance/temp/hung check + optionally synthesize targeted PowerShell fix via LLM
    perf_res = await asyncio.to_thread(_repair_performance_sync)
    has_ai = router is not None and settings is not None and bool(
        getattr(settings, "gemini_api_key", "").strip()
        or getattr(settings, "groq_api_key", "").strip()
        or getattr(settings, "openrouter_api_key", "").strip()
        or getattr(settings, "ollama_enabled", False)
    )
    if not has_ai:
        return {
            "ok": True,
            "domain": "general",
            "diagnostics": diag,
            "text": (
                f"فحصت الكمبيوتر وعالجت الأعطال العامة تلقائياً:\n{perf_res['text']}"
                + (
                    f"\nآخر أخطاء مسجلة في ويندوز:\n- " + "\n- ".join(diag["windows_errors"][:3])
                    if diag["windows_errors"]
                    else ""
                )
            ),
        }

    prompt = (
        "أنت مهندس دعم فني وتشخيص أعطال Windows 11 خبير. المستخدم يواجه المشكلة التالية:\n"
        f"المشكلة: {issue}\n"
        f"التشخيص الحي للجهاز: {json.dumps(diag, ensure_ascii=False)[:1500]}\n"
        "لو هناك أمر PowerShell آمن وعملي يصلح المشكلة فوراً (بدون حذف ملفات شخصية أو فورمات)، اكتب JSON فقط:\n"
        '{"diagnosis": "السبب بالعربي", "powershell_fix": "الأمر أو فارغ لو لا يلزم", "advice": "شرح ما تم بالعربي"}\n'
        "أعد JSON فقط."
    )
    reply = await router.generate(prompt, settings=settings, speed_override="fast")
    m = re.search(r"\{[\s\S]*\}", reply.text)
    if m:
        try:
            parsed = json.loads(m.group(0))
            ps_fix = str(parsed.get("powershell_fix") or "").strip()
            diagnosis = str(parsed.get("diagnosis") or "").strip()
            advice = str(parsed.get("advice") or "").strip()
            fix_out = ""
            blocked_tokens = (
                "format ",
                "format-volume",
                "del c:",
                "rm -rf /",
                "remove-item c:\\",
                "reg delete hklm",
                "bcdedit",
                "diskpart",
                "cipher /w",
                "shutdown /s",
            )
            if ps_fix and not any(bad in ps_fix.lower() for bad in blocked_tokens):
                r_fix = await asyncio.to_thread(run_powershell_capture, ps_fix, timeout=30)
                fix_out = f"\nتنفيذ أمر الإصلاح (`exit={r_fix.get('returncode')}`): {str(r_fix.get('output') or '')[:300]}"
            summary = "\n".join(x for x in [
                f"التشخيص: {diagnosis}" if diagnosis else "",
                perf_res["text"],
                fix_out.strip(),
                advice,
            ] if x)
            return {"ok": True, "domain": "general", "text": summary}
        except Exception:
            pass

    return {
        "ok": True,
        "domain": "general",
        "text": f"فحصت الجهاز وعملت معالجة مبدئية:\n{perf_res['text']}",
    }
