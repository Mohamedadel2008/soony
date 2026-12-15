"""Connected Accounts Hub: DPAPI-encrypted API tokens + persistent Chrome session linking & real actions."""

from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any

import httpx

from config import SoonySettings, get_data_dir
from storage.db import SoonyDB
from workspace.gmail_bridge import search_gmail_messages, send_gmail_message

_log = logging.getLogger("soony.workspace.accounts")

if sys.platform == "win32":
    try:
        import ctypes.wintypes as _wintypes  # type: ignore[import]
    except (ImportError, AttributeError, ValueError):
        _wintypes = None
else:
    _wintypes = None

ACCOUNT_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "provider": "gmail",
        "display_name": "Gmail & Google Mail",
        "category": "productivity",
        "auth_kind": "api+browser",
        "fields": [
            {"key": "email", "label": "البريد الإلكتروني (Gmail)", "secret": False, "placeholder": "name@gmail.com"},
            {"key": "app_password", "label": "App Password (كلمة مرور التطبيق)", "secret": True, "placeholder": "xxxx xxxx xxxx xxxx"},
        ],
        "login_url": "https://mail.google.com",
        "capabilities_ar": "قراءة الإيميلات، البحث في الوارد، إرسال رسائل حقيقية، وتنبيهات الصباح",
    },
    {
        "provider": "github",
        "display_name": "GitHub",
        "category": "developer",
        "auth_kind": "api+browser",
        "fields": [
            {"key": "username", "label": "اسم المستخدم (اختياري)", "secret": False, "placeholder": "octocat"},
            {"key": "token", "label": "Personal Access Token (ghp_ / github_pat_)", "secret": True, "placeholder": "ghp_..."},
        ],
        "login_url": "https://github.com/login",
        "capabilities_ar": "عرض مستودعاتك، فتح Issues، التعليق على PRs، إنشاء Gists، قراءة الكود، واستنساخ المشاريع",
    },
    {
        "provider": "instabox",
        "display_name": "InstaBox",
        "category": "developer",
        "auth_kind": "api+browser",
        "fields": [
            {"key": "api_key", "label": "InstaBox API Key (ibk_...)", "secret": True, "placeholder": "ibk_..."},
        ],
        "login_url": "https://dashboard.instabox.sh/api-keys",
        "capabilities_ar": "إنشاء وإدارة صناديق Linux السحابية، تنفيذ الأوامر عن بُعد، وبناء واختبار المشاريع عبر InstaBox",
    },
    {
        "provider": "telegram",
        "display_name": "Telegram",
        "category": "messaging",
        "auth_kind": "api+browser",
        "fields": [
            {"key": "bot_token", "label": "Bot Token (من BotFather)", "secret": True, "placeholder": "123456:ABC-DEF..."},
            {"key": "chat_id", "label": "Chat ID الخاص بك أو الجروب", "secret": False, "placeholder": "123456789 أو @channel"},
        ],
        "login_url": "https://web.telegram.org",
        "capabilities_ar": "إرسال رسائل وملخصات وتنبيهات وملفات لحسابك على تليجرام فوراً",
    },
    {
        "provider": "discord",
        "display_name": "Discord",
        "category": "messaging",
        "auth_kind": "api+browser",
        "fields": [
            {"key": "webhook_url", "label": "Webhook URL للقناة", "secret": True, "placeholder": "https://discord.com/api/webhooks/..."},
        ],
        "login_url": "https://discord.com/app",
        "capabilities_ar": "إرسال رسائل وتحديثات وتقارير مباشرة إلى سيرفر وقنوات Discord",
    },
    {
        "provider": "slack",
        "display_name": "Slack",
        "category": "messaging",
        "auth_kind": "api+browser",
        "fields": [
            {"key": "webhook_url", "label": "Incoming Webhook URL", "secret": True, "placeholder": "https://hooks.slack.com/services/..."},
        ],
        "login_url": "https://app.slack.com",
        "capabilities_ar": "إرسال رسائل العمل والتقارير التلقائية لقنوات Slack",
    },
    {
        "provider": "notion",
        "display_name": "Notion",
        "category": "productivity",
        "auth_kind": "api+browser",
        "fields": [
            {"key": "token", "label": "Notion Integration Token", "secret": True, "placeholder": "ntn_... أو secret_..."},
            {"key": "parent_page_id", "label": "معرف الصفحة الرئيسية (اختياري)", "secret": False, "placeholder": "xxxxxxxx-xxxx-xxxx..."},
        ],
        "login_url": "https://www.notion.so/login",
        "capabilities_ar": "البحث في صفحات Notion وإنشاء ملاحظات وتقارير تلقائياً داخل مساحة عملك",
    },
    {
        "provider": "youtube",
        "display_name": "YouTube",
        "category": "browser",
        "auth_kind": "browser",
        "fields": [],
        "login_url": "https://www.youtube.com",
        "capabilities_ar": "تشغيل وبحث وتلخيص الفيديوهات وإدارة قوائمك بجلسة المتصفح الدائمة",
    },
    {
        "provider": "google_drive",
        "display_name": "Google Drive & Docs",
        "category": "browser",
        "auth_kind": "browser",
        "fields": [],
        "login_url": "https://drive.google.com",
        "capabilities_ar": "إنشاء وتعديل مستندات Google Docs/Sheets/Slides ورفع الملفات بحسابك المسجل",
    },
    {
        "provider": "whatsapp",
        "display_name": "WhatsApp Web",
        "category": "browser",
        "auth_kind": "browser",
        "fields": [],
        "login_url": "https://web.whatsapp.com",
        "capabilities_ar": "فتح جلسة واتساب ويب المسجلة لقراءة والرد وإرسال رسائل بأمرك",
    },
    {
        "provider": "x_twitter",
        "display_name": "X / Twitter",
        "category": "browser",
        "auth_kind": "browser",
        "fields": [],
        "login_url": "https://x.com/login",
        "capabilities_ar": "تصفح المنشورات وكتابة التغريدات والردود عبر متصفح سوني الدائم",
    },
    {
        "provider": "linkedin",
        "display_name": "LinkedIn",
        "category": "browser",
        "auth_kind": "browser",
        "fields": [],
        "login_url": "https://www.linkedin.com/login",
        "capabilities_ar": "تصفح الوظائف والشبكة المهنية وصياغة المنشورات بحسابك المسجل",
    },
    {
        "provider": "facebook",
        "display_name": "Facebook",
        "category": "browser",
        "auth_kind": "browser",
        "fields": [],
        "login_url": "https://www.facebook.com",
        "capabilities_ar": "الدخول السريع لحسابك والتفاعل والبحث عبر جلسة المتصفح المحفوظة",
    },
    {
        "provider": "instagram",
        "display_name": "Instagram",
        "category": "browser",
        "auth_kind": "browser",
        "fields": [],
        "login_url": "https://www.instagram.com",
        "capabilities_ar": "فتح حسابك وإدارة الرسائل والمنشورات داخل متصفح سوني",
    },
    {
        "provider": "canva",
        "display_name": "Canva",
        "category": "browser",
        "auth_kind": "browser",
        "fields": [],
        "login_url": "https://www.canva.com",
        "capabilities_ar": "تصميم البوسترات والبرزنتيشن مباشرة على حسابك في Canva",
    },
    {
        "provider": "custom_api",
        "display_name": "خدمة أو API مخصص",
        "category": "developer",
        "auth_kind": "api",
        "fields": [
            {"key": "base_url", "label": "Base URL", "secret": False, "placeholder": "https://api.example.com"},
            {"key": "header_name", "label": "اسم الهيدر (افتراضي Authorization)", "secret": False, "placeholder": "Authorization"},
            {"key": "token", "label": "API Key / Bearer Token", "secret": True, "placeholder": "Bearer ..."},
        ],
        "login_url": "",
        "capabilities_ar": "ربط أي منصة أو خدمة خارجية لإرسال واستقبال البيانات من خلالها",
    },
)

