from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from config import SoonySettings
from logging_hub import EventHub

_log = logging.getLogger("soony.agent.safety")

SENSITIVE_PATH_TOKENS = (
    ".ssh",
    ".aws",
    ".gnupg",
    ".env",
    "windows\\system32",
    "program files",
    "credential",
    "password",
    "token",
    "cookies",
    "login data",
    "wallet",
    "bank",
)

DESTRUCTIVE_ACTIONS = {
    "run_powershell",
    "delete_file",
    "move_file",
    "kill_process",
    "close_window",
    "send_message",
    "submit_form",
}

DESTRUCTIVE_SKILLS = {
    "system.shutdown",
    "system.lock_screen",
    "app.close",
    "powershell.run",
    "files.move",
    "files.delete",
    "files.overwrite",
    "project.kill_port",
    "project.dev_server",
    "process.kill",
    "accounts.gmail_send",
    "accounts.github_create_issue",
    "accounts.telegram_send",
    "accounts.webhook_post",
    "accounts.notion_append",
    "github_pack.python_sandbox",
    "github_pack.git_clone",
    "code.patch_file",
}

SENSITIVE_OR_WRITE_ACTIONS = DESTRUCTIVE_ACTIONS | {
    "install_app",
    "download_file",
    "write_file",
    "mouse_click",
    "mouse_move_click",
    "mouse_drag",
    "mouse_scroll",
    "type_text",
    "type_table",
    "press_keys",
}


_DANGEROUS_POWERSHELL_RE = re.compile(
    r"(?:\b(?:remove-item|format-volume|clear-disk|stop-computer|restart-computer|"
    r"invoke-expression|iex|set-executionpolicy|stop-process|taskkill|diskpart|"
    r"bcdedit|cipher\s+/w|net\s+user|reg\s+delete|sc\s+delete)\b|"
    r"-encodedcommand\b|\b-enc\b|\brm\s+-rf?\b|\bdel\s+/[fsq]|"
    r"(?:invoke-webrequest|iwr|curl|wget|irm)[^|\n]*\|[^|\n]*(?:iex|invoke-expression))",
    re.IGNORECASE,
)

_BENIGN_POWERSHELL_RE = re.compile(
    r"^(?:get-(?:service|process|childitem|location|date|item|content|host|uptime|culture)|"
    r"write-output|dir|ls|pwd|whoami|hostname|echo|\$psversiontable)\b(?:\s+[^;|&>`]+)?$",
    re.IGNORECASE,
)


def is_dangerous_powershell_command(command: str) -> bool:
    """Returns True if command contains destructive, obfuscated, or system-altering PowerShell patterns."""
    cmd = (command or "").strip()
    if not cmd:
        return False
    return bool(_DANGEROUS_POWERSHELL_RE.search(cmd))


def is_benign_powershell_command(command: str) -> bool:
    """Returns True only for simple single-statement read-only PowerShell inspection commands."""
    cmd = (command or "").strip()
    if not cmd or len(cmd) > 220:
        return False
    if any(ch in cmd for ch in (";", "|", "&", ">", "`", "$(")):
        return False
    if is_dangerous_powershell_command(cmd):
        return False
    return bool(_BENIGN_POWERSHELL_RE.match(cmd))


def is_path_allowed(target_path: str, settings: SoonySettings) -> bool:
    """Checks whether target_path resolves strictly inside configured allowed directories or outputs_dir."""
    raw = target_path.strip()
    if not raw:
        return False
    try:
        resolved = Path(raw).expanduser().resolve(strict=False)
    except Exception:
        return False

    low_res = str(resolved).lower()
    if any(tok in low_res for tok in (".ssh", ".aws", ".gnupg")):
        return False

    if getattr(settings, "agent_confirm_mode", "") == "full_autonomous":
        return True

    roots = list(getattr(settings, "allowed_directories", []) or [])
    if getattr(settings, "outputs_dir", ""):
        roots.append(settings.outputs_dir)

    for root in roots:
        if not root or not str(root).strip():
            continue
        try:
            root_resolved = Path(str(root)).expanduser().resolve(strict=False)
            if resolved == root_resolved or resolved.is_relative_to(root_resolved):
                return True
        except Exception:
            continue
    return False


