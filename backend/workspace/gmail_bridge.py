from __future__ import annotations

import email
import imaplib
import smtplib
from datetime import datetime
from email.header import decode_header
from email.message import EmailMessage
from typing import Any

from config import SoonySettings

PROMO_HINTS = ("unsubscribe", "newsletter", "promotion", "no-reply", "noreply", "marketing", "ads")


def _decode_mime_words(raw: str | None) -> str:
    if not raw:
        return ""
    parts = decode_header(raw)
    out: list[str] = []
    for val, enc in parts:
        if isinstance(val, bytes):
            out.append(val.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(val))
    return "".join(out).strip()


def _extract_plain_snippet(msg: email.message.Message, max_chars: int = 380) -> str:
    try:
        if msg.is_multipart():
            for part in msg.walk():
                ctype = (part.get_content_type() or "").lower()
                disp = str(part.get("Content-Disposition") or "").lower()
                if ctype == "text/plain" and "attachment" not in disp:
                    payload = part.get_payload(decode=True)
                    if payload:
                        charset = part.get_content_charset() or "utf-8"
                        txt = payload.decode(charset, errors="replace")
                        return " ".join(txt.split())[:max_chars]
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                charset = msg.get_content_charset() or "utf-8"
                txt = payload.decode(charset, errors="replace")
                return " ".join(txt.split())[:max_chars]
    except Exception:
        pass
    return ""


def fetch_important_gmail_metadata(
    settings: SoonySettings,
    limit: int = 8,
    *,
    email_override: str = "",
    password_override: str = "",
) -> dict[str, Any]:
    """Reads ONLY From/Subject/Date metadata from unseen Gmail inbox messages when enabled."""
    addr = (email_override or settings.gmail_email or "").strip()
    pw = (password_override or settings.gmail_app_password or "").strip()
    if not settings.gmail_enabled and not (email_override and password_override):
        return {"enabled": False, "items": [], "note": "ربط Gmail متوقف من الإعدادات."}

    if settings.gmail_quiet_night and not email_override:
        hr = datetime.now().hour
        if hr >= 22 or hr < 8:
            return {"enabled": True, "items": [], "note": "ساعات الهدوء الليلي (10م - 8ص) مفعّلة."}

    if not addr or not pw:
        return {"enabled": True, "items": [], "note": "أدخل الإيميل و App Password في الإعدادات أولاً."}

    items: list[dict[str, str]] = []
    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
        mail.login(addr, pw)
        mail.select("INBOX", readonly=True)
        status, data = mail.search(None, "UNSEEN")
        if status == "OK" and data and data[0]:
            ids = data[0].split()[-limit:][::-1]
            for msg_id in ids:
                st, msg_data = mail.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                if st != "OK" or not msg_data:
                    continue
                raw_hdr = msg_data[0][1]
                if not isinstance(raw_hdr, bytes):
                    continue
                parsed = email.message_from_bytes(raw_hdr)
                sender = _decode_mime_words(parsed.get("From"))
                subject = _decode_mime_words(parsed.get("Subject"))
                date_str = str(parsed.get("Date") or "")
                low = f"{sender} {subject}".lower()
                if any(p in low for p in PROMO_HINTS):
                    continue
                items.append({"sender": sender, "subject": subject, "date": date_str})
        mail.logout()
        return {"enabled": True, "items": items, "note": "ok"}
    except Exception as exc:
        return {"enabled": True, "items": [], "note": f"تعذر الاتصال بـ Gmail: {exc}"}


def search_gmail_messages(
    *,
    query: str = "",
    limit: int = 8,
    settings: SoonySettings | None = None,
    user_email: str = "",
    app_password: str = "",
) -> dict[str, Any]:
    """Searches Gmail INBOX and decodes sender, subject, date, and body snippet."""
    addr = (user_email or (settings.gmail_email if settings else "") or "").strip()
    pw = (app_password or (settings.gmail_app_password if settings else "") or "").strip()
    if not addr or not pw:
        return {"ok": False, "items": [], "text": "حساب Gmail غير مربوط. أضف البريد و App Password من «ربط الحسابات»."}

    items: list[dict[str, str]] = []
    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
        mail.login(addr, pw)
        mail.select("INBOX", readonly=True)
        q = query.strip()
        if q:
            safe_q = q.replace('"', "").replace("\n", " ")[:80]
            status, data = mail.search("UTF-8", f'TEXT "{safe_q}"'.encode("utf-8"))
        else:
            status, data = mail.search(None, "ALL")
        if status == "OK" and data and data[0]:
            ids = data[0].split()[-max(1, min(15, limit)):][::-1]
            for msg_id in ids:
                st, msg_data = mail.fetch(msg_id, "(BODY.PEEK[])")
                if st != "OK" or not msg_data:
                    continue
                raw_bytes = msg_data[0][1]
                if not isinstance(raw_bytes, bytes):
                    continue
                parsed = email.message_from_bytes(raw_bytes)
                items.append({
                    "from": _decode_mime_words(parsed.get("From")),
                    "subject": _decode_mime_words(parsed.get("Subject")),
                    "date": str(parsed.get("Date") or ""),
                    "snippet": _extract_plain_snippet(parsed),
                })
        mail.logout()
        summary = (
            "\n\n".join(
                f"- من: {it['from']} | العنوان: {it['subject']}\n  {it['snippet'][:200]}"
                for it in items
            )
            if items
            else "مفيش رسائل مطابقة في البريد الوارد."
        )
        return {"ok": True, "items": items, "count": len(items), "text": summary}
    except Exception as exc:
        return {"ok": False, "items": [], "text": f"تعذر البحث في Gmail: {exc}"}


def send_gmail_message(
    *,
    to_email: str,
    subject: str,
    body: str,
    settings: SoonySettings | None = None,
    from_email: str = "",
    app_password: str = "",
) -> dict[str, Any]:
    """Sends a real email via Gmail SMTP TLS using linked Gmail credentials."""
    addr = (from_email or (settings.gmail_email if settings else "") or "").strip()
    pw = (app_password or (settings.gmail_app_password if settings else "") or "").strip()
    to_clean = to_email.strip()
    if not addr or not pw:
        return {"ok": False, "text": "حساب Gmail غير مربوط. أدخل الإيميل و App Password أولاً."}
    if not to_clean or "@" not in to_clean:
        return {"ok": False, "text": "أدخل عنوان بريد إلكتروني صحيح للمُرسَل إليه."}

    try:
        msg = EmailMessage()
        msg["From"] = addr
        msg["To"] = to_clean
        msg["Subject"] = subject.strip() or "رسالة من مساعدك سوني"
        msg.set_content(body.strip() or "")
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.login(addr, pw)
            smtp.send_message(msg)
        return {"ok": True, "text": f"تم إرسال الإيميل بنجاح إلى {to_clean} (العنوان: {msg['Subject']})."}
    except Exception as exc:
        return {"ok": False, "text": f"تعذر إرسال الإيميل عبر Gmail: {exc}"}