_CATALOG_MAP: dict[str, dict[str, Any]] = {item["provider"]: item for item in ACCOUNT_CATALOG}


if _wintypes is not None:
    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", _wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
else:
    _DATA_BLOB = None  # type: ignore[assignment,misc]


def _dpapi_protect(raw_bytes: bytes) -> bytes | None:
    windll = getattr(ctypes, "windll", None)
    if sys.platform != "win32" or not raw_bytes or _DATA_BLOB is None or windll is None:
        return None
    try:
        in_buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
        in_blob = _DATA_BLOB(len(raw_bytes), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        # CRYPTPROTECT_UI_FORBIDDEN = 0x1
        if windll.crypt32.CryptProtectData(
            ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
        ):
            try:
                return ctypes.string_at(out_blob.pbData, out_blob.cbData)
            finally:
                windll.kernel32.LocalFree(out_blob.pbData)
    except Exception as exc:
        _log.warning("DPAPI protect failed: %s", exc)
        return None
    return None


def _dpapi_unprotect(enc_bytes: bytes) -> bytes | None:
    windll = getattr(ctypes, "windll", None)
    if sys.platform != "win32" or not enc_bytes or _DATA_BLOB is None or windll is None:
        return None
    try:
        in_buf = ctypes.create_string_buffer(enc_bytes, len(enc_bytes))
        in_blob = _DATA_BLOB(len(enc_bytes), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        if windll.crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
        ):
            try:
                return ctypes.string_at(out_blob.pbData, out_blob.cbData)
            finally:
                windll.kernel32.LocalFree(out_blob.pbData)
    except Exception as exc:
        _log.warning("DPAPI unprotect failed: %s", exc)
        return None
    return None


def encrypt_creds_dict(creds: dict[str, Any]) -> str:
    clean = {str(k): str(v) for k, v in (creds or {}).items() if str(v).strip()}
    if not clean:
        return ""
    raw = json.dumps(clean, ensure_ascii=False).encode("utf-8")
    protected = _dpapi_protect(raw)
    if protected is not None:
        return "dpapi:" + base64.b64encode(protected).decode("ascii")
    return "b64:" + base64.b64encode(raw).decode("ascii")


def decrypt_creds_dict(blob: str) -> dict[str, str]:
    s = (blob or "").strip()
    if not s:
        return {}
    try:
        if s.startswith("dpapi:"):
            raw = _dpapi_unprotect(base64.b64decode(s[6:]))
            if raw:
                return json.loads(raw.decode("utf-8"))
        elif s.startswith("b64:"):
            raw = base64.b64decode(s[4:])
            return json.loads(raw.decode("utf-8"))
        else:
            return json.loads(s)
    except Exception as exc:
        _log.warning("Failed to decrypt stored credentials: %s", exc)
        return {}
    return {}


def _mask_secret(val: str) -> str:
    s = (val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "***"
    return f"{s[:4]}...{s[-4:]}"


def get_provider_creds(provider: str, db: SoonyDB, settings: SoonySettings | None = None) -> dict[str, str]:
    key = provider.strip().lower()
    row = db.get_connected_account_raw(key)
    creds = decrypt_creds_dict(row.get("creds_enc", "")) if row else {}
    if key == "gmail" and settings is not None:
        if not creds.get("email") and getattr(settings, "gmail_email", "").strip():
            creds["email"] = settings.gmail_email.strip()
        if not creds.get("app_password") and getattr(settings, "gmail_app_password", "").strip():
            creds["app_password"] = settings.gmail_app_password.strip()
    return creds


def list_accounts_public(db: SoonyDB, settings: SoonySettings | None = None) -> list[dict[str, Any]]:
    stored = {r["provider"]: r for r in db.list_connected_accounts_raw()}
    out: list[dict[str, Any]] = []
    for meta in ACCOUNT_CATALOG:
        prov = meta["provider"]
        row = stored.get(prov)
        creds = get_provider_creds(prov, db, settings=settings)
        masked_fields: dict[str, str] = {}
        for f in meta["fields"]:
            fk = f["key"]
            val = creds.get(fk, "")
            masked_fields[fk] = _mask_secret(val) if f.get("secret") else val

        has_api_creds = any(bool(creds.get(f["key"])) for f in meta["fields"] if f.get("secret") or f["key"] in {"email", "base_url"})
        is_connected = bool(row) or (prov == "gmail" and has_api_creds and bool(getattr(settings, "gmail_enabled", False)))
        label = (
            (row.get("account_label") if row else "")
            or creds.get("email")
            or creds.get("username")
            or creds.get("chat_id")
            or ("جلسة متصفح محفوظة" if row and meta["auth_kind"] == "browser" else "")
        )
        out.append({
            **meta,
            "connected": is_connected,
            "status": (row.get("status") if row else ("connected" if is_connected else "disconnected")),
            "account_label": label,
            "masked_fields": masked_fields,
            "metadata": row.get("metadata", {}) if row else {},
            "last_checked_at": row.get("last_checked_at", "") if row else "",
        })
    return out


def connect_account(
    provider: str,
    creds: dict[str, Any],
    db: SoonyDB,
    *,
    account_label: str = "",
    settings_mgr: Any = None,
) -> dict[str, Any]:
    key = provider.strip().lower()
    meta = _CATALOG_MAP.get(key)
    if not meta:
        return {"ok": False, "error": f"المنصة «{provider}» غير معروفة في الكتالوج."}

    existing_creds = get_provider_creds(key, db, settings=getattr(settings_mgr, "current", None))
    merged = {**existing_creds}
    for k, v in (creds or {}).items():
        sv = str(v or "").strip()
        if sv and "..." not in sv and sv != "***":
            merged[k] = sv

    enc = encrypt_creds_dict(merged)
    label = account_label.strip() or merged.get("email") or merged.get("username") or merged.get("chat_id") or meta["display_name"]
    db.upsert_connected_account(
        provider=key,
        display_name=meta["display_name"],
        auth_kind=meta["auth_kind"],
        account_label=label,
        creds_enc=enc,
        status="connected",
    )
    if key == "gmail" and settings_mgr is not None:
        patch: dict[str, Any] = {"gmail_enabled": True}
        if merged.get("email"):
            patch["gmail_email"] = merged["email"]
        if merged.get("app_password"):
            patch["gmail_app_password"] = merged["app_password"]
        settings_mgr.update(patch)
    return {"ok": True, "provider": key, "account_label": label}


def open_account_in_soony_browser(
    provider: str,
    db: SoonyDB,
    *,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    key = provider.strip().lower()
    meta = _CATALOG_MAP.get(key)
    url = meta["login_url"] if meta and meta.get("login_url") else ""
    if not url:
        return {"ok": False, "error": "الخدمة دي ملهاش رابط متصفح — اربطها بالـ API مباشرة."}

    d_dir = data_dir or get_data_dir()
    profile_dir = d_dir / "chrome_agent_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    chrome_candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"),
    ]
    chrome_exe = next((p for p in chrome_candidates if os.path.exists(p)), None)
    try:
        if chrome_exe:
            subprocess.Popen(
                [chrome_exe, f"--user-data-dir={profile_dir}", "--remote-debugging-port=9225", url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            webbrowser.open(url)
        db.upsert_connected_account(
            provider=key,
            display_name=meta["display_name"] if meta else key,
            auth_kind=meta["auth_kind"] if meta else "browser",
            account_label="جلسة متصفح سوني",
            status="browser_linked",
            metadata={"login_url": url, "profile_dir": str(profile_dir)},
        )
        return {
            "ok": True,
            "provider": key,
            "url": url,
            "message": f"فتحت {meta['display_name'] if meta else key} في متصفح سوني الدائم — بمجرد تسجيل دخولك هيفضل مفتوح وهقدر أشتغل عليه تلقائياً!",
        }
    except Exception as exc:
        return {"ok": False, "error": f"تعذر فتح المتصفح: {exc}"}


async def verify_connected_account(
    provider: str, db: SoonyDB, settings: SoonySettings | None = None
) -> dict[str, Any]:
    key = provider.strip().lower()
    meta = _CATALOG_MAP.get(key)
    if not meta:
        return {"ok": False, "error": "منصة غير معروفة"}
    creds = get_provider_creds(key, db, settings=settings)

    if meta["auth_kind"] == "browser":
        row = db.get_connected_account_raw(key)
        ok = bool(row)
        return {
            "ok": ok,
            "provider": key,
            "status": "browser_linked" if ok else "disconnected",
            "detail": "جلسة المتصفح مفعّلة" if ok else "اضغط «فتح وتسجيل الدخول» لربط الجلسة",
        }

    try:
        if key == "gmail":
            if not creds.get("email") or not creds.get("app_password"):
                return {"ok": False, "provider": key, "detail": "أدخل الإيميل و App Password"}
            import imaplib

            mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
            mail.login(creds["email"], creds["app_password"])
            mail.logout()
            db.mark_account_checked(key, "verified", {"email": creds["email"]})
            return {"ok": True, "provider": key, "detail": f"متصل بنجاح ({creds['email']})"}

        if key == "github":
            tok = creds.get("token", "")
            if not tok:
                return {"ok": False, "provider": key, "detail": "أدخل GitHub Token أولاً"}
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    "https://api.github.com/user",
                    headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"},
                )
            if r.status_code == 200:
                login = r.json().get("login", "")
                db.mark_account_checked(key, "verified", {"login": login})
                return {"ok": True, "provider": key, "detail": f"متصل بحساب GitHub (@{login})"}
            db.mark_account_checked(key, "error")
            return {"ok": False, "provider": key, "detail": f"HTTP {r.status_code}"}

        if key == "instabox":
            tok = str(creds.get("api_key") or creds.get("token") or os.environ.get("INSTABOX_API_KEY") or "").strip()
            if not tok:
                return {"ok": False, "provider": key, "detail": "أدخل InstaBox API Key (ibk_...) أولاً"}
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    "https://api.instabox.sh/v1/machines",
                    headers={"X-API-Key": tok},
                )
            if r.status_code == 200:
                machines = (r.json() or {}).get("machines") or []
                db.mark_account_checked(key, "verified", {"boxes_count": len(machines)})
                return {"ok": True, "provider": key, "detail": f"متصل بحساب InstaBox ({len(machines)} صندوق)"}
            db.mark_account_checked(key, "error")
            return {"ok": False, "provider": key, "detail": f"HTTP {r.status_code}"}

        if key == "telegram":
            bot = creds.get("bot_token", "")
            if not bot:
                return {"ok": False, "provider": key, "detail": "أدخل Bot Token أولاً"}
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(f"https://api.telegram.org/bot{bot}/getMe")
            data = r.json() if r.status_code == 200 else {}
            if data.get("ok"):
                uname = data["result"].get("username", "")
                db.mark_account_checked(key, "verified", {"bot_username": uname})
                return {"ok": True, "provider": key, "detail": f"متصل بالبوت @{uname}"}
            db.mark_account_checked(key, "error")
            return {"ok": False, "provider": key, "detail": "توكن البوت غير صالح"}

        if key == "notion":
            tok = creds.get("token", "")
            if not tok:
                return {"ok": False, "provider": key, "detail": "أدخل Notion Token أولاً"}
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    "https://api.notion.com/v1/users/me",
                    headers={"Authorization": f"Bearer {tok}", "Notion-Version": "2022-06-28"},
                )
            if r.status_code == 200:
                name = r.json().get("name", "Notion")
                db.mark_account_checked(key, "verified", {"workspace": name})
                return {"ok": True, "provider": key, "detail": f"متصل بـ Notion ({name})"}
            return {"ok": False, "provider": key, "detail": f"HTTP {r.status_code}"}

        if key in {"discord", "slack"}:
            wh = creds.get("webhook_url", "")
            ok = wh.startswith("https://")
            db.mark_account_checked(key, "verified" if ok else "error")
            return {"ok": ok, "provider": key, "detail": "Webhook جاهز للإرسال ✓" if ok else "رابط Webhook غير صحيح"}

        if key == "custom_api":
            url = creds.get("base_url", "")
            ok = url.startswith(("http://", "https://"))
            db.mark_account_checked(key, "verified" if ok else "error")
            return {"ok": ok, "provider": key, "detail": f"مربوط على {url}" if ok else "أدخل Base URL صحيح"}
    except Exception as exc:
        db.mark_account_checked(key, "error")
        return {"ok": False, "provider": key, "detail": str(exc)}
    return {"ok": False, "provider": key, "detail": "غير مدعوم"}