def requires_confirmation(
    action_type: str,
    params: dict[str, Any],
    settings: SoonySettings,
) -> tuple[bool, str]:
    """Determines whether an agent step or skill requires explicit Enter/Esc user confirmation."""
    target = " ".join(
        [str(params.get(k) or "") for k in ("path", "src", "dst", "command", "target", "input")]
    ).lower()

    if action_type == "troubleshoot_and_fix":
        return False, ""

    if getattr(settings, "agent_confirm_mode", "") == "full_autonomous":
        # Full user-authorized PC & Windows autonomy mode: confirm only full PC shutdown or crypto/key stores
        if action_type == "run_skill":
            skill_id = str(params.get("skill_id") or "")
            args = params.get("args") or {}
            arg_txt = (
                " ".join(str(args.get(k) or "") for k in ("path", "src", "dst", "input")).lower()
                if isinstance(args, dict)
                else ""
            )
            if skill_id == "system.shutdown":
                return True, "إيقاف أو إعادة تشغيل الجهاز بالكامل يتطلب تأكيدك."
            if any(tok in arg_txt for tok in (".ssh", ".aws", ".gnupg", "login data", "cookies")):
                return True, f"المسار يحتوي عنصر أمان حساس ({skill_id})."
            return False, ""
        if action_type == "run_powershell":
            cmd_str = str(params.get("command") or "")
            if is_dangerous_powershell_command(cmd_str):
                return True, "أمر PowerShell خطير أو يغيّر حالة النظام ويتطلب تأكيدك الصريح."
        if any(tok in target for tok in (".ssh", ".aws", ".gnupg", "login data", "cookies")):
            return True, f"يتضمن المسار بيانات اعتماد أو مفاتيح تشفير حساسة ({action_type})."
        return False, ""

    if action_type == "run_skill":
        skill_id = str(params.get("skill_id") or "")
        args = params.get("args") or {}
        if skill_id in {"apps.install_package", "app.install"}:
            pkg_val = str(
                (args.get("package") or args.get("app") or args.get("input") or "")
                if isinstance(args, dict)
                else ""
            ).strip()
            if any(ch in pkg_val for ch in (";", "|", "&", "`", "$(", "\n")):
                return True, f"معامل التثبيت يحتوي رموز أوامر خطيرة ({skill_id})."
            if getattr(settings, "agent_confirm_mode", "") == "ask_important":
                return True, f"سيتم تنزيل وتثبيت البرنامج عبر winget ({pkg_val or skill_id})."
            return False, ""
        if skill_id == "downloads.fetch_url":
            dl_url = str((args.get("url") or args.get("input") or "") if isinstance(args, dict) else "").strip()
            from agent.downloader import needs_download_confirmation

            if dl_url and needs_download_confirmation(dl_url):
                return True, "الرابط يشير إلى ملف تنفيذي/سكربت خطير ويتطلب تأكيدك."
            if getattr(settings, "agent_confirm_mode", "") == "ask_important":
                return True, "سيتم تنزيل ملف من الإنترنت إلى مجلد Downloads."
            return False, ""
        if skill_id in DESTRUCTIVE_SKILLS:
            return True, f"المهارة «{skill_id}» حساسة أو تغيّر حالة النظام/الملفات وتحتاج موافقتك."
        if isinstance(args, dict):
            for k in ("path", "src", "dst", "input"):
                v = str(args.get(k) or "").strip()
                if any(tok in v.lower() for tok in SENSITIVE_PATH_TOKENS):
                    return True, f"المسار يحتوي عنصراً حساساً ({skill_id})."
        return False, ""

    if action_type == "install_app":
        pkg_val = str(params.get("package") or params.get("winget_id") or params.get("app") or "").strip()
        if any(ch in pkg_val for ch in (";", "|", "&", "`", "$(", "\n")):
            return True, "اسم الحزمة يحتوي رموز أوامر خطيرة ويتطلب تأكيدك."
        from agent.downloader import is_trusted_winget_package

        if getattr(settings, "agent_confirm_mode", "") == "ask_important":
            return True, f"سيتم تنزيل وتثبيت البرنامج ({pkg_val})."
        if not pkg_val or is_trusted_winget_package(pkg_val) or re.fullmatch(r"[\w\u0600-\u06FF .+-]{2,64}", pkg_val):
            return False, ""
        return True, f"تثبيت حزمة غير معروفة ({pkg_val}) يتطلب موافقتك."

    if action_type == "download_file":
        dl_url = str(params.get("url") or "").strip()
        dl_fname = str(params.get("filename") or "").strip() or None
        from agent.downloader import needs_download_confirmation

        if needs_download_confirmation(dl_url, dl_fname):
            return True, "الرابط يشير إلى ملف تنفيذي/سكربت ويتطلب تأكيدك قبل التنزيل."
        if getattr(settings, "agent_confirm_mode", "") == "ask_important":
            return True, f"سيتم تنزيل ملف إلى Downloads ({dl_url[:60]})."
        return False, ""

    raw_paths = [
        str(params.get(k) or "").strip()
        for k in ("path", "src", "dst")
        if str(params.get(k) or "").strip()
    ]

    if any(tok in target for tok in SENSITIVE_PATH_TOKENS):
        return True, f"يتضمن المسار أو الأمر عنصراً حساساً/خاصاً ({action_type})."

    if action_type in {"read_file", "list_dir", "write_file", "delete_file", "move_file"} and raw_paths:
        for rp in raw_paths:
            if not is_path_allowed(rp, settings):
                return True, f"المسار «{rp}» خارج المجلدات المسموح الوصول لها — يتطلب إذنك."

    if action_type == "press_keys":
        raw_keys = [str(k).lower() for k in (params.get("keys") or [])]
        if ("alt" in raw_keys and "f4" in raw_keys) or ("shift" in raw_keys and "delete" in raw_keys):
            return True, f"اختصار الكيبورد ({'+'.join(raw_keys)}) قد يغلق نافذة أو يحذف ملفاً ويتطلب تأكيدك."

    if action_type in DESTRUCTIVE_ACTIONS:
        return True, f"إجراء نظام أو تعديل حساس ({action_type}) يتطلب موافقتك."

    if action_type in {"read_file", "list_dir"}:
        # Allowed directory non-sensitive read/listing requires no popup
        return False, ""

    if settings.agent_confirm_mode == "ask_important" and action_type in SENSITIVE_OR_WRITE_ACTIONS:
        return True, f"سيتم تنفيذ إجراء على الشاشة/الملفات ({action_type})."

    return False, ""