async def execute_account_action(
    provider: str,
    action: str,
    params: dict[str, Any],
    db: SoonyDB,
    settings: SoonySettings | None = None,
) -> dict[str, Any]:
    key = provider.strip().lower()
    act = action.strip().lower()
    creds = get_provider_creds(key, db, settings=settings)

    if key == "gmail":
        if act == "send_email":
            return send_gmail_message(
                to_email=str(params.get("to") or ""),
                subject=str(params.get("subject") or ""),
                body=str(params.get("body") or ""),
                settings=settings,
                from_email=creds.get("email", ""),
                app_password=creds.get("app_password", ""),
            )
        if act in {"search_emails", "list_inbox"}:
            return search_gmail_messages(
                query=str(params.get("query") or ""),
                limit=int(params.get("limit") or 6),
                settings=settings,
                user_email=creds.get("email", ""),
                app_password=creds.get("app_password", ""),
            )

    if key == "github":
        tok = creds.get("token", "")
        headers = {"Accept": "application/vnd.github+json"}
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            if act == "list_repos":
                user = str(params.get("username") or creds.get("username") or "").strip()
                url = f"https://api.github.com/users/{user}/repos?sort=updated&per_page=10" if (user and not tok) else "https://api.github.com/user/repos?sort=updated&per_page=10"
                if user and tok:
                    url = f"https://api.github.com/users/{user}/repos?sort=updated&per_page=10"
                r = await client.get(url, headers=headers)
                if r.status_code != 200:
                    return {"ok": False, "text": f"تعذر جلب مستودعات GitHub (HTTP {r.status_code})"}
                repos = r.json()
                lines = [
                    f"- {rp['full_name']} (★ {rp.get('stargazers_count', 0)}, {rp.get('language') or 'code'}) — {(rp.get('description') or '')[:80]}"
                    for rp in repos[:10]
                ]
                return {"ok": True, "repos": repos[:10], "text": "\n".join(lines) or "لا توجد مستودعات."}
            if act == "create_issue":
                if not tok:
                    return {"ok": False, "text": "أدخل GitHub Token في «ربط الحسابات» لإنشاء Issues."}
                repo = str(params.get("repo") or "").strip()
                title = str(params.get("title") or "").strip()
                body = str(params.get("body") or "").strip()
                r = await client.post(
                    f"https://api.github.com/repos/{repo}/issues",
                    headers=headers,
                    json={"title": title, "body": body},
                )
                if r.status_code in {200, 201}:
                    data = r.json()
                    return {"ok": True, "url": data.get("html_url", ""), "text": f"تم فتح Issue #{data.get('number')} بنجاح: {data.get('html_url')}"}
                return {"ok": False, "text": f"تعذر فتح Issue (HTTP {r.status_code}): {r.text[:200]}"}
            if act == "create_gist":
                if not tok:
                    return {"ok": False, "text": "أدخل GitHub Token أولاً."}
                fname = str(params.get("filename") or "soony_note.md")
                content = str(params.get("content") or "")
                desc = str(params.get("description") or "Created by Soony AI")
                r = await client.post(
                    "https://api.github.com/gists",
                    headers=headers,
                    json={"description": desc, "public": False, "files": {fname: {"content": content}}},
                )
                if r.status_code in {200, 201}:
                    u = r.json().get("html_url", "")
                    return {"ok": True, "url": u, "text": f"تم إنشاء Gist على حسابك بنجاح: {u}"}
                return {"ok": False, "text": f"تعذر إنشاء Gist (HTTP {r.status_code})"}
            if act == "list_files":
                repo = str(params.get("repo") or "").strip()
                sub = str(params.get("path") or "").strip("/")
                if not repo:
                    return {"ok": False, "text": "حدد المستودع owner/repo."}
                r = await client.get(f"https://api.github.com/repos/{repo}/contents/{sub}", headers=headers)
                if r.status_code != 200:
                    return {"ok": False, "text": f"تعذر جلب الملفات (HTTP {r.status_code})"}
                entries = r.json()
                if isinstance(entries, list):
                    lines = [f"- [{e.get('type', 'file')}] {e.get('path')}" for e in entries[:40]]
                    return {"ok": True, "files": entries[:40], "text": "\n".join(lines) or "المجلد فارغ."}
                return {"ok": True, "text": json.dumps(entries, ensure_ascii=False)[:3000]}
            if act == "read_file":
                import base64 as _b64

                repo = str(params.get("repo") or "").strip()
                fpath = str(params.get("path") or "").strip("/")
                if not repo or not fpath:
                    return {"ok": False, "text": "حدد المستودع owner/repo ومسار الملف."}
                r = await client.get(f"https://api.github.com/repos/{repo}/contents/{fpath}", headers=headers)
                if r.status_code != 200:
                    return {"ok": False, "text": f"تعذر قراءة الملف من GitHub (HTTP {r.status_code})"}
                data = r.json()
                raw_b64 = str(data.get("content") or "")
                txt = _b64.b64decode(raw_b64).decode("utf-8", errors="replace") if raw_b64 else ""
                return {"ok": True, "path": fpath, "text": f"// {repo}/{fpath}\n{txt[:7000]}"}

    if key == "telegram":
        bot = creds.get("bot_token", "")
        chat_id = str(params.get("chat_id") or creds.get("chat_id") or "").strip()
        txt = str(params.get("text") or "").strip()
        if not bot or not chat_id:
            return {"ok": False, "text": "اربط Telegram (Bot Token + Chat ID) من «ربط الحسابات» أولاً."}
        async with httpx.AsyncClient(timeout=12.0) as client:
            r = await client.post(
                f"https://api.telegram.org/bot{bot}/sendMessage",
                json={"chat_id": chat_id, "text": txt or "مرحباً من سوني!"},
            )
        if r.status_code == 200 and r.json().get("ok"):
            return {"ok": True, "text": f"تم إرسال الرسالة على تليجرام (Chat {chat_id}) بنجاح!"}
        return {"ok": False, "text": f"تعذر الإرسال على تليجرام: {r.text[:180]}"}

    if key in {"discord", "slack"}:
        wh = creds.get("webhook_url", "")
        txt = str(params.get("text") or "").strip()
        if not wh:
            return {"ok": False, "text": f"أدخل Webhook URL لحساب {key} من «ربط الحسابات» أولاً."}
        payload = {"content": txt} if key == "discord" else {"text": txt}
        async with httpx.AsyncClient(timeout=12.0) as client:
            r = await client.post(wh, json=payload)
        if r.status_code in {200, 201, 204}:
            return {"ok": True, "text": f"تم إرسال الرسالة إلى {key} بنجاح!"}
        return {"ok": False, "text": f"تعذر الإرسال لـ {key}: HTTP {r.status_code}"}

    if key == "notion":
        tok = creds.get("token", "")
        if not tok:
            return {"ok": False, "text": "اربط Notion Integration Token من «ربط الحسابات» أولاً."}
        n_headers = {"Authorization": f"Bearer {tok}", "Notion-Version": "2022-06-28", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=15.0) as client:
            if act == "search":
                r = await client.post("https://api.notion.com/v1/search", headers=n_headers, json={"query": str(params.get("query") or ""), "page_size": 8})
                if r.status_code != 200:
                    return {"ok": False, "text": f"Notion search failed (HTTP {r.status_code})"}
                items = r.json().get("results", [])
                return {"ok": True, "count": len(items), "text": f"لقيت {len(items)} نتائج في Notion لحسابك."}
            title = str(params.get("title") or "ملاحظة من سوني").strip()
            content = str(params.get("content") or "").strip()
            parent_id = str(params.get("parent_page_id") or creds.get("parent_page_id") or "").strip()
            if not parent_id:
                sr = await client.post("https://api.notion.com/v1/search", headers=n_headers, json={"filter": {"value": "page", "property": "object"}, "page_size": 1})
                if sr.status_code == 200 and sr.json().get("results"):
                    parent_id = sr.json()["results"][0]["id"]
            if not parent_id:
                return {"ok": False, "text": "أضف Parent Page ID أو شارك صفحة واحدة مع Integration داخل Notion."}
            r = await client.post(
                "https://api.notion.com/v1/pages",
                headers=n_headers,
                json={
                    "parent": {"page_id": parent_id},
                    "properties": {"title": {"title": [{"text": {"content": title}}]}},
                    "children": [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": content[:1900]}}]}}],
                },
            )
            if r.status_code in {200, 201}:
                return {"ok": True, "url": r.json().get("url", ""), "text": f"تم إنشاء صفحة «{title}» في Notion بنجاح!"}
            return {"ok": False, "text": f"تعذر النشر في Notion (HTTP {r.status_code}): {r.text[:160]}"}

    if key == "instabox":
        tok = str(creds.get("api_key") or creds.get("token") or os.environ.get("INSTABOX_API_KEY") or "").strip()
        if not tok:
            return {"ok": False, "text": "اربط InstaBox API Key (ibk_...) من «ربط الحسابات» أولاً."}
        ib_headers = {"X-API-Key": tok}
        base_api = "https://api.instabox.sh/v1"
        async with httpx.AsyncClient(timeout=30.0) as client:
            if act == "list_boxes":
                r = await client.get(f"{base_api}/machines", headers=ib_headers)
                if r.status_code != 200:
                    return {"ok": False, "text": f"تعذر جلب صناديق InstaBox (HTTP {r.status_code})"}
                machines = (r.json() or {}).get("machines") or []
                lines = [
                    f"- {m.get('name')} ({m.get('id')}) — {m.get('state')} · "
                    f"{m.get('vcpus') or (m.get('spec') or {}).get('vcpus')} vCPU / "
                    f"{m.get('memMiB') or (m.get('spec') or {}).get('memMiB')} MiB"
                    for m in machines[:15]
                ]
                return {"ok": True, "machines": machines, "text": "\n".join(lines) or "لا توجد صناديق InstaBox حالياً."}

            if act == "create_box":
                payload_b: dict[str, Any] = {"templateId": str(params.get("template") or "agent-browser").strip()}
                if params.get("name"):
                    payload_b["name"] = str(params["name"]).strip()
                r = await client.post(f"{base_api}/machines", headers=ib_headers, json=payload_b)
                if r.status_code in {200, 201, 202}:
                    m = (r.json() or {}).get("machine") or r.json() or {}
                    return {"ok": True, "machine": m, "text": f"تم إنشاء صندوق InstaBox: {m.get('name') or m.get('id')}"}
                return {"ok": False, "text": f"تعذر إنشاء الصندوق (HTTP {r.status_code}): {r.text[:200]}"}

            if act in {"exec", "start", "stop", "suspend", "resume"}:
                target = str(params.get("box") or "").strip()
                r_list = await client.get(f"{base_api}/machines", headers=ib_headers)
                if r_list.status_code != 200:
                    return {"ok": False, "text": f"تعذر قراءة الصناديق (HTTP {r_list.status_code})"}
                machines = (r_list.json() or {}).get("machines") or []
                box_obj = None
                if target:
                    box_obj = next((m for m in machines if m.get("id") == target or m.get("name") == target), None)
                elif machines:
                    box_obj = next((m for m in machines if m.get("state") == "running"), machines[0])
                if not box_obj:
                    return {"ok": False, "text": "لم يتم العثور على صندوق InstaBox مطابق."}
                box_id = str(box_obj["id"])
                if act == "exec":
                    cmd = str(params.get("cmd") or "").strip()
                    if not cmd:
                        return {"ok": False, "text": "اكتب الأمر المطلوب تنفيذه على InstaBox."}
                    body_ex: dict[str, Any] = {"cmd": cmd}
                    if params.get("cwd"):
                        body_ex["cwd"] = str(params["cwd"]).strip()
                    r_ex = await client.post(f"{base_api}/machines/{box_id}/exec", headers=ib_headers, json=body_ex)
                    if r_ex.status_code != 200:
                        return {"ok": False, "text": f"فشل تنفيذ الأمر على InstaBox (HTTP {r_ex.status_code}): {r_ex.text[:200]}"}
                    ex_data = r_ex.json() or {}
                    out_txt = (ex_data.get("stdout") or "") + (f"\n[stderr]\n{ex_data.get('stderr')}" if ex_data.get("stderr") else "")
                    code = int(ex_data.get("exitCode", 0))
                    return {
                        "ok": code == 0,
                        "exitCode": code,
                        "stdout": ex_data.get("stdout", ""),
                        "stderr": ex_data.get("stderr", ""),
                        "text": f"[{box_obj.get('name')} exit={code}]\n{out_txt.strip() or '(بدون مخرجات)'}"[:3500],
                    }
                r_act = await client.post(f"{base_api}/machines/{box_id}/{act}", headers=ib_headers)
                if r_act.status_code in {200, 202}:
                    return {"ok": True, "text": f"تم إرسال أمر {act} للصندوق {box_obj.get('name')}."}
                return {"ok": False, "text": f"فشل {act} على InstaBox (HTTP {r_act.status_code}): {r_act.text[:160]}"}

    if act == "open_account" or (_CATALOG_MAP.get(key, {}).get("auth_kind") == "browser"):
        return open_account_in_soony_browser(key, db)

    return {"ok": False, "text": f"الإجراء «{action}» غير مدعوم على {provider}."}