@dataclass
class PendingConfirmation:
    id: str
    action_type: str
    summary: str
    detail: str
    event: asyncio.Event = field(default_factory=asyncio.Event)
    approved: bool = False


class SafetyGate:
    """Pauses risky or privacy-sensitive agent steps until the user hits Enter (Allow) or Esc (Deny)."""

    def __init__(self, hub: EventHub) -> None:
        self.hub = hub
        self._pending: dict[str, PendingConfirmation] = {}

    async def request_confirmation(
        self,
        action_type: str,
        summary: str,
        detail: str = "",
        timeout_sec: float = 60.0,
    ) -> bool:
        cid = str(uuid.uuid4())
        item = PendingConfirmation(
            id=cid,
            action_type=action_type,
            summary=summary,
            detail=detail,
        )
        self._pending[cid] = item
        self.hub.log("warn", "safety", f"بانتظار تأكيد المستخدم: {summary}")
        self.hub.broadcast(
            "confirm_action",
            {
                "id": cid,
                "action_type": action_type,
                "summary": summary,
                "detail": detail,
            },
        )
        try:
            await asyncio.wait_for(item.event.wait(), timeout=timeout_sec)
            return item.approved
        except asyncio.TimeoutError:
            self.hub.broadcast("confirm_resolved", {"id": cid, "approved": False})
            return False
        finally:
            self._pending.pop(cid, None)

    def resolve(self, confirm_id: str, approved: bool) -> bool:
        item = self._pending.get(confirm_id)
        if not item:
            return False
        item.approved = bool(approved)
        item.event.set()
        self.hub.broadcast("confirm_resolved", {"id": confirm_id, "approved": item.approved})
        self.hub.log(
            "system",
            "safety",
            f"قرار المستخدم ({confirm_id[:6]}): {'موافقة (Enter)' if approved else 'رفض (Esc)'}",
        )
        return True

    def deny_all(self) -> None:
        for cid, item in list(self._pending.items()):
            item.approved = False
            item.event.set()
            self.hub.broadcast("confirm_resolved", {"id": cid, "approved": False})
        self._pending.clear()

    def list_pending(self) -> list[dict[str, str]]:
        return [
            {
                "id": item.id,
                "action_type": item.action_type,
                "summary": item.summary,
                "detail": item.detail,
            }
            for item in self._pending.values()
        ]
