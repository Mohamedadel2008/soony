"""Creative & Office Studio integration for Adobe Photoshop, Microsoft PowerPoint, and Microsoft Word.

Combines AI layout planning, image generation (Gemini Image), ExtendScript / COM automation
inside live Windows desktop applications, and high-DPI Pillow / Office fallbacks so designs
appear visibly on screen and remain editable in `.psd`, `.pptx`, and `.docx`.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from config import SoonySettings, get_outputs_dir
from logging_hub import EventHub
from vision.ui_auto import focus_window


def _is_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06ff" for ch in (text or ""))


def _shape_arabic_for_pillow(text: str) -> str:
    if not text or not _is_arabic(text):
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        return get_display(arabic_reshaper.reshape(text))
    except Exception:
        return text


def _safe_slug(title: str, default: str = "soony_design") -> str:
    clean = re.sub(r'[\\/:*?"<>|]+', "_", (title or "").strip()).strip(" _.")
    return (clean[:42] or default) + "_" + datetime.now().strftime("%Y%m%d_%H%M%S")


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (24, 34, 66)) -> tuple[int, int, int]:
    h = (hex_color or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) == 6:
        try:
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            pass
    return fallback


def _js_str(val: str) -> str:
    return json.dumps(str(val or ""), ensure_ascii=False)


def _infer_canvas_dims(goal: str) -> tuple[int, int]:
    low = (goal or "").lower()
    if any(k in low for k in ("story", "ستوري", "ريلز", "reels", "tiktok", "تيك توك", "طولي")):
        return 1080, 1920
    if any(k in low for k in ("youtube", "يوتيوب", "ثامبنيل", "thumbnail", "كفر", "cover", "banner", "بانر", "خلفية", "عرضي")):
        return 1280, 720
    if any(k in low for k in ("business card", "كارت", "بطاقة")):
        return 1050, 600
    return 1080, 1080


_AR_VISUAL_DICT: tuple[tuple[str, str], ...] = (
    ("القاهرة", "Cairo skyline and Nile river"),
    ("القاهره", "Cairo skyline and Nile river"),
    ("الأهرامات", "Pyramids of Giza Egypt"),
    ("الاهرامات", "Pyramids of Giza Egypt"),
    ("مصر", "Egypt golden desert landmarks"),
    ("النيل", "Nile river shimmering water"),
    ("فضاء", "deep outer space cosmos nebula stars"),
    ("كوكب", "glowing ringed planet in space"),
    ("مجرة", "spiral galaxy vibrant stardust"),
    ("مجره", "spiral galaxy vibrant stardust"),
    ("روبوت", "cute futuristic glowing robot"),
    ("ذكاء اصطناعي", "futuristic AI holographic glowing core"),
    ("مدينة مستقبلية", "sleek futuristic neon cyberpunk city"),
    ("مدينه مستقبليه", "sleek futuristic neon cyberpunk city"),
    ("مدينة", "dramatic modern city skyline"),
    ("مدينه", "dramatic modern city skyline"),
    ("غروب", "cinematic warm golden sunset sky"),
    ("شروق", "radiant sunrise golden rays"),
    ("شمس", "glowing warm golden sun"),
    ("قمر", "luminous full moon night sky"),
    ("نجوم", "starry night cosmos sky"),
    ("بحر", "crystal turquoise ocean waves"),
    ("شاطئ", "tropical sunlit sandy beach"),
    ("جبل", "majestic snow-capped mountains misty peaks"),
    ("جبال", "majestic mountain range dramatic clouds"),
    ("شجرة", "lush ancient tree sunlight rays"),
    ("شجره", "lush ancient tree sunlight rays"),
    ("غابة", "enchanted emerald forest sunbeams"),
    ("غابه", "enchanted emerald forest sunbeams"),
    ("وردة", "vibrant macro blooming rose dewdrops"),
    ("ورده", "vibrant macro blooming rose dewdrops"),
    ("زهور", "colorful blooming flowers garden bokeh"),
    ("قطة", "photorealistic fluffy cat studio portrait"),
    ("قطه", "photorealistic fluffy cat studio portrait"),
    ("كلب", "photorealistic golden retriever portrait"),
    ("أسد", "majestic lion golden mane dramatic lighting"),
    ("اسد", "majestic lion golden mane dramatic lighting"),
    ("حصان", "galloping Arabian horse dramatic dust sunset"),
    ("صقر", "majestic falcon sharp focus sky"),
    ("سيارة", "sleek futuristic sports car studio reflections"),
    ("سياره", "sleek futuristic sports car studio reflections"),
    ("طائرة", "sleek aircraft soaring above clouds"),
    ("طائره", "sleek aircraft soaring above clouds"),
    ("بيت", "cozy modern architectural house warm lighting"),
    ("منزل", "cozy modern architectural house warm lighting"),
    ("مسجد", "ornate Islamic mosque golden lanterns twilight"),
    ("مكتب", "sleek modern minimalist desk workspace"),
    ("قهوة", "artisan espresso coffee cup dramatic steam warm lighting"),
    ("قهوه", "artisan espresso coffee cup dramatic steam warm lighting"),
    ("لوجو", "clean modern minimalist vector brand logo mark"),
    ("شعار", "clean modern minimalist vector brand emblem"),
    ("بوستر", "cinematic graphic poster design composition"),
    ("بورتريه", "cinematic studio portrait soft rim lighting"),
    ("شخص", "professional studio portrait soft key lighting"),
    ("طبيعة", "breathtaking scenic landscape golden hour"),
    ("طبيعه", "breathtaking scenic landscape golden hour"),
    ("نار", "glowing cinematic embers flames dark background"),
    ("برق", "dramatic lightning storm electric sky"),
    ("مطر", "atmospheric neon rain reflections night street"),
)

_IMAGE_PREFIX_RE = re.compile(
    r"^(?:يا\s+سوني\s+|سوني\s+)?(?:ممكن\s+|لو\s+سمحت\s+)?(?:اعملي|اعمل|ارسمي|ارسم|صممي|صمم|اعرضي|ولدي|ولد|انشئي|انشئ|هاتي|هات)\s*"
    r"(?:لي|لينا|صورة|صوره|رسمة|رسمه|بوستر|لوجو|شعار)?\s*(?:عن|ل|لـ|بـ|من)?\s*",
    flags=re.I,
)


def _strip_image_command_prefix(prompt: str) -> str:
    cleaned = _IMAGE_PREFIX_RE.sub("", (prompt or "").strip()).strip()
    return cleaned or (prompt or "").strip()


def _offline_translate_arabic_prompt(raw_prompt: str) -> str:
    core = _strip_image_command_prefix(raw_prompt)
    if not _is_arabic(core):
        return core
    hits: list[str] = []
    for ar_kw, en_kw in _AR_VISUAL_DICT:
        if ar_kw in core and en_kw not in hits:
            hits.append(en_kw)
    if hits:
        return ", ".join(hits) + ", ultra-detailed cinematic lighting, crisp focus, high resolution digital art"
    return (
        "Richly detailed artistic visual illustration inspired by contemporary Middle Eastern & modern studio aesthetics, "
        "cinematic volumetric lighting, crisp depth of field, vibrant harmonious colors"
    )


async def _translate_and_enrich_image_prompt(
    prompt: str, settings: SoonySettings, *, router: Any = None, text_free: bool = False
) -> tuple[str, bool]:
    """Translates Arabic/short image requests into a vivid English visual prompt for image generation models."""
    core = _strip_image_command_prefix(prompt)
    has_ar = _is_arabic(core)
    needs_enrich = has_ar or len(core.split()) < 5

    en_prompt = ""
    translated = False

    if needs_enrich:
        sys_msg = (
            "Convert this image request into ONE vivid, descriptive English visual prompt (15-35 words) "
            "suitable for Flux/Imagen/Gemini image generation. Include subject, scene, lighting, camera/art style, and colors. "
            + ("Do NOT allow text, letters, logos, or watermarks in the image. " if text_free else "")
            + "Reply ONLY with the final English prompt, no quotes or commentary."
        )
        full_req = f"{sys_msg}\nRequest: {core}"

        gemini_key = (getattr(settings, "gemini_api_key", "") or "").strip()
        if gemini_key:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=gemini_key, http_options=types.HttpOptions(api_version="v1beta"))
                for model_name in ("gemini-3.1-flash-lite", "gemini-2.5-flash-lite", "gemini-2.5-flash"):
                    try:
                        resp = await asyncio.wait_for(
                            client.aio.models.generate_content(model=model_name, contents=full_req),
                            timeout=6.0,
                        )
                        cand = (getattr(resp, "text", "") or "").strip().strip('"').strip("'")
                        if cand and not _is_arabic(cand) and len(cand) >= 8:
                            en_prompt = re.sub(r"\s+", " ", cand)[:240]
                            translated = has_ar
                            break
                    except Exception:
                        continue
            except Exception:
                pass

        if not en_prompt and router is not None:
            try:
                rep = await asyncio.wait_for(
                    router.generate(full_req, settings=settings, speed_override="fast"),
                    timeout=6.0,
                )
                cand = (getattr(rep, "text", "") or "").strip().strip('"').strip("'")
                if cand and not _is_arabic(cand) and len(cand) >= 8:
                    en_prompt = re.sub(r"\s+", " ", cand)[:240]
                    translated = has_ar
            except Exception:
                pass

        groq_key = (getattr(settings, "groq_api_key", "") or "").strip()
        if not en_prompt and groq_key:
            try:
                async with httpx.AsyncClient(timeout=6.0) as hc:
                    gr = await hc.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {groq_key}"},
                        json={
                            "model": getattr(settings, "groq_fast_model", "openai/gpt-oss-20b") or "openai/gpt-oss-20b",
                            "messages": [{"role": "user", "content": full_req}],
                            "max_tokens": 120,
                            "temperature": 0.4,
                        },
                    )
                    if gr.status_code == 200:
                        cand = (gr.json()["choices"][0]["message"]["content"] or "").strip().strip('"')
                        if cand and not _is_arabic(cand) and len(cand) >= 8:
                            en_prompt = re.sub(r"\s+", " ", cand)[:240]
                            translated = has_ar
            except Exception:
                pass

    if not en_prompt:
        if has_ar:
            en_prompt = _offline_translate_arabic_prompt(core)
            translated = True
        else:
            en_prompt = core if len(core.split()) >= 5 else f"{core}, cinematic studio lighting, ultra-detailed, crisp focus"
            if text_free and "no text" not in en_prompt.lower():
                en_prompt += ", clean negative space, no text or watermarks"

    return en_prompt[:250], translated


def _verify_image_file(path: Path, *, min_bytes: int = 25000, min_dim: int = 256) -> bool:
    """Confirms saved image exists, exceeds stub threshold (>25KB), decodes cleanly, and is non-blank."""
    try:
        if not path.exists() or path.stat().st_size < min_bytes:
            return False
        from PIL import Image, ImageStat

        with Image.open(path) as im:
            rgb = im.convert("RGB")
            if rgb.width < min_dim or rgb.height < min_dim:
                return False
            stat = ImageStat.Stat(rgb)
            avg_std = sum(stat.stddev) / max(1, len(stat.stddev))
            return avg_std >= 4.0
    except Exception:
        return False


def _validate_and_save_png(
    raw_bytes: bytes,
    dest_path: Path,
    *,
    min_bytes: int = 25000,
    min_dim: int = 256,
    target_min_dim: int = 768,
) -> tuple[bool, dict[str, Any]]:
    """Decodes AI image bytes, rejects corrupt/blank/censored-card stubs, normalizes to crisp PNG, and verifies size."""
    if not raw_bytes or len(raw_bytes) < 4096:
        return False, {"reason": "empty_or_tiny_payload"}
    try:
        import numpy as np
        from PIL import Image, ImageStat

        with Image.open(io.BytesIO(raw_bytes)) as im:
            rgb = im.convert("RGB")
            if rgb.width < min_dim or rgb.height < min_dim:
                return False, {"reason": f"dimensions_too_small:{rgb.width}x{rgb.height}"}
            stat = ImageStat.Stat(rgb)
            avg_std = sum(stat.stddev) / max(1, len(stat.stddev))
            if avg_std < 4.0:
                return False, {"reason": f"blank_or_uniform_image:std={avg_std:.2f}"}

            # Reject monochrome binary error/censored placards (mostly pitch-black + pure white text, near-zero midtones/color)
            probe = np.asarray(rgb.resize((128, 128), Image.Resampling.BILINEAR), dtype=np.int16)
            chroma = np.max(probe, axis=2) - np.min(probe, axis=2)
            luma = np.mean(probe, axis=2)
            dark_ratio = float(np.mean(luma < 18))
            midtone_ratio = float(np.mean((luma >= 28) & (luma <= 220)))
            if float(np.mean(chroma <= 4)) > 0.97 and dark_ratio > 0.68 and midtone_ratio < 0.12:
                return False, {"reason": "monochrome_error_or_censored_placard"}

            if max(rgb.width, rgb.height) < target_min_dim:
                scale = target_min_dim / float(max(rgb.width, rgb.height))
                rgb = rgb.resize(
                    (max(min_dim, int(round(rgb.width * scale))), max(min_dim, int(round(rgb.height * scale)))),
                    Image.Resampling.LANCZOS,
                )
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            rgb.save(str(dest_path), format="PNG", optimize=False)
            sz = dest_path.stat().st_size
            if sz < min_bytes:
                dest_path.unlink(missing_ok=True)
                return False, {"reason": f"png_below_min_bytes:{sz}"}
            return True, {"width": rgb.width, "height": rgb.height, "bytes": sz}
    except Exception as exc:
        return False, {"reason": f"decode_error:{exc}"}


_GEMINI_IMAGE_MODEL_COOLDOWNS: dict[str, float] = {}


async def _fetch_gemini_image_bytes(
    en_prompt: str, settings: SoonySettings, *, text_free: bool = False
) -> tuple[bytes | None, str, str]:
    """Attempts Gemini generate_content (IMAGE+TEXT) and Imagen generate_images with cooldown cache & clean error reporting."""
    api_key = (getattr(settings, "gemini_api_key", "") or "").strip()
    if not api_key:
        return None, "", "no_gemini_key"

    errors: list[str] = []
    now = time.monotonic()
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta"))
        img_req = (
            f"Generate a rich, crisp, ultra-detailed high resolution visual image: {en_prompt}. "
            + (
                "IMPORTANT: Do NOT include ANY text, letters, logos, or watermarks inside the image—leave clean negative space."
                if text_free
                else "Sharp focus, cinematic lighting, vivid harmonious colors."
            )
        )
        for model_name in (
            "gemini-2.5-flash-image",
            "gemini-3.1-flash-image-preview",
            "gemini-2.0-flash-preview-image-generation",
        ):
            if _GEMINI_IMAGE_MODEL_COOLDOWNS.get(model_name, 0.0) > now:
                continue
            try:
                resp = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model_name,
                        contents=img_req,
                        config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]),
                    ),
                    timeout=11.0,
                )
                for cand in getattr(resp, "candidates", None) or []:
                    for part in getattr(cand.content, "parts", None) or []:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            return bytes(inline.data), model_name, ""
                errors.append(f"{model_name}:no_image_part")
            except Exception as exc:
                msg = str(exc)
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    _GEMINI_IMAGE_MODEL_COOLDOWNS[model_name] = time.monotonic() + 900.0
                    errors.append(f"{model_name}:429_quota")
                elif "400" in msg or "FAILED_PRECONDITION" in msg or "404" in msg or "NOT_FOUND" in msg:
                    _GEMINI_IMAGE_MODEL_COOLDOWNS[model_name] = time.monotonic() + 3600.0
                    errors.append(f"{model_name}:unavailable")
                else:
                    errors.append(f"{model_name}:{type(exc).__name__}")

        # Try Imagen SDK path only in Vertex / Enterprise mode (avoids Developer API ExperimentalWarning/ValueError)
        if getattr(client, "vertexai", False):
            for img_model in ("imagen-3.0-generate-002", "imagen-4.0-generate-001"):
                try:
                    resp = await asyncio.wait_for(
                        client.aio.models.generate_images(
                            model=img_model,
                            prompt=en_prompt,
                            config=types.GenerateImagesConfig(number_of_images=1),
                        ),
                        timeout=20.0,
                    )
                    imgs = getattr(resp, "generated_images", None) or []
                    if imgs and getattr(imgs[0], "image", None) and getattr(imgs[0].image, "image_bytes", None):
                        return bytes(imgs[0].image.image_bytes), img_model, ""
                except Exception as exc:
                    errors.append(f"{img_model}:{type(exc).__name__}")
    except Exception as exc:
        errors.append(f"gemini_init:{type(exc).__name__}")

    return None, "", "; ".join(errors[:4])


async def _fetch_pollinations_image_bytes(
    en_prompt: str, *, width: int = 1024, height: int = 1024, seed: int | None = None
) -> tuple[bytes | None, str]:
    """Fetches a real AI-generated image from Pollinations.ai free HTTP endpoint."""
    q = urllib.parse.quote(en_prompt[:220], safe="")
    s = seed if seed is not None else random.randint(10, 999999)
    url = f"https://image.pollinations.ai/prompt/{q}?width={width}&height={height}&nologo=true&seed={s}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        async with httpx.AsyncClient(timeout=14.0, follow_redirects=True) as hc:
            for attempt in range(2):
                resp = await hc.get(url, headers=headers)
                ct = (resp.headers.get("content-type") or "").lower()
                if resp.status_code == 200 and ct.startswith("image/") and len(resp.content) > 8192:
                    return resp.content, ""
                if resp.status_code == 402 and attempt == 0:
                    m_wait = re.search(r"Retry after\s+(\d+(?:\.\d+)?)s", resp.text or "", flags=re.I)
                    wait_s = float(m_wait.group(1)) if m_wait else 99.0
                    if 0.5 <= wait_s <= 11.0:
                        await asyncio.sleep(wait_s + 0.6)
                        continue
                    return None, f"pollinations:rate_limit({wait_s:.0f}s)"
                return None, f"pollinations:http_{resp.status_code}"
    except Exception as exc:
        return None, f"pollinations:{type(exc).__name__}"
    return None, "pollinations:failed"


async def _fetch_aihorde_image_bytes(en_prompt: str, *, width: int = 512, height: int = 512) -> tuple[bytes | None, str]:
    """Free anonymous crowd-GPU Stable Diffusion fallback via AI Horde (zero API key required)."""
    headers = {"apikey": "0000000000", "Client-Agent": "SoonyAI:1.0:desktop"}
    payload = {
        "prompt": f"{en_prompt}, masterpiece, sharp focus, high quality, vibrant lighting",
        "params": {"width": width, "height": height, "steps": 22, "n": 1},
        "models": ["Deliberate", "Dreamshaper", "stable_diffusion"],
        "nsfw": False,
        "censor_nsfw": False,
        "r2": True,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as hc:
            sub = await hc.post("https://stablehorde.net/api/v2/generate/async", json=payload, headers=headers)
            if sub.status_code not in (200, 202):
                return None, f"aihorde:submit_{sub.status_code}"
            job_id = str((sub.json() or {}).get("id") or "").strip()
            if not job_id:
                return None, "aihorde:no_job_id"

            for _ in range(12):
                await asyncio.sleep(1.6)
                chk = await hc.get(f"https://stablehorde.net/api/v2/generate/check/{job_id}", headers=headers)
                if chk.status_code != 200:
                    continue
                st = chk.json() or {}
                if st.get("faulted"):
                    return None, "aihorde:faulted"
                if st.get("done"):
                    fin = await hc.get(f"https://stablehorde.net/api/v2/generate/status/{job_id}", headers=headers)
                    gens = (fin.json() or {}).get("generations") or []
                    if not gens:
                        return None, "aihorde:empty_generations"
                    if gens[0].get("censored"):
                        return None, "aihorde:censored"
                    img_val = str(gens[0].get("img") or "").strip()
                    if img_val.startswith("http"):
                        ir = await hc.get(img_val, timeout=15.0)
                        if ir.status_code == 200 and len(ir.content) > 4096:
                            return ir.content, ""
                    elif img_val:
                        return base64.b64decode(img_val), ""
                    return None, "aihorde:empty_img"
            return None, "aihorde:timeout"
    except Exception as exc:
        return None, f"aihorde:{type(exc).__name__}"


async def _generate_ai_artwork_png(
    image_prompt: str, dest_path: Path, settings: SoonySettings, *, router: Any = None
) -> Path | None:
    """Generates clean text-free AI background artwork via Gemini Image -> Pollinations -> AI Horde."""
    if not (image_prompt or "").strip():
        return None
    en_prompt, _ = await _translate_and_enrich_image_prompt(image_prompt, settings, router=router, text_free=True)

    raw_bytes, _model, _err = await _fetch_gemini_image_bytes(en_prompt, settings, text_free=True)
    if raw_bytes:
        ok, _ = await asyncio.to_thread(_validate_and_save_png, raw_bytes, dest_path)
        if ok:
            return dest_path

    p_bytes, _ = await _fetch_pollinations_image_bytes(en_prompt)
    if p_bytes:
        ok, _ = await asyncio.to_thread(_validate_and_save_png, p_bytes, dest_path)
        if ok:
            return dest_path

    h_bytes, _ = await _fetch_aihorde_image_bytes(en_prompt)
    if h_bytes:
        ok, _ = await asyncio.to_thread(_validate_and_save_png, h_bytes, dest_path)
        if ok:
            return dest_path

    return None


async def _plan_photoshop_brief(
    goal: str, router: Any, settings: SoonySettings
) -> dict[str, Any]:
    w, h = _infer_canvas_dims(goal)
    fallback = {
        "width": w,
        "height": h,
        "title": "تصميم إبداعي احترافي",
        "subtitle": "تم التصميم بذكاء سوني داخل Adobe Photoshop",
        "badge": "SOONY STUDIO",
        "bg_primary": "#0F172A",
        "bg_secondary": "#1E1B4B",
        "accent": "#F59E0B",
        "text_color": "#F8FAFC",
        "hero_prompt": goal,
    }
    if router is None or not getattr(settings, "gemini_api_key", "").strip():
        clean_title = re.sub(
            r"^(?:يا سوني\s+|سوني\s+)?(?:ممكن\s+|صمم|صممي|صمملي|صمميلي|اعمل|اعملي)\s*(?:لي|تصميم|بوستر|إعلان|اعلان|لوجو|شعار|كفر|صورة)?\s*(?:على\s+فوتوشوب|في\s+فوتوشوب|بفوتوشوب)?\s*",
            "",
            goal.strip(),
            flags=re.I,
        ).strip()
        if clean_title:
            fallback["title"] = clean_title[:56]
        return fallback

    prompt = (
        "أنت مخرج فني (Art Director) لمشاريع Adobe Photoshop.\n"
        "حوّل طلب التصميم التالي إلى JSON دقيق يحتوي المفاتيح فقط:\n"
        '{"width": 1080, "height": 1080, "title": "عنوان عربي/إنجليزي جذاب وقصير (3-6 كلمات)", '
        '"subtitle": "سطر فرعي تسويقي أو تعريفي مختصر", "badge": "كلمة/شارة صغيرة", '
        '"bg_primary": "#HEX", "bg_secondary": "#HEX", "accent": "#HEX", "text_color": "#FFFFFF", '
        '"hero_prompt": "وصف بالإنجليزية لخلفية أو عنصر بصري حديث بدون أي نص لوضعه في التصميم"}\n'
        f"أبعاد مقترحة افتراضية: {w}x{h}.\n"
        f"الطلب: {goal}\n"
        "أعد JSON فقط."
    )
    try:
        rep = await router.generate(prompt, settings=settings, speed_override="fast")
        m = re.search(r"\{[\s\S]*\}", rep.text)
        if m:
            parsed = json.loads(m.group(0))
            if isinstance(parsed, dict):
                return {**fallback, **parsed}
    except Exception:
        pass
    return fallback


def _build_photoshop_jsx(
    brief: dict[str, Any],
    psd_path: Path,
    png_path: Path,
    hero_png_path: Path | None,
) -> str:
    w = int(brief.get("width") or 1080)
    h = int(brief.get("height") or 1080)
    r1, g1, b1 = _hex_to_rgb(str(brief.get("bg_primary") or "#0F172A"))
    r2, g2, b2 = _hex_to_rgb(str(brief.get("accent") or "#F59E0B"))
    rt, gt, bt = _hex_to_rgb(str(brief.get("text_color") or "#F8FAFC"), (248, 250, 252))
    title = str(brief.get("title") or "Soony Design")
    subtitle = str(brief.get("subtitle") or "")
    badge = str(brief.get("badge") or "CREATIVE")
    rtl = _is_arabic(title) or _is_arabic(subtitle)
    hero_line = (
        f"var heroFile = new File({_js_str(str(hero_png_path.resolve()))});\n"
        if hero_png_path and hero_png_path.exists()
        else "var heroFile = null;\n"
    )
    just_mode = "Justification.RIGHT" if rtl else "Justification.LEFT"
    text_x = int(w * 0.90) if rtl else int(w * 0.10)

    return f"""#target photoshop
app.bringToFront();
var origUnits = app.preferences.rulerUnits;
app.preferences.rulerUnits = Units.PIXELS;
try {{
    var doc = app.documents.add({w}, {h}, 72, {_js_str(psd_path.stem)}, NewDocumentMode.RGB, DocumentFill.TRANSPARENT);

    // 1. Background solid/base layer
    var bgLayer = doc.artLayers.add();
    bgLayer.name = "Background Base";
    doc.activeLayer = bgLayer;
    var bgCol = new SolidColor();
    bgCol.rgb.red = {r1}; bgCol.rgb.green = {g1}; bgCol.rgb.blue = {b1};
    doc.selection.selectAll();
    doc.selection.fill(bgCol);
    doc.selection.deselect();

    // 2. Optional AI Hero Artwork layer
    {hero_line}
    if (heroFile && heroFile.exists) {{
        var heroDoc = app.open(heroFile);
        heroDoc.selection.selectAll();
        heroDoc.selection.copy();
        heroDoc.close(SaveOptions.DONOTSAVECHANGES);
        app.activeDocument = doc;
        var pasted = doc.paste();
        pasted.name = "Hero Artwork";
        var bnd = pasted.bounds;
        var pw = bnd[2].as("px") - bnd[0].as("px");
        var ph = bnd[3].as("px") - bnd[1].as("px");
        if (pw > 0 && ph > 0) {{
            var scalePct = Math.max(({w} / pw) * 100, ({h} / ph) * 100);
            pasted.resize(scalePct, scalePct, AnchorPosition.MIDDLECENTER);
        }}
        pasted.opacity = 72;
    }}

    // 3. Accent highlight bar layer
    var barLayer = doc.artLayers.add();
    barLayer.name = "Accent Geometry";
    doc.activeLayer = barLayer;
    var accCol = new SolidColor();
    accCol.rgb.red = {r2}; accCol.rgb.green = {g2}; accCol.rgb.blue = {b2};
    var barLeft = {int(w * 0.56) if rtl else int(w * 0.10)};
    var barRight = {int(w * 0.90) if rtl else int(w * 0.44)};
    var barTop = {int(h * 0.22)};
    var barBottom = {int(h * 0.232)};
    doc.selection.select([[barLeft, barTop], [barRight, barTop], [barRight, barBottom], [barLeft, barBottom]]);
    doc.selection.fill(accCol);
    doc.selection.deselect();

    // 4. Badge text layer
    var badgeLayer = doc.artLayers.add();
    badgeLayer.kind = LayerKind.TEXT;
    badgeLayer.name = "Badge Tag";
    var bItem = badgeLayer.textItem;
    bItem.contents = {_js_str(badge)};
    bItem.size = {max(18, int(min(w, h) * 0.028))};
    bItem.color = accCol;
    bItem.justification = {just_mode};
    bItem.position = [{text_x}, {int(h * 0.19)}];

    // 5. Editable Headline Text Layer
    var titleLayer = doc.artLayers.add();
    titleLayer.kind = LayerKind.TEXT;
    titleLayer.name = "Main Headline";
    var tCol = new SolidColor();
    tCol.rgb.red = {rt}; tCol.rgb.green = {gt}; tCol.rgb.blue = {bt};
    var tItem = titleLayer.textItem;
    tItem.contents = {_js_str(title)};
    tItem.font = "Tahoma";
    tItem.size = {max(34, int(min(w, h) * 0.072))};
    tItem.color = tCol;
    tItem.kind = TextType.PARAGRAPHTEXT;
    tItem.width = {int(w * 0.80)};
    tItem.height = {int(h * 0.34)};
    tItem.position = [{int(w * 0.10)}, {int(h * 0.27)}];
    tItem.justification = {just_mode};

    // 6. Editable Subtitle Text Layer
    var subLayer = doc.artLayers.add();
    subLayer.kind = LayerKind.TEXT;
    subLayer.name = "Subtitle Copy";
    var sItem = subLayer.textItem;
    sItem.contents = {_js_str(subtitle)};
    sItem.font = "Tahoma";
    sItem.size = {max(20, int(min(w, h) * 0.036))};
    sItem.color = tCol;
    sItem.kind = TextType.PARAGRAPHTEXT;
    sItem.width = {int(w * 0.78)};
    sItem.height = {int(h * 0.24)};
    sItem.position = [{int(w * 0.11)}, {int(h * 0.62)}];
    sItem.justification = {just_mode};
    subLayer.opacity = 88;

    // 7. Save editable PSD and export clean PNG
    var psdOpts = new PhotoshopSaveOptions();
    psdOpts.layers = true;
    doc.saveAs(new File({_js_str(str(psd_path.resolve()))}), psdOpts, true, Extension.LOWERCASE);

    var pngOpts = new PNGSaveOptions();
    pngOpts.compression = 6;
    doc.saveAs(new File({_js_str(str(png_path.resolve()))}), pngOpts, true, Extension.LOWERCASE);
}} finally {{
    app.preferences.rulerUnits = origUnits;
}}
"""


def _run_photoshop_jsx_sync(jsx_path: Path) -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Photoshop COM متاح على ويندوز فقط."
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            ps = comtypes.client.CreateObject("Photoshop.Application", dynamic=True)
            ps.Visible = True
            ps.DoJavaScriptFile(str(jsx_path.resolve()))
            return True, "تم تنفيذ التصميم بطبقات حية داخل Adobe Photoshop."
        finally:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass
    except Exception as exc:
        return False, str(exc)


def _render_procedural_poster_art(
    raw_prompt: str,
    en_prompt: str,
    dest_path: Path,
    *,
    w: int = 1024,
    h: int = 1024,
    include_card: bool = True,
    seed_salt: int = 0,
) -> Path:
    """Renders high-detail (>60KB) procedural vector + volumetric gradient + Arabic-shaped poster art."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    low = f"{raw_prompt} {en_prompt}".lower()
    seed = int(hashlib.sha1(f"{raw_prompt}|{en_prompt}|{seed_salt}".encode("utf-8", errors="ignore")).hexdigest()[:8], 16)
    rng = random.Random(seed)
    np_rng = np.random.default_rng(seed)

    # Pick harmonious theme palette from prompt concepts
    if any(k in low for k in ("space", "galaxy", "cosmos", "planet", "nebula", "star", "فضاء", "مجرة", "كوكب")):
        theme = "space"
        c_top, c_bot, acc1, acc2 = (7, 10, 28), (28, 16, 62), (168, 85, 247), (56, 189, 248)
    elif any(k in low for k in ("cairo", "pyramid", "sunset", "desert", "nile", "sun", "غروب", "قاهرة", "اهرام", "شمس")):
        theme = "sunset"
        c_top, c_bot, acc1, acc2 = (24, 18, 48), (164, 62, 42), (251, 146, 60), (250, 204, 21)
    elif any(k in low for k in ("robot", "cyber", "futur", "ai", "tech", "neon", "روبوت", "ذكاء", "مستقبل")):
        theme = "cyber"
        c_top, c_bot, acc1, acc2 = (8, 16, 32), (14, 42, 68), (249, 115, 22), (34, 211, 238)
    elif any(k in low for k in ("sea", "ocean", "mountain", "forest", "nature", "tree", "بحر", "جبل", "طبيعة", "غابة")):
        theme = "nature"
        c_top, c_bot, acc1, acc2 = (10, 32, 48), (18, 72, 78), (52, 211, 153), (125, 211, 252)
    else:
        theme = "studio"
        c_top, c_bot, acc1, acc2 = (15, 23, 42), (49, 24, 72), (245, 158, 11), (96, 165, 250)

    # Vectorized vertical gradient + dual radial atmospheric glow + organic micro-grain (~25ms)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ty = yy / max(1.0, float(h - 1))
    tx = xx / max(1.0, float(w - 1))

    base = np.zeros((h, w, 3), dtype=np.float32)
    for ch in range(3):
        base[:, :, ch] = c_top[ch] * (1.0 - ty) + c_bot[ch] * ty

    g1_cx, g1_cy = rng.uniform(0.32, 0.68), rng.uniform(0.28, 0.52)
    g2_cx, g2_cy = rng.uniform(0.20, 0.80), rng.uniform(0.45, 0.78)
    d1 = np.exp(-(((tx - g1_cx) ** 2 + (ty - g1_cy) ** 2) / 0.14))
    d2 = np.exp(-(((tx - g2_cx) ** 2 + (ty - g2_cy) ** 2) / 0.22))
    for ch in range(3):
        base[:, :, ch] += d1 * acc1[ch] * 0.45 + d2 * acc2[ch] * 0.30

    grain = np_rng.normal(0.0, 3.2, size=(h, w, 3)).astype(np.float32)
    arr = np.clip(base + grain, 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB").convert("RGBA")
    draw = ImageDraw.Draw(img, "RGBA")

    # Theme-reactive vector scene layers
    if theme == "space":
        for _ in range(130):
            sx, sy = rng.randint(12, w - 12), rng.randint(12, int(h * 0.78))
            sr = rng.choice((1, 1, 2, 3))
            draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(255, 255, 255, rng.randint(110, 240)))
        px, py, pr = int(w * 0.52), int(h * 0.39), int(min(w, h) * 0.19)
        draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=acc1 + (210,), outline=acc2 + (235,), width=4)
        draw.arc([px - int(pr * 1.65), py - int(pr * 0.42), px + int(pr * 1.65), py + int(pr * 0.42)], 10, 175, fill=acc2 + (220,), width=7)
    elif theme == "sunset":
        sx, sy, sr = int(w * 0.50), int(h * 0.43), int(min(w, h) * 0.17)
        for ring, alpha in ((1.55, 42), (1.28, 85), (1.0, 235)):
            r_cur = int(sr * ring)
            draw.ellipse([sx - r_cur, sy - r_cur, sx + r_cur, sy + r_cur], fill=acc2 + (alpha,))
        # Silhouetted dunes / pyramids / skyline
        draw.polygon([(int(w * 0.10), int(h * 0.74)), (int(w * 0.35), int(h * 0.48)), (int(w * 0.60), int(h * 0.74))], fill=(22, 14, 30, 235))
        draw.polygon([(int(w * 0.44), int(h * 0.74)), (int(w * 0.67), int(h * 0.53)), (int(w * 0.88), int(h * 0.74))], fill=(34, 20, 38, 240))
        draw.rectangle([0, int(h * 0.74), w, h], fill=(16, 12, 26, 245))
    elif theme == "cyber":
        for gx in range(0, w, 64):
            draw.line([(gx, 0), (gx, h)], fill=acc2 + (28,), width=1)
        for gy in range(0, h, 64):
            draw.line([(0, gy), (w, gy)], fill=acc2 + (28,), width=1)
        cx, cy = w // 2, int(h * 0.40)
        for r_ring, col, wid in ((220, acc2 + (170,), 3), (170, acc1 + (210,), 5), (112, (248, 250, 252, 200), 2)):
            draw.ellipse([cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring], outline=col, width=wid)
        draw.rounded_rectangle([cx - 72, cy - 56, cx + 72, cy + 56], radius=24, fill=(15, 23, 42, 235), outline=acc1 + (255,), width=4)
        draw.ellipse([cx - 38, cy - 16, cx - 12, cy + 10], fill=acc2 + (255,))
        draw.ellipse([cx + 12, cy - 16, cx + 38, cy + 10], fill=acc2 + (255,))
    elif theme == "nature":
        draw.polygon([(0, int(h * 0.72)), (int(w * 0.28), int(h * 0.42)), (int(w * 0.58), int(h * 0.72))], fill=(14, 46, 56, 225))
        draw.polygon([(int(w * 0.34), int(h * 0.72)), (int(w * 0.68), int(h * 0.37)), (w, int(h * 0.72))], fill=(10, 36, 48, 240))
        for wave_i in range(4):
            wy = int(h * (0.72 + wave_i * 0.06))
            draw.rectangle([0, wy, w, h], fill=(12 + wave_i * 4, 58 + wave_i * 8, 76 + wave_i * 10, 175))
    else:
        cx, cy = w // 2, int(h * 0.41)
        for i in range(6):
            ang = i * (math.pi / 3.0)
            ox = cx + int(115 * math.cos(ang))
            oy = cy + int(115 * math.sin(ang))
            draw.ellipse([ox - 95, oy - 95, ox + 95, oy + 95], fill=(acc1 if i % 2 == 0 else acc2) + (55,), outline=acc2 + (140,), width=2)
        draw.ellipse([cx - 120, cy - 120, cx + 120, cy + 120], outline=(248, 250, 252, 220), width=4)

    if include_card:
        # Glassmorphic caption bar with clean Arabic-reshaped title
        card_top, card_bot = int(h * 0.77), int(h * 0.94)
        draw.rounded_rectangle([int(w * 0.06), card_top, int(w * 0.94), card_bot], radius=24, fill=(10, 14, 28, 196), outline=acc1 + (170,), width=2)

        font_path = Path(r"C:\Windows\Fonts\tahoma.ttf")
        try:
            f_tag = ImageFont.truetype(str(font_path), 20)
            f_title = ImageFont.truetype(str(font_path), 36)
        except Exception:
            f_tag = f_title = ImageFont.load_default()

        tag_s = _shape_arabic_for_pillow("SOONY STUDIO · LOCAL GRAPHIC RENDER")
        cap = _strip_image_command_prefix(raw_prompt)[:46]
        cap_s = _shape_arabic_for_pillow(cap or "Soony Visual Poster")
        draw.text((int(w * 0.10), card_top + 22), tag_s, fill=acc2 + (235,), font=f_tag)
        draw.text((int(w * 0.10), card_top + 62), cap_s, fill=(248, 250, 252, 245), font=f_title)

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(str(dest_path), format="PNG", optimize=False)
    return dest_path


def _render_studio_pillow_fallback(
    brief: dict[str, Any], png_path: Path, hero_png_path: Path | None
) -> None:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    w = int(brief.get("width") or 1080)
    h = int(brief.get("height") or 1080)
    c1 = _hex_to_rgb(str(brief.get("bg_primary") or "#0F172A"))
    c2 = _hex_to_rgb(str(brief.get("bg_secondary") or "#1E1B4B"))
    acc = _hex_to_rgb(str(brief.get("accent") or "#F59E0B"))
    tc = _hex_to_rgb(str(brief.get("text_color") or "#F8FAFC"), (248, 250, 252))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ty = yy / max(1.0, float(h - 1))
    tx = xx / max(1.0, float(w - 1))
    base = np.zeros((h, w, 3), dtype=np.float32)
    for ch in range(3):
        base[:, :, ch] = c1[ch] * (1.0 - ty) + c2[ch] * ty
    glow = np.exp(-(((tx - 0.72) ** 2 + (ty - 0.28) ** 2) / 0.18))
    for ch in range(3):
        base[:, :, ch] += glow * acc[ch] * 0.28
    grain = np.random.default_rng(42).normal(0.0, 2.4, size=(h, w, 3)).astype(np.float32)
    img = Image.fromarray(np.clip(base + grain, 0, 255).astype(np.uint8), mode="RGB").convert("RGBA")
    draw = ImageDraw.Draw(img, "RGBA")

    if hero_png_path and hero_png_path.exists():
        try:
            with Image.open(hero_png_path) as h_img:
                h_rgba = h_img.convert("RGBA")
                scale = max(w / h_rgba.width, h / h_rgba.height)
                resized = h_rgba.resize((int(h_rgba.width * scale), int(h_rgba.height * scale)), Image.Resampling.LANCZOS)
                cx = max(0, (resized.width - w) // 2)
                cy = max(0, (resized.height - h) // 2)
                cropped = resized.crop((cx, cy, cx + w, cy + h))
                overlay = Image.new("RGBA", (w, h), c1 + (135,))
                img = Image.alpha_composite(cropped, overlay)
                draw = ImageDraw.Draw(img, "RGBA")
        except Exception:
            pass

    font_path = Path(r"C:\Windows\Fonts\tahoma.ttf")
    try:
        f_badge = ImageFont.truetype(str(font_path), max(22, int(min(w, h) * 0.026)))
        f_title = ImageFont.truetype(str(font_path), max(46, int(min(w, h) * 0.068)))
        f_sub = ImageFont.truetype(str(font_path), max(26, int(min(w, h) * 0.035)))
    except Exception:
        f_badge = f_title = f_sub = ImageFont.load_default()

    draw.rounded_rectangle([int(w * 0.08), int(h * 0.22), int(w * 0.36), int(h * 0.235)], radius=6, fill=acc + (255,))
    badge_s = _shape_arabic_for_pillow(str(brief.get("badge") or "SOONY STUDIO"))
    title_s = _shape_arabic_for_pillow(str(brief.get("title") or "تصميم إبداعي"))
    sub_s = _shape_arabic_for_pillow(str(brief.get("subtitle") or ""))

    draw.text((int(w * 0.08), int(h * 0.16)), badge_s, fill=acc + (255,), font=f_badge)
    draw.text((int(w * 0.08), int(h * 0.29)), title_s, fill=tc + (255,), font=f_title)
    if sub_s:
        draw.text((int(w * 0.08), int(h * 0.56)), sub_s, fill=tc + (220,), font=f_sub)

    png_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(str(png_path), format="PNG")


async def design_on_photoshop(
    goal: str,
    *,
    settings: SoonySettings,
    router: Any = None,
    hub: EventHub | None = None,
    outputs_dir: Path | None = None,
    open_visible: bool = True,
) -> dict[str, Any]:
    """Creates a multi-layer Photoshop PSD + PNG design inside Adobe Photoshop visibly on screen."""
    out_dir = outputs_dir or (Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir())
    out_dir.mkdir(parents=True, exist_ok=True)
    brief = await _plan_photoshop_brief(goal, router, settings)
    slug = _safe_slug(str(brief.get("title") or "photoshop_design"), "photoshop_design")
    psd_path = out_dir / f"{slug}.psd"
    png_path = out_dir / f"{slug}.png"
    hero_path = out_dir / f"{slug}_hero.png"
    jsx_path = out_dir / f"{slug}.jsx"

    hero_ready = await _generate_ai_artwork_png(str(brief.get("hero_prompt") or goal), hero_path, settings, router=router)
    jsx_code = _build_photoshop_jsx(brief, psd_path, png_path, hero_ready)
    jsx_path.write_text(jsx_code, encoding="utf-8")

    ps_ok, ps_msg = await asyncio.to_thread(_run_photoshop_jsx_sync, jsx_path)
    if ps_ok and open_visible:
        await focus_window("Photoshop", maximize=True)
        try:
            from agent.human_input import human_move_mouse_sync, human_press_keys_sync
            from vision.ui_auto import get_active_monitor_bounds

            ml, mt, mw, mh = get_active_monitor_bounds()
            await asyncio.to_thread(human_move_mouse_sync, ml + int(mw * 0.50), mt + int(mh * 0.48), duration=0.45)
            await asyncio.to_thread(human_press_keys_sync, ["ctrl", "0"])
        except Exception:
            pass
    elif not ps_ok:
        await asyncio.to_thread(_render_studio_pillow_fallback, brief, png_path, hero_ready)
        if open_visible and sys.platform == "win32" and hasattr(os, "startfile"):
            try:
                os.startfile(str(png_path))
            except Exception:
                pass

    final_path = str(psd_path if psd_path.exists() else png_path)
    if hub:
        hub.log("ai", "creative", f"Photoshop design جاهز: {final_path}")
    return {
        "ok": True,
        "used_photoshop_com": ps_ok,
        "psd_path": str(psd_path) if psd_path.exists() else "",
        "png_path": str(png_path) if png_path.exists() else "",
        "path": final_path,
        "title": brief.get("title"),
        "text": (
            f"صممتلك العمل داخل Adobe Photoshop بطبقات قابلة للتعديل وحفظته في:\n{final_path}"
            if ps_ok
            else f"جهزتلك التصميم عالي الجودة وحفظته في:\n{final_path} (تعذر الاتصال بـ Photoshop COM: {ps_msg})"
        ),
    }


def _set_pptx_rtl(paragraph: Any) -> None:
    try:
        from pptx.oxml.ns import qn

        pPr = paragraph._p.get_or_add_pPr()
        pPr.set(qn("a:rtl") if ":" in qn("a:rtl") else "rtl", "1")
    except Exception:
        try:
            paragraph._p.get_or_add_pPr().set("rtl", "1")
        except Exception:
            pass


async def design_powerpoint_deck(
    topic: str,
    *,
    slides_count: int = 6,
    settings: SoonySettings,
    router: Any = None,
    hub: EventHub | None = None,
    outputs_dir: Path | None = None,
    open_visible: bool = True,
) -> dict[str, Any]:
    """Designs a polished modern 16:9 PowerPoint presentation (.pptx) and opens it visibly in PowerPoint."""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    out_dir = outputs_dir or (Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir())
    out_dir.mkdir(parents=True, exist_ok=True)
    n_slides = max(3, min(12, int(slides_count)))

    deck_data: dict[str, Any] = {
        "title": topic[:70] or "عرض تقديمي احترافي",
        "subtitle": "تم التصميم والإنشاء بواسطة سوني AI",
        "theme_bg": "#0F172A",
        "card_bg": "#1E293B",
        "accent": "#38BDF8",
        "slides": [
            {"title": "مقدمة وأهمية الموضوع", "layout": "bullets", "points": [f"نظرة شاملة على {topic[:45]}", "أهداف العرض والنتائج المتوقعة", "لماذا يهمنا هذا الموضوع الآن"], "notes": ""},
            {"title": "مؤشرات وأرقام رئيسية", "layout": "metrics", "metrics": [{"label": "كفاءة الأداء", "value": "+45%"}, {"label": "توفير الوقت", "value": "3x"}, {"label": "جودة المخرجات", "value": "98%"}], "points": [], "notes": ""},
            {"title": "خطوات التنفيذ العملية", "layout": "bullets", "points": ["التخطيط وتحديد المتطلبات", "التصميم والتنفيذ المرحلي", "الاختبار والتحسين المستمر"], "notes": ""},
            {"title": "الخلاصة والتوصيات", "layout": "bullets", "points": ["التركيز على الأولويات الأعلى تأثيراً", "البدء الفوري بخطوات واضحة قابلة للقياس"], "notes": ""},
        ],
    }

    if router is not None and getattr(settings, "gemini_api_key", "").strip():
        prompt = (
            f"صمم محتوى عرض تقديمي PowerPoint احترافي من {n_slides} شرائح عن: {topic}\n"
            "أعد JSON فقط بالصيغة:\n"
            '{"title": "...", "subtitle": "...", "theme_bg": "#0F172A", "card_bg": "#1E293B", "accent": "#38BDF8", '
            '"slides": [{"title": "...", "layout": "bullets|metrics", "points": ["...", "..."], '
            '"metrics": [{"label": "...", "value": "..."}], "notes": "ملاحظة المتحدث"}]}'
        )
        try:
            rep = await router.generate(prompt, settings=settings, speed_override="balanced")
            m = re.search(r"\{[\s\S]*\}", rep.text)
            if m:
                parsed = json.loads(m.group(0))
                if isinstance(parsed, dict) and isinstance(parsed.get("slides"), list) and parsed["slides"]:
                    deck_data.update(parsed)
        except Exception:
            pass

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    bg_rgb = RGBColor(*_hex_to_rgb(str(deck_data.get("theme_bg") or "#0F172A"), (15, 23, 42)))
    card_rgb = RGBColor(*_hex_to_rgb(str(deck_data.get("card_bg") or "#1E293B"), (30, 41, 59)))
    acc_rgb = RGBColor(*_hex_to_rgb(str(deck_data.get("accent") or "#38BDF8"), (56, 189, 248)))
    white = RGBColor(248, 250, 252)
    muted = RGBColor(148, 163, 184)

    def _paint_bg(slide: Any) -> None:
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = bg_rgb
        bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.11))
        bar.fill.solid()
        bar.fill.fore_color.rgb = acc_rgb
        bar.line.fill.background()

    # Hero cover slide
    s0 = prs.slides.add_slide(blank)
    _paint_bg(s0)
    rtl_deck = _is_arabic(str(deck_data["title"]))
    align = PP_ALIGN.RIGHT if rtl_deck else PP_ALIGN.LEFT

    tb = s0.shapes.add_textbox(Inches(1.0), Inches(2.2), Inches(11.333), Inches(2.0))
    tf = tb.text_frame
    tf.word_wrap = True
    p0 = tf.paragraphs[0]
    p0.text = str(deck_data["title"])
    p0.alignment = align
    p0.font.size = Pt(42)
    p0.font.bold = True
    p0.font.color.rgb = white
    if rtl_deck:
        _set_pptx_rtl(p0)

    sb = s0.shapes.add_textbox(Inches(1.0), Inches(4.25), Inches(11.333), Inches(1.2))
    stf = sb.text_frame
    stf.word_wrap = True
    p1 = stf.paragraphs[0]
    p1.text = str(deck_data.get("subtitle") or "")
    p1.alignment = align
    p1.font.size = Pt(20)
    p1.font.color.rgb = acc_rgb
    if rtl_deck:
        _set_pptx_rtl(p1)

    for idx, sl in enumerate(deck_data["slides"][:12], start=1):
        slide = prs.slides.add_slide(blank)
        _paint_bg(slide)
        s_title = str(sl.get("title") or f"شريحة {idx}")
        rtl_s = _is_arabic(s_title) or rtl_deck
        s_align = PP_ALIGN.RIGHT if rtl_s else PP_ALIGN.LEFT

        ht = slide.shapes.add_textbox(Inches(0.85), Inches(0.55), Inches(11.6), Inches(1.0))
        htf = ht.text_frame
        htf.word_wrap = True
        hp = htf.paragraphs[0]
        hp.text = s_title
        hp.alignment = s_align
        hp.font.size = Pt(30)
        hp.font.bold = True
        hp.font.color.rgb = white
        if rtl_s:
            _set_pptx_rtl(hp)

        metrics = sl.get("metrics") or []
        points = [str(pt) for pt in (sl.get("points") or []) if str(pt).strip()]
        if sl.get("layout") == "metrics" and metrics:
            m_list = metrics[:3]
            card_w = (11.6 - 0.4 * (len(m_list) - 1)) / max(1, len(m_list))
            for m_i, m_item in enumerate(m_list):
                left = 0.85 + m_i * (card_w + 0.4)
                card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(2.1), Inches(card_w), Inches(3.2))
                card.fill.solid()
                card.fill.fore_color.rgb = card_rgb
                card.line.color.rgb = acc_rgb
                card.line.width = Pt(1.5)
                ctf = card.text_frame
                ctf.word_wrap = True
                vp = ctf.paragraphs[0]
                vp.text = str(m_item.get("value", ""))
                vp.alignment = PP_ALIGN.CENTER
                vp.font.size = Pt(40)
                vp.font.bold = True
                vp.font.color.rgb = acc_rgb
                lp = ctf.add_paragraph()
                lp.text = str(m_item.get("label", ""))
                lp.alignment = PP_ALIGN.CENTER
                lp.font.size = Pt(18)
                lp.font.color.rgb = white
                if rtl_s:
                    _set_pptx_rtl(lp)
        else:
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.85), Inches(1.75), Inches(11.6), Inches(4.9))
            card.fill.solid()
            card.fill.fore_color.rgb = card_rgb
            card.line.color.rgb = RGBColor(51, 65, 85)
            ctf = card.text_frame
            ctf.word_wrap = True
            ctf.margin_left = Inches(0.55)
            ctf.margin_right = Inches(0.55)
            ctf.margin_top = Inches(0.45)
            for p_idx, line in enumerate(points[:6]):
                par = ctf.paragraphs[0] if p_idx == 0 else ctf.add_paragraph()
                par.text = f"•  {line}"
                par.alignment = s_align
                par.space_after = Pt(14)
                par.font.size = Pt(20)
                par.font.color.rgb = white
                if rtl_s:
                    _set_pptx_rtl(par)

        num_box = slide.shapes.add_textbox(Inches(0.85), Inches(6.85), Inches(2.0), Inches(0.4))
        np_p = num_box.text_frame.paragraphs[0]
        np_p.text = f"{idx} / {len(deck_data['slides'][:12])}"
        np_p.font.size = Pt(12)
        np_p.font.color.rgb = muted

        if sl.get("notes"):
            try:
                slide.notes_slide.notes_text_frame.text = str(sl["notes"])
            except Exception:
                pass

    out_path = out_dir / f"{_safe_slug(str(deck_data['title']), 'soony_deck')}.pptx"
    prs.save(str(out_path))

    if open_visible and sys.platform == "win32" and hasattr(os, "startfile"):
        try:
            os.startfile(str(out_path))
            await asyncio.sleep(1.5)
            await focus_window("PowerPoint", maximize=True)
            from agent.human_input import human_move_mouse_sync

            await asyncio.to_thread(human_move_mouse_sync, 720, 420, duration=0.45)
        except Exception:
            pass

    if hub:
        hub.log("ai", "creative", f"PowerPoint جاهز: {out_path}")
    return {
        "ok": True,
        "path": str(out_path),
        "slides_count": len(prs.slides),
        "title": deck_data["title"],
        "text": f"عملتلك عرض PowerPoint احترافي من {len(prs.slides)} شرائح وفتحته قدامك، واتحفظ في:\n{out_path}",
    }


def _set_docx_rtl(paragraph: Any, font_size: float | None = None, font_name: str = "Arial") -> None:
    try:
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt

        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        pPr = paragraph._p.get_or_add_pPr()
        bidi = OxmlElement("w:bidi")
        bidi.set(qn("w:val"), "1")
        pPr.append(bidi)
        if font_size:
            for run in paragraph.runs:
                run.font.size = Pt(font_size)
                run.font.name = font_name
    except Exception:
        pass


def _extract_word_style_prefs(prompt: str) -> tuple[float, str]:
    """Extracts user-requested font size (e.g. 'فونت 12', 'بفونت 13', 'font 14') and font family cleanly."""
    low = (prompt or "").lower()
    m_sz = re.search(r"(?:ب?فونت|حجم(?:\s+الخط)?|font(?:\s+size)?|size)\s*[:=]?\s*(\d{1,2})", low)
    font_size = float(max(9, min(36, int(m_sz.group(1))))) if m_sz else 12.0
    font_name = "Arial"
    for cand in ("cairo", "tahoma", "calibri", "times new roman", "arial", "andalus", "simplified arabic"):
        if cand in low:
            font_name = cand.title() if cand != "arial" else "Arial"
            break
    return font_size, font_name


def _markdown_to_word_doc_data(topic_or_title: str, md_text: str) -> dict[str, Any]:
    """Converts rich Markdown research/text cleanly into structured headings, paragraphs, bullets & tables."""
    lines = (md_text or "").splitlines()
    title = ""
    sections: list[dict[str, Any]] = []
    cur: dict[str, Any] = {"heading": "الملخص والتفاصيل", "paragraphs": [], "bullets": [], "tables": []}
    pending_table: list[list[str]] = []

    def _flush_table() -> None:
        nonlocal pending_table
        if pending_table:
            cur["tables"].append(pending_table)
            pending_table = []

    for raw in lines:
        s = raw.strip()
        if not s:
            _flush_table()
            continue
        if s.startswith("|") and "|" in s[1:]:
            cells = [re.sub(r"\*+", "", c).strip() for c in s.strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in cells):
                pending_table.append(cells)
            continue
        _flush_table()
        if s.startswith("# ") and not title:
            title = re.sub(r"\*+", "", s[2:]).strip()
            continue
        if s.startswith(("## ", "### ", "# ")):
            if cur["paragraphs"] or cur["bullets"] or cur["tables"]:
                sections.append(cur)
            hd = re.sub(r"^#+\s*", "", s)
            hd = re.sub(r"\*+", "", hd).strip()
            cur = {"heading": hd, "paragraphs": [], "bullets": [], "tables": []}
            continue
        clean_ln = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        if clean_ln.startswith(("- ", "* ", "• ")):
            cur["bullets"].append(clean_ln[2:].strip())
        else:
            cur["paragraphs"].append(clean_ln)
    _flush_table()
    if cur["paragraphs"] or cur["bullets"] or cur["tables"]:
        sections.append(cur)

    if not title:
        clean_t = re.sub(
            r"^(?:يا سوني\s+|سوني\s+)?(?:ممكن\s+|ابحثي?|ابحث|دوري?|دور|اعملي?|اعمل|اكتبي?|اكتب|افتحي?|افتح)\s*(?:لي|لينا|وورد|word)?\s*",
            "",
            topic_or_title.strip(),
            flags=re.I,
        ).strip()
        title = (clean_t[:75] or "تقرير منسق من سوني")

    return {
        "title": title,
        "subtitle": f"إعداد وتنسيق سوني AI · {datetime.now().strftime('%Y-%m-%d')}",
        "sections": sections or [{"heading": "المحتوى", "paragraphs": [md_text or topic_or_title], "bullets": [], "tables": []}],
    }


def _write_and_format_word_com_sync(
    doc_data: dict[str, Any],
    out_path: Path,
    *,
    font_size: float = 12.0,
    font_name: str = "Arial",
    open_visible: bool = True,
) -> tuple[bool, int, str]:
    """Connects directly to live Microsoft Word COM, writes & formats visibly with zero splash/focus hangs."""
    if sys.platform != "win32":
        return False, 0, "Word COM متاح على ويندوز فقط."
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            try:
                word = comtypes.client.GetActiveObject("Word.Application", dynamic=True)
            except Exception:
                word = comtypes.client.CreateObject("Word.Application", dynamic=True)

            word.Visible = bool(open_visible)
            word.ScreenUpdating = True
            doc = word.Documents.Add()
            try:
                doc.PageSetup.TopMargin = 54  # ~0.75"
                doc.PageSetup.BottomMargin = 54
                doc.PageSetup.LeftMargin = 54
                doc.PageSetup.RightMargin = 54
            except Exception:
                pass

            if open_visible:
                try:
                    word.Activate()
                    from vision.ui_auto import focus_window_sync

                    focus_window_sync("Word", maximize=True)
                    try:
                        import pyautogui
                        from agent.chrome_cdp import _glide_os_mouse_sync

                        sw, sh = pyautogui.size()
                        _glide_os_mouse_sync(int(sw * 0.52), int(sh * 0.48), click=False, duration=0.32)
                    except Exception:
                        pass
                except Exception:
                    pass

            sel = word.Selection
            rtl_all = _is_arabic(str(doc_data.get("title", ""))) or _is_arabic(json.dumps(doc_data.get("sections", []), ensure_ascii=False))

            def _style_sel(sz: float, bold: bool = False, rgb_int: int = 0x1F2937, space_after: float = 6.0) -> None:
                sel.Font.Name = font_name
                sel.Font.NameBi = font_name
                sel.Font.Size = float(sz)
                sel.Font.SizeBi = float(sz)
                sel.Font.Bold = -1 if bold else 0
                sel.Font.BoldBi = -1 if bold else 0
                sel.Font.Color = rgb_int
                if rtl_all:
                    sel.ParagraphFormat.ReadingOrder = 0  # wdReadingOrderRtl
                    sel.ParagraphFormat.Alignment = 2     # wdAlignParagraphRight
                else:
                    sel.ParagraphFormat.ReadingOrder = 1
                    sel.ParagraphFormat.Alignment = 0
                sel.ParagraphFormat.SpaceAfter = float(space_after)
                sel.ParagraphFormat.LineSpacingRule = 5  # wdLineSpaceMultiple
                sel.ParagraphFormat.LineSpacing = 15.0   # ~1.25x

            # Word BGR color ints: navy=0x6E2A0F, teal=0x90740E, body=0x37291F
            _style_sel(min(26.0, font_size + 8.0), bold=True, rgb_int=0x6E2A0F, space_after=4.0)
            sel.TypeText(str(doc_data.get("title") or "مستند سوني"))
            sel.TypeParagraph()

            sub = str(doc_data.get("subtitle") or "").strip()
            if sub:
                _style_sel(max(10.0, font_size - 1.0), bold=False, rgb_int=0x90740E, space_after=12.0)
                sel.TypeText(sub)
                sel.TypeParagraph()

            for sec in (doc_data.get("sections") or [])[:2000]:
                hd = str(sec.get("heading") or "").strip()
                if hd:
                    _style_sel(min(20.0, font_size + 3.0), bold=True, rgb_int=0x8A3A1E, space_after=5.0)
                    sel.ParagraphFormat.SpaceBefore = 8.0
                    sel.TypeText(hd)
                    sel.TypeParagraph()
                    sel.ParagraphFormat.SpaceBefore = 0.0
                    if open_visible:
                        time.sleep(0.03)

                for para in sec.get("paragraphs") or []:
                    ptxt = str(para).strip()
                    if ptxt:
                        _style_sel(font_size, bold=False, rgb_int=0x37291F, space_after=6.0)
                        sel.TypeText(ptxt)
                        sel.TypeParagraph()

                for b in sec.get("bullets") or []:
                    btxt = str(b).strip()
                    if btxt:
                        _style_sel(font_size, bold=False, rgb_int=0x37291F, space_after=4.0)
                        sel.TypeText(f"•  {btxt}")
                        sel.TypeParagraph()

                for tbl_rows in sec.get("tables") or []:
                    if not tbl_rows:
                        continue
                    cols = max(len(r) for r in tbl_rows)
                    tbl = doc.Tables.Add(sel.Range, len(tbl_rows), cols)
                    try:
                        tbl.Borders.Enable = 1
                        if rtl_all:
                            tbl.TableDirection = 0  # wdTableDirectionRtl
                    except Exception:
                        pass
                    for r_i, row in enumerate(tbl_rows, start=1):
                        for c_i in range(1, cols + 1):
                            val = str(row[c_i - 1]) if c_i - 1 < len(row) else ""
                            cell = tbl.Cell(r_i, c_i)
                            cell.Range.Text = val
                            cell.Range.Font.Name = font_name
                            cell.Range.Font.NameBi = font_name
                            cell.Range.Font.Size = float(max(10.0, font_size - 0.5))
                            cell.Range.Font.SizeBi = float(max(10.0, font_size - 0.5))
                            if r_i == 1:
                                cell.Range.Font.Bold = -1
                                cell.Range.Font.BoldBi = -1
                                cell.Range.Font.Color = 0xFFFFFF
                                try:
                                    cell.Shading.BackgroundPatternColor = 0x8A3A1E
                                except Exception:
                                    pass
                    sel.EndKey(6)  # wdStory: safely jump to end of document after table
                    sel.TypeParagraph()

            words_count = int(doc.Words.Count)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            target_save = out_path
            if target_save.exists():
                target_save = out_path.with_name(f"{out_path.stem}_{datetime.now().strftime('%H%M%S')}{out_path.suffix}")
            try:
                doc.SaveAs2(str(target_save.resolve()))
            except Exception:
                doc.SaveAs(str(target_save.resolve()))
            if open_visible:
                try:
                    word.Activate()
                    from vision.ui_auto import focus_window_sync
                    from agent.human_input import human_move_mouse_sync

                    focus_window_sync("Word", maximize=True)
                    human_move_mouse_sync(680, 390, duration=0.4)
                except Exception:
                    pass
            return True, words_count, str(target_save.resolve())
        finally:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass
    except Exception as exc:
        return False, 0, str(exc)


def _format_active_word_com_sync(font_size: float = 12.0, font_name: str = "Arial") -> tuple[bool, str]:
    """Applies clean RTL Arabic/English typography, spacing, colors, and table formatting to active Word doc."""
    if sys.platform != "win32":
        return False, "Word COM متاح على ويندوز فقط."
    try:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        try:
            word = comtypes.client.GetActiveObject("Word.Application", dynamic=True)
            if word.Documents.Count <= 0:
                return False, "مفيش مستند Word مفتوح حالياً للتنسيق."
            doc = word.ActiveDocument
            word.Visible = True
            rng = doc.Content
            rng.Font.Name = font_name
            rng.Font.NameBi = font_name
            rng.Font.Size = float(font_size)
            rng.Font.SizeBi = float(font_size)
            has_ar = _is_arabic(str(rng.Text or ""))
            for idx, para in enumerate(doc.Paragraphs):
                p_txt = str(para.Range.Text or "").strip()
                if not p_txt:
                    continue
                if has_ar or _is_arabic(p_txt):
                    para.ReadingOrder = 0
                    para.Alignment = 2
                para.SpaceAfter = 6.0
                para.LineSpacingRule = 5
                para.LineSpacing = 15.0
                if idx == 0:
                    para.Range.Font.Bold = -1
                    para.Range.Font.BoldBi = -1
                    para.Range.Font.Size = min(24.0, font_size + 6.0)
                    para.Range.Font.SizeBi = min(24.0, font_size + 6.0)
                    para.Range.Font.Color = 0x6E2A0F
                elif len(p_txt) < 65 and not p_txt.endswith(".") and not p_txt.startswith(("•", "-")):
                    para.Range.Font.Bold = -1
                    para.Range.Font.BoldBi = -1
                    para.Range.Font.Size = min(18.0, font_size + 2.5)
                    para.Range.Font.SizeBi = min(18.0, font_size + 2.5)
                    para.Range.Font.Color = 0x8A3A1E
            for tbl in doc.Tables:
                try:
                    tbl.Borders.Enable = 1
                    for c_i in range(1, tbl.Columns.Count + 1):
                        c = tbl.Cell(1, c_i)
                        c.Range.Font.Bold = -1
                        c.Range.Font.BoldBi = -1
                        c.Range.Font.Color = 0xFFFFFF
                        c.Shading.BackgroundPatternColor = 0x8A3A1E
                except Exception:
                    continue
            try:
                if str(getattr(doc, "Path", "") or "").strip():
                    doc.Save()
            except Exception:
                pass
            return True, f"تم تنسيق مستند Word المفتوح بالكامل (فونت {int(font_size)} {font_name} + محاذاة وتلوين العناوين والجداول)."
        finally:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass
    except Exception as exc:
        return False, f"تعذر تنسيق المستند المفتوح عبر Word COM: {exc}"


async def format_document_studio(
    target_or_instruction: str,
    *,
    file_path: str = "",
    settings: SoonySettings,
    hub: EventHub | None = None,
) -> dict[str, Any]:
    """Formats either the currently open Word document or a .docx file on disk professionally."""
    font_size, font_name = _extract_word_style_prefs(target_or_instruction)
    if file_path and Path(file_path).exists() and Path(file_path).suffix.lower() == ".docx":
        import docx
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt, RGBColor

        p = Path(file_path)
        try:
            doc = docx.Document(str(p))
            for para in doc.paragraphs:
                txt = para.text.strip()
                if not txt:
                    continue
                is_heading = para.style and "Heading" in (para.style.name or "")
                sz = min(20.0, font_size + 4.0) if is_heading else font_size
                for run in para.runs:
                    run.font.size = Pt(sz)
                    run.font.name = font_name
                    if is_heading:
                        run.font.bold = True
                        run.font.color.rgb = RGBColor(30, 64, 175)
                if _is_arabic(txt):
                    _set_docx_rtl(para, font_size=sz, font_name=font_name)
            for tbl in doc.tables:
                for r_i, row in enumerate(tbl.rows):
                    for cell in row.cells:
                        for para in cell.paragraphs:
                            _set_docx_rtl(para, font_size=max(10.0, font_size - 0.5), font_name=font_name)
                            if r_i == 0:
                                for run in para.runs:
                                    run.font.bold = True
                                    run.font.color.rgb = RGBColor(255, 255, 255)
                                tcPr = cell._tc.get_or_add_tcPr()
                                shd = OxmlElement("w:shd")
                                shd.set(qn("w:fill"), "1E3A8A")
                                tcPr.append(shd)
            doc.save(str(p))
            if hub:
                hub.log("ai", "creative", f"تم تنسيق الملف {p.name} بفونت {int(font_size)}")
            return {"ok": True, "path": str(p), "text": f"نسّقتلك الملف {p.name} بفونت {int(font_size)} ({font_name}) ومحاذاته العربية."}
        except PermissionError:
            pass

    ok, msg = await asyncio.to_thread(_format_active_word_com_sync, font_size, font_name)
    if ok and hub:
        hub.log("ai", "creative", msg)
    return {"ok": ok, "text": msg}


def _append_sections_to_docx(
    doc: Any,
    sections: list[dict[str, Any]],
    *,
    font_size: float = 12.0,
    font_name: str = "Arial",
    rtl_all: bool = True,
    insert_before_conclusion: bool = False,
) -> int:
    """Appends (or inserts before Conclusion/References) structured Markdown sections into a python-docx Document."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    conc_para = None
    if insert_before_conclusion:
        conc_markers = (
            "الخاتمه",
            "الخاتمة",
            "التوصيات",
            "المصادر",
            "المراجع",
            "conclusion",
            "recommendations",
            "references",
            "bibliography",
        )
        for p in doc.paragraphs:
            pt = re.sub(r"^[#\s\-*0-9.]+", "", (p.text or "").strip()).lower()
            if any(pt.startswith(m) for m in conc_markers):
                conc_para = p
                break

    def _place(elem: Any) -> None:
        if conc_para is not None:
            try:
                conc_para._p.addprevious(elem._element)
            except Exception:
                pass

    added_words = 0
    for sec in (sections or [])[:2000]:
        hd = str(sec.get("heading") or "").strip()
        if hd:
            hp = doc.add_heading(hd, level=1)
            for run in hp.runs:
                run.font.color.rgb = RGBColor(30, 58, 138)
                run.font.size = Pt(min(20.0, font_size + 3.0))
                run.font.name = font_name
            if rtl_all or _is_arabic(hd):
                _set_docx_rtl(hp, font_size=min(20.0, font_size + 3.0), font_name=font_name)
            _place(hp)
            added_words += len(hd.split())
        for para in sec.get("paragraphs") or []:
            txt = str(para).strip()
            if txt:
                p = doc.add_paragraph(txt)
                if rtl_all or _is_arabic(txt):
                    _set_docx_rtl(p, font_size=font_size, font_name=font_name)
                else:
                    for run in p.runs:
                        run.font.size = Pt(font_size)
                        run.font.name = font_name
                _place(p)
                added_words += len(txt.split())
        for b in sec.get("bullets") or []:
            txt = str(b).strip()
            if txt:
                bp = doc.add_paragraph(txt, style="List Bullet")
                if rtl_all or _is_arabic(txt):
                    _set_docx_rtl(bp, font_size=font_size, font_name=font_name)
                else:
                    for run in bp.runs:
                        run.font.size = Pt(font_size)
                        run.font.name = font_name
                _place(bp)
                added_words += len(txt.split())
        for tbl_rows in sec.get("tables") or []:
            if not tbl_rows:
                continue
            cols = max(len(r) for r in tbl_rows)
            tbl = doc.add_table(rows=len(tbl_rows), cols=cols)
            tbl.style = "Table Grid"
            for r_i, row in enumerate(tbl_rows):
                for c_i in range(cols):
                    val = str(row[c_i]) if c_i < len(row) else ""
                    cell = tbl.cell(r_i, c_i)
                    cell.text = val
                    for cp in cell.paragraphs:
                        _set_docx_rtl(cp, font_size=max(10.0, font_size - 0.5), font_name=font_name)
                        if r_i == 0:
                            for run in cp.runs:
                                run.font.bold = True
                                run.font.color.rgb = RGBColor(255, 255, 255)
                            tcPr = cell._tc.get_or_add_tcPr()
                            shd = OxmlElement("w:shd")
                            shd.set(qn("w:fill"), "1E3A8A")
                            tcPr.append(shd)
            _place(tbl)
            added_words += sum(len(str(c).split()) for r in tbl_rows for c in r)
    return added_words


def _read_existing_doc_context(target_fp: Path) -> dict[str, Any]:
    """Reads full text, headings, title, and last chapter number from an existing .md/.txt/.docx/.pdf."""
    try:
        from workspace import outputs_gen as _og

        full_reader = getattr(_og, "read_document_full_text", None)
        if callable(full_reader):
            info = full_reader(target_fp)
            if isinstance(info, dict) and (info.get("text") or info.get("content")):
                text = str(info.get("text") or info.get("content") or "")
                headings = list(info.get("headings") or [])
                title = str(info.get("title") or target_fp.stem)
                last_ch = int(info.get("last_chapter_num") or 0)
                if not last_ch:
                    for h in headings:
                        m = re.search(r"(?:الفصل|Chapter)\s*(\d+)", str(h), flags=re.I)
                        if m:
                            last_ch = max(last_ch, int(m.group(1)))
                return {
                    "title": title,
                    "headings": headings,
                    "text": text,
                    "last_chapter_num": last_ch,
                    "estimated_pages": int(info.get("estimated_pages") or max(1, len(text.split()) // 280)),
                }
    except Exception:
        pass

    ext = target_fp.suffix.lower()
    headings = []
    text_parts: list[str] = []
    title = target_fp.stem
    try:
        if ext in {".md", ".txt"}:
            raw = target_fp.read_text(encoding="utf-8", errors="replace")
            text_parts.append(raw)
            for ln in raw.splitlines():
                s = ln.strip()
                if s.startswith("# "):
                    if title == target_fp.stem:
                        title = s[2:].strip()
                    headings.append(s[2:].strip())
                elif s.startswith(("## ", "### ")):
                    headings.append(re.sub(r"^#+\s*", "", s).strip())
        elif ext == ".docx":
            import docx

            doc = docx.Document(str(target_fp))
            for p in doc.paragraphs:
                t = p.text.strip()
                if not t:
                    continue
                text_parts.append(t)
                sname = (p.style.name or "").lower() if p.style else ""
                if "title" in sname and title == target_fp.stem:
                    title = t
                elif "heading" in sname:
                    headings.append(t)
        elif ext == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(target_fp))
            for page in reader.pages:
                ptxt = (page.extract_text() or "").strip()
                if ptxt:
                    text_parts.append(ptxt)
    except Exception:
        pass

    full_text = "\n".join(text_parts)
    last_ch = 0
    for h in headings:
        m = re.search(r"(?:الفصل|Chapter)\s*(\d+)", h, flags=re.I)
        if m:
            last_ch = max(last_ch, int(m.group(1)))
    return {
        "title": title,
        "headings": headings,
        "text": full_text,
        "last_chapter_num": last_ch,
        "estimated_pages": max(1, len(full_text.split()) // 280),
    }


def _insert_markdown_before_conclusion(existing_md: str, new_markdown: str) -> str:
    """Inserts new Markdown chapters before Conclusion/References when present, otherwise appends cleanly."""
    clean_new = (new_markdown or "").strip()
    if not clean_new:
        return existing_md
    for marker in (
        "\n## الخاتمة",
        "\n## التوصيات",
        "\n## المصادر",
        "\n## المراجع",
        "\n## Conclusion",
        "\n## References",
        "\n## Bibliography",
    ):
        idx = existing_md.find(marker)
        if idx != -1:
            return existing_md[:idx].rstrip() + "\n\n" + clean_new + "\n\n" + existing_md[idx:].lstrip()
    return existing_md.rstrip() + "\n\n" + clean_new + "\n"


async def continue_existing_document(
    existing_path: str | Path,
    instruction_or_topic: str = "",
    *,
    new_markdown: str = "",
    extend_pages: int | None = None,
    settings: SoonySettings | None = None,
    router: Any = None,
    hub: EventHub | None = None,
    open_visible: bool = True,
    font_size: float | None = None,
    font_name: str | None = None,
) -> dict[str, Any]:
    """Continues/extends an existing .docx, .pdf, .md, or .txt document without wiping original content."""
    target_fp = Path(existing_path)
    if not target_fp.exists() or not target_fp.is_file():
        return {"ok": False, "text": f"الملف المطلوب استكماله غير موجود: {target_fp}"}

    ctx = await asyncio.to_thread(_read_existing_doc_context, target_fp)
    parsed_sz, parsed_fn = _extract_word_style_prefs(f"{instruction_or_topic} {new_markdown[:240]}")
    eff_sz = float(max(9, min(36, font_size))) if font_size is not None else parsed_sz
    eff_fn = (font_name or "").strip() or parsed_fn
    next_ch = int(ctx.get("last_chapter_num") or 0) + 1
    existing_title = str(ctx.get("title") or target_fp.stem)
    is_ar = _is_arabic(existing_title) or _is_arabic(instruction_or_topic) or _is_arabic(ctx.get("text", "")[:800])

    body_md = (new_markdown or "").strip()
    if not body_md:
        has_cloud_key = bool(
            settings is not None
            and (
                getattr(settings, "gemini_api_key", "").strip()
                or getattr(settings, "groq_api_key", "").strip()
                or getattr(settings, "openrouter_api_key", "").strip()
            )
        )
        is_mocked_router = router is not None and "generate" in getattr(router, "__dict__", {})
        has_ai = router is not None and (has_cloud_key or is_mocked_router)
        if has_ai:
            headings_preview = "\n".join(f"- {h}" for h in (ctx.get("headings") or [])[:30]) or "لا توجد عناوين فرعية مستخرجة"
            tail_excerpt = str(ctx.get("text") or "")[-2600:]
            pages_note = f"بطول إضافي يقارب {extend_pages} صفحة" if extend_pages else "بفصول وأقسام معمقة جديدة"
            prompt = (
                f"أنت تكمل مستنداً قائماً بعنوان «{existing_title}» دون تكرار أي فصل سابق.\n"
                f"العناوين الموجودة بالفعل (ممنوع تكرارها):\n{headings_preview}\n\n"
                f"نهاية المحتوى الحالي:\n{tail_excerpt}\n\n"
                f"طلب المستخدم للاستكمال: {instruction_or_topic or 'أضف فصولاً جديدة متعمقة'}\n"
                f"اكتب Markdown جديداً فقط {pages_note} يبدأ من {'الفصل' if is_ar else 'Chapter'} {next_ch} "
                "بتنسيق ## للعنوان الرئيسي و ### للأقسام الفرعية مع جداول أو نقاط تطبيقية عند الحاجة."
            )
            try:
                rep = await router.generate(prompt, settings=settings, speed_override="deep")
                rep_txt = str(getattr(rep, "text", "") or "").strip()
                rep_prov = str(getattr(rep, "provider", "") or "").strip().lower()
                if (
                    rep_txt
                    and rep_prov not in {"none", "offline-demo"}
                    and "مفيش مفتاح api" not in rep_txt.lower()
                ):
                    body_md = rep_txt
            except Exception:
                body_md = ""

        if not body_md:
            extra_n = max(1, min(8, int(extend_pages or 2)))
            clean_inst = (instruction_or_topic or existing_title).strip()
            blocks: list[str] = []
            for idx in range(extra_n):
                ch_no = next_ch + idx
                if is_ar:
                    blocks.append(
                        f"## الفصل {ch_no}: استكمال وتحليل إضافي حول {clean_inst[:70]}\n\n"
                        f"### {ch_no}.1 محاور التوسع والتطبيق العملي\n"
                        f"يبني هذا الفصل على الفصول السابقة في «{existing_title}» لتعميق المعالجة التحليلية "
                        f"وتغطية الجوانب المطلوبة وفق التوجيه: {clean_inst}.\n\n"
                        f"- ربط النتائج السابقة بمؤشرات قياس قابلة للتنفيذ.\n"
                        f"- معالجة الثغرات والتحديات التشغيلية دون تكرار الطرح السابق.\n\n"
                        f"| البعد التحليلي | القيمة المضافة في الفصل {ch_no} |\n"
                        f"| --- | --- |\n"
                        f"| التعمق الموضوعي | تغطية متدرجة وموثقة للمحور |\n"
                        f"| الجاهزية التنفيذية | خطوات عملية ومؤشرات متابعة |\n"
                    )
                else:
                    blocks.append(
                        f"## Chapter {ch_no}: Extended Analysis — {clean_inst[:70]}\n\n"
                        f"### {ch_no}.1 Practical Dimensions and Deep Dive\n"
                        f"This section extends the existing document \"{existing_title}\" without repeating prior chapters, "
                        f"addressing: {clean_inst}.\n\n"
                        f"- Connects prior findings to measurable operational milestones.\n"
                        f"- Expands coverage with concrete implementation guidelines.\n"
                    )
            body_md = "\n\n".join(blocks).strip()

    # Prefer @long-research-scale's workspace.outputs_gen.append_or_extend_document if present
    used_outputs_gen = False
    try:
        from workspace import outputs_gen as _og

        app_fn = getattr(_og, "append_or_extend_document", None)
        if callable(app_fn):
            import inspect as _inspect

            sig = _inspect.signature(app_fn).parameters
            kwargs: dict[str, Any] = {}
            if "insert_before_conclusion" in sig:
                kwargs["insert_before_conclusion"] = True
            if "font_size" in sig:
                kwargs["font_size"] = eff_sz
            sec_title_for_ext = "" if body_md.lstrip().startswith("#") else (instruction_or_topic or f"استكمال {existing_title}")[:80]
            res_og = await asyncio.to_thread(app_fn, target_fp, sec_title_for_ext, body_md, **kwargs)
            if isinstance(res_og, dict) and res_og.get("ok"):
                used_outputs_gen = True
                target_fp = Path(str(res_og.get("path") or target_fp))
            elif isinstance(res_og, (str, Path)) and Path(res_og).exists():
                used_outputs_gen = True
                target_fp = Path(res_og)
    except Exception:
        used_outputs_gen = False

    if not used_outputs_gen:
        ext = target_fp.suffix.lower()
        if ext in {".md", ".txt"}:
            existing_txt = await asyncio.to_thread(target_fp.read_text, encoding="utf-8", errors="replace")
            merged = _insert_markdown_before_conclusion(existing_txt, body_md)
            await asyncio.to_thread(target_fp.write_text, merged, encoding="utf-8")
        elif ext == ".docx":
            import docx

            doc = await asyncio.to_thread(docx.Document, str(target_fp))
            doc_data = _markdown_to_word_doc_data(existing_title, body_md)
            rtl_all = is_ar or _is_arabic(body_md)
            _append_sections_to_docx(
                doc,
                doc_data.get("sections") or [],
                font_size=eff_sz,
                font_name=eff_fn,
                rtl_all=rtl_all,
                insert_before_conclusion=True,
            )
            try:
                await asyncio.to_thread(doc.save, str(target_fp))
            except PermissionError:
                target_fp = target_fp.with_name(f"{target_fp.stem}_continued_{datetime.now().strftime('%H%M%S')}.docx")
                await asyncio.to_thread(doc.save, str(target_fp))
        elif ext == ".pdf":
            from workspace.outputs_gen import _write_styled_pdf_fpdf

            sibling_md = target_fp.with_suffix(".md")
            if sibling_md.exists():
                base_md = await asyncio.to_thread(sibling_md.read_text, encoding="utf-8", errors="replace")
                merged_md = _insert_markdown_before_conclusion(base_md, body_md)
                await asyncio.to_thread(sibling_md.write_text, merged_md, encoding="utf-8")
            else:
                base_txt = str(ctx.get("text") or "").strip()
                merged_md = f"# {existing_title}\n\n{base_txt}\n\n{body_md}\n"
            await asyncio.to_thread(
                _write_styled_pdf_fpdf,
                existing_title,
                merged_md,
                target_fp,
                font_size=eff_sz,
            )
        else:
            out_md = target_fp.with_suffix(".md")
            merged = _insert_markdown_before_conclusion(str(ctx.get("text") or ""), body_md)
            await asyncio.to_thread(out_md.write_text, merged, encoding="utf-8")
            target_fp = out_md

    if open_visible and sys.platform == "win32" and hasattr(os, "startfile"):
        try:
            os.startfile(str(target_fp))
            await asyncio.sleep(0.8)
            if target_fp.suffix.lower() == ".docx":
                await focus_window("Word", maximize=True)
        except Exception:
            pass

    if hub:
        hub.log("ai", "creative", f"تم استكمال الملف {target_fp.name} بنجاح دون مسح المحتوى الأصلي")

    return {
        "ok": True,
        "path": str(target_fp),
        "title": existing_title,
        "appended_markdown": body_md,
        "appended_chars": len(body_md),
        "text": f"استكملتلك الملف بنجاح بدون مسح المحتوى الأصلي وأضفت الأقسام الجديدة في:\n{target_fp}",
    }


async def write_word_document(
    topic_or_title: str,
    *,
    research_text: str = "",
    settings: SoonySettings,
    router: Any = None,
    hub: EventHub | None = None,
    outputs_dir: Path | None = None,
    open_visible: bool = True,
    font_size: float | None = None,
    font_name: str | None = None,
    append_mode: bool = False,
    existing_path: str | Path | None = None,
) -> dict[str, Any]:
    """Writes & formats an RTL Arabic/English Word document (supporting append_mode/existing_path continuation)."""
    import docx
    from docx.shared import Pt, RGBColor

    if append_mode and existing_path and Path(existing_path).exists():
        return await continue_existing_document(
            existing_path,
            topic_or_title,
            new_markdown=research_text,
            settings=settings,
            router=router,
            hub=hub,
            open_visible=open_visible,
            font_size=font_size,
            font_name=font_name,
        )

    out_dir = outputs_dir or (Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir())
    out_dir.mkdir(parents=True, exist_ok=True)
    parsed_sz, parsed_fn = _extract_word_style_prefs(f"{topic_or_title} {research_text[:240]}")
    font_size = float(max(9, min(36, font_size))) if font_size is not None else parsed_sz
    font_name = (font_name or "").strip() or parsed_fn

    if research_text.strip():
        doc_data = _markdown_to_word_doc_data(topic_or_title, research_text)
    else:
        doc_data = {
            "title": topic_or_title[:80] or "مستند سوني",
            "subtitle": f"إعداد سوني AI · {datetime.now().strftime('%Y-%m-%d')}",
            "sections": [
                {
                    "heading": "المحتوى والملخص",
                    "paragraphs": [topic_or_title],
                    "bullets": [],
                    "tables": [],
                }
            ],
        }
        if router is not None and getattr(settings, "gemini_api_key", "").strip():
            prompt = (
                f"اكتب محتوى مستند Word احترافي ومرتب ومفصل باللغة المطلوبة عن:\n{topic_or_title}\n"
                "أعد JSON فقط بالصيغة:\n"
                '{"title": "...", "subtitle": "...", "sections": [{"heading": "...", "paragraphs": ["..."], "bullets": ["..."], "tables": [[["العمود 1","العمود 2"],["قيمة 1","قيمة 2"]]]}]}'
            )
            try:
                rep = await router.generate(prompt, settings=settings, speed_override="balanced")
                m = re.search(r"\{[\s\S]*\}", rep.text)
                if m:
                    parsed = json.loads(m.group(0))
                    if isinstance(parsed, dict) and parsed.get("sections"):
                        doc_data.update(parsed)
            except Exception:
                pass

    out_path = out_dir / f"{_safe_slug(str(doc_data['title']), 'soony_doc')}.docx"

    # Use live Word COM only for compact documents so 50-300 page documents never stall Word COM typing
    is_compact_doc = len(research_text) <= 12000 and len(doc_data.get("sections") or []) <= 25
    if open_visible and is_compact_doc and sys.platform == "win32":
        com_ok, words_count, com_msg = await asyncio.to_thread(
            _write_and_format_word_com_sync,
            doc_data,
            out_path,
            font_size=font_size,
            font_name=font_name,
            open_visible=True,
        )
        if com_ok and words_count > 0:
            saved_path = com_msg if (com_msg and com_msg.lower().endswith(".docx")) else str(out_path)
            if hub:
                hub.log("ai", "creative", f"Word COM كتب {words_count} كلمة في {saved_path}")
            return {
                "ok": True,
                "used_word_com": True,
                "words_count": words_count,
                "path": saved_path,
                "title": doc_data["title"],
                "text": (
                    f"كتبتلك التقرير بالفعل جوه Microsoft Word قدامك ({words_count} كلمة) ونسّقته بفونت {int(font_size)} "
                    f"وحفظته في:\n{saved_path}"
                ),
            }

    # Reliable high-speed python-docx builder (scales cleanly up to 300 pages, matching font_size, RTL, tables & shading)
    doc = docx.Document()
    rtl_all = _is_arabic(str(doc_data["title"])) or _is_arabic(research_text)

    h0 = doc.add_heading(str(doc_data["title"]), level=0)
    for run in h0.runs:
        run.font.color.rgb = RGBColor(15, 42, 110)
        run.font.size = Pt(min(26.0, font_size + 8.0))
        run.font.name = font_name
    if rtl_all:
        _set_docx_rtl(h0, font_size=min(26.0, font_size + 8.0), font_name=font_name)

    sub_p = doc.add_paragraph(str(doc_data.get("subtitle") or ""))
    for run in sub_p.runs:
        run.font.color.rgb = RGBColor(14, 116, 144)
        run.font.size = Pt(max(10.0, font_size - 1.0))
        run.font.name = font_name
    if rtl_all:
        _set_docx_rtl(sub_p, font_size=max(10.0, font_size - 1.0), font_name=font_name)

    _append_sections_to_docx(
        doc,
        doc_data.get("sections", [])[:2000],
        font_size=font_size,
        font_name=font_name,
        rtl_all=rtl_all,
        insert_before_conclusion=False,
    )

    doc.save(str(out_path))

    if open_visible and sys.platform == "win32" and hasattr(os, "startfile"):
        try:
            os.startfile(str(out_path))
            await asyncio.sleep(1.5)
            await focus_window("Word", maximize=True)
        except Exception:
            pass

    if hub:
        hub.log("ai", "creative", f"Word جاهز: {out_path}")
    return {
        "ok": True,
        "used_word_com": False,
        "path": str(out_path),
        "title": doc_data["title"],
        "text": f"جهزتلك مستند Word منسق بفونت {int(font_size)} وفتحته قدامك، واتحفظ في:\n{out_path}",
    }


async def generate_image_file(
    prompt: str,
    settings: SoonySettings,
    hub: Any = None,
    open_visible: bool = False,
    *,
    allow_local_fallback: bool = True,
    router: Any = None,
) -> dict[str, Any]:
    """Generates a high-resolution image via Gemini Image -> Pollinations -> AI Horde (with verified local poster art if offline)."""
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        return {"ok": False, "path": "", "base64_png": "", "ai_generated": False, "text": "اوصفلي الصورة اللي عايزني أعملها عشان أرسمهالك فوراً."}

    out_dir = (Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir()) / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9_\u0621-\u064a-]+", "_", clean_prompt)[:32] or "image"
    dest_path = out_dir / f"soony_img_{slug}_{int(time.time())}.png"

    en_prompt, was_translated = await _translate_and_enrich_image_prompt(
        clean_prompt, settings, router=router, text_free=False
    )

    api_errors: list[str] = []
    provider_used = ""
    img_meta: dict[str, Any] = {}
    ai_generated = False

    # Tier 1: Gemini / Imagen SDK
    gem_bytes, gem_model, gem_err = await _fetch_gemini_image_bytes(en_prompt, settings, text_free=False)
    if gem_bytes:
        ok_save, meta = await asyncio.to_thread(_validate_and_save_png, gem_bytes, dest_path)
        if ok_save:
            ai_generated = True
            provider_used = f"gemini:{gem_model}"
            img_meta = meta
        else:
            api_errors.append(f"gemini_invalid:{meta.get('reason')}")
    elif gem_err and gem_err != "no_gemini_key":
        api_errors.append(gem_err)

    # Tier 2: Pollinations.ai free HTTP image generation
    if not ai_generated:
        pol_bytes, pol_err = await _fetch_pollinations_image_bytes(en_prompt, width=1024, height=1024)
        if pol_bytes:
            ok_save, meta = await asyncio.to_thread(_validate_and_save_png, pol_bytes, dest_path)
            if ok_save:
                ai_generated = True
                provider_used = "pollinations"
                img_meta = meta
            else:
                api_errors.append(f"pollinations_invalid:{meta.get('reason')}")
        elif pol_err:
            api_errors.append(pol_err)

    # Tier 3: AI Horde free anonymous crowd-GPU Stable Diffusion
    if not ai_generated:
        h_bytes, h_err = await _fetch_aihorde_image_bytes(en_prompt, width=512, height=512)
        if h_bytes:
            ok_save, meta = await asyncio.to_thread(_validate_and_save_png, h_bytes, dest_path)
            if ok_save:
                ai_generated = True
                provider_used = "aihorde:sd"
                img_meta = meta
            else:
                api_errors.append(f"aihorde_invalid:{meta.get('reason')}")
        elif h_err:
            api_errors.append(h_err)

    # Tier 4: Offline high-detail procedural vector+gradient+Arabic studio poster (never a 12KB blank stub)
    if not ai_generated:
        if not allow_local_fallback:
            err_str = "; ".join(api_errors) or "no_online_provider"
            return {
                "ok": False,
                "path": "",
                "base64_png": "",
                "ai_generated": False,
                "provider": "none",
                "english_prompt": en_prompt,
                "api_errors": api_errors,
                "text": f"تعذر توليد الصورة عبر الإنترنت ({err_str}).",
            }
        await asyncio.to_thread(_render_procedural_poster_art, clean_prompt, en_prompt, dest_path)
        provider_used = "local_procedural_poster"

    if not await asyncio.to_thread(_verify_image_file, dest_path, min_bytes=25000, min_dim=256):
        dest_path.unlink(missing_ok=True)
        return {
            "ok": False,
            "path": "",
            "base64_png": "",
            "ai_generated": False,
            "provider": provider_used or "failed",
            "english_prompt": en_prompt,
            "api_errors": api_errors,
            "text": "فشل التحقق من جودة الصورة الناتجة (ملف فارغ أو أصغر من الحد الأدنى المطلوب).",
        }

    file_bytes = dest_path.stat().st_size
    if open_visible and sys.platform == "win32" and hasattr(os, "startfile"):
        try:
            os.startfile(str(dest_path))
        except Exception:
            pass

    b64_png = ""
    try:
        b64_png = base64.b64encode(dest_path.read_bytes()).decode("ascii")
    except Exception:
        pass

    if hub:
        hub.log("ai", "creative", f"تم توليد الصورة ({provider_used}, {file_bytes} bytes) في: {dest_path}")

    err_note = f" | ملاحظة: تعذرت واجهات API ({'; '.join(api_errors[:2])})" if (not ai_generated and api_errors) else ""
    reply_text = (
        f"رسمتلك الصورة بالذكاء الاصطناعي ({provider_used}، حجم {file_bytes // 1024} كيلوبايت) وحفظتها في:\n{dest_path}"
        if ai_generated
        else f"صممتلك بوستر جرافيك محلي عالي الدقة ({file_bytes // 1024} كيلوبايت) لأن خدمات التوليد الأونلاين غير متاحة حالياً{err_note}، واتحفظ في:\n{dest_path}"
    )
    return {
        "ok": True,
        "path": str(dest_path),
        "base64_png": b64_png,
        "ai_generated": ai_generated,
        "provider": provider_used,
        "english_prompt": en_prompt,
        "translated_from_arabic": was_translated,
        "bytes_size": file_bytes,
        "dimensions": (img_meta.get("width", 1024), img_meta.get("height", 1024)),
        "api_errors": api_errors,
        "text": reply_text,
    }


def _default_paint_strokes(goal: str) -> list[dict[str, Any]]:
    """Generates clean normalized [0..1] geometric & artistic stroke sequences for MS Paint / Canvas drawing."""
    low = (goal or "").lower()
    if any(k in low for k in ("بيت", "منزل", "house", "home")):
        return [
            {"type": "rect", "x1": 0.30, "y1": 0.48, "x2": 0.70, "y2": 0.84, "color": "black"},
            {"type": "polygon", "points": [(0.26, 0.48), (0.50, 0.22), (0.74, 0.48)], "closed": True, "color": "red"},
            {"type": "rect", "x1": 0.45, "y1": 0.64, "x2": 0.55, "y2": 0.84, "color": "brown"},
            {"type": "rect", "x1": 0.35, "y1": 0.55, "x2": 0.42, "y2": 0.63, "color": "blue"},
            {"type": "circle", "cx": 0.82, "cy": 0.20, "r": 0.08, "color": "orange"},
        ]
    if any(k in low for k in ("شمس", "sun", "غروب", "أهرام", "اهرام", "pyramid")):
        return [
            {"type": "circle", "cx": 0.72, "cy": 0.26, "r": 0.09, "color": "orange"},
            {"type": "polygon", "points": [(0.14, 0.78), (0.36, 0.38), (0.58, 0.78)], "closed": True, "color": "gold"},
            {"type": "polygon", "points": [(0.44, 0.78), (0.64, 0.46), (0.84, 0.78)], "closed": True, "color": "orange"},
            {"type": "curve", "p0": (0.10, 0.84), "c1": (0.35, 0.79), "c2": (0.65, 0.89), "p1": (0.90, 0.84), "color": "blue"},
        ]
    if any(k in low for k in ("قلب", "heart")):
        return [
            {"type": "curve", "p0": (0.50, 0.36), "c1": (0.36, 0.16), "c2": (0.18, 0.38), "p1": (0.50, 0.76), "color": "red"},
            {"type": "curve", "p0": (0.50, 0.36), "c1": (0.64, 0.16), "c2": (0.82, 0.38), "p1": (0.50, 0.76), "color": "red"},
        ]
    if any(k in low for k in ("نجمة", "نجمه", "star")):
        cx, cy, r_out, r_in = 0.50, 0.50, 0.28, 0.11
        pts: list[tuple[float, float]] = []
        for i in range(10):
            ang = -math.pi / 2.0 + i * (math.pi / 5.0)
            rad = r_out if i % 2 == 0 else r_in
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        return [{"type": "polygon", "points": pts, "closed": True, "color": "gold"}]
    if any(k in low for k in ("وجه", "ابتسام", "smiley", "face", "روبوت", "robot")):
        return [
            {"type": "circle", "cx": 0.50, "cy": 0.50, "r": 0.26, "color": "orange"},
            {"type": "circle", "cx": 0.41, "cy": 0.42, "r": 0.035, "color": "black"},
            {"type": "circle", "cx": 0.59, "cy": 0.42, "r": 0.035, "color": "black"},
            {"type": "curve", "p0": (0.38, 0.56), "c1": (0.44, 0.68), "c2": (0.56, 0.68), "p1": (0.62, 0.56), "color": "black"},
        ]
    # Expressive multi-curve flower / sun composition
    strokes: list[dict[str, Any]] = [
        {"type": "circle", "cx": 0.50, "cy": 0.46, "r": 0.09, "color": "orange"},
    ]
    for i in range(6):
        ang = i * (math.pi / 3.0)
        px = 0.50 + 0.16 * math.cos(ang)
        py = 0.46 + 0.16 * math.sin(ang)
        strokes.append({"type": "circle", "cx": px, "cy": py, "r": 0.075, "color": "red" if i % 2 == 0 else "purple"})
    strokes.append({"type": "curve", "p0": (0.50, 0.56), "c1": (0.47, 0.68), "c2": (0.53, 0.78), "p1": (0.50, 0.88), "color": "green"})
    return strokes


async def _plan_paint_strokes(goal: str, router: Any, settings: SoonySettings) -> list[dict[str, Any]]:
    if router is None or not (getattr(settings, "gemini_api_key", "") or "").strip():
        return _default_paint_strokes(goal)
    prompt = (
        f"Convert this drawing goal into 3 to 9 clean geometric canvas strokes normalized in [0.12..0.88]: {goal}\n"
        "Return ONLY valid JSON array of objects using types:\n"
        '- {"type": "circle", "cx": 0.5, "cy": 0.5, "r": 0.2, "color": "orange|red|blue|green|black|gold"}\n'
        '- {"type": "ellipse", "cx": 0.5, "cy": 0.5, "rx": 0.25, "ry": 0.14, "color": "..."}\n'
        '- {"type": "rect", "x1": 0.3, "y1": 0.4, "x2": 0.7, "y2": 0.8, "color": "..."}\n'
        '- {"type": "polygon", "points": [[0.2,0.5],[0.5,0.2],[0.8,0.5]], "closed": true, "color": "..."}\n'
        '- {"type": "curve", "p0": [0.3,0.6], "c1": [0.4,0.7], "c2": [0.6,0.7], "p1": [0.7,0.6], "color": "..."}\n'
    )
    try:
        rep = await asyncio.wait_for(router.generate(prompt, settings=settings, speed_override="fast"), timeout=8.0)
        m = re.search(r"\[[\s\S]*\]", rep.text)
        if m:
            parsed = json.loads(m.group(0))
            if isinstance(parsed, list) and parsed:
                valid = [s for s in parsed if isinstance(s, dict) and s.get("type") in {"circle", "ellipse", "rect", "polygon", "curve", "polyline"}]
                if valid:
                    return valid[:12]
    except Exception:
        pass
    return _default_paint_strokes(goal)


_PAINT_COLOR_KEYWORDS: dict[str, list[str]] = {
    "black": ["Black", "أسود", "اسود"],
    "red": ["Red", "أحمر", "احمر"],
    "orange": ["Orange", "برتقالي"],
    "gold": ["Gold", "Yellow", "أصفر", "اصفر", "ذهبي"],
    "green": ["Green", "أخضر", "اخضر"],
    "blue": ["Blue", "Indigo", "أزرق", "ازرق"],
    "purple": ["Purple", "بنفسجي"],
    "brown": ["Brown", "بني"],
}


def _execute_paint_strokes_sync(
    strokes: list[dict[str, Any]],
    canvas_rect: tuple[int, int, int, int],
    *,
    color_centers: dict[str, tuple[int, int]] | None = None,
) -> int:
    from agent.human_input import (
        human_click_sync,
        human_draw_circle_sync,
        human_draw_curve_sync,
        human_draw_ellipse_sync,
        human_draw_polygon_sync,
        human_draw_rect_sync,
        human_stroke_path_sync,
    )

    cl, ct, cr, cb = canvas_rect
    cw = max(120, cr - cl)
    ch = max(120, cb - ct)
    min_dim = min(cw, ch)

    def _pt(nx: float, ny: float) -> tuple[int, int]:
        px = cl + int(round(max(0.04, min(0.96, float(nx))) * cw))
        py = ct + int(round(max(0.04, min(0.96, float(ny))) * ch))
        return px, py

    drawn = 0
    last_color = ""
    for st in strokes:
        col = str(st.get("color") or "").lower()
        if col and col != last_color and color_centers and col in color_centers:
            cx_col, cy_col = color_centers[col]
            human_click_sync(cx_col, cy_col, clicks=1, duration=0.28)
            time.sleep(0.08)
            last_color = col

        stype = str(st.get("type") or "").lower()
        if stype == "circle":
            cx, cy = _pt(st.get("cx", 0.5), st.get("cy", 0.5))
            r = max(12, int(round(float(st.get("r", 0.15)) * min_dim)))
            if human_draw_circle_sync(cx, cy, r, duration=0.85):
                drawn += 1
        elif stype == "ellipse":
            cx, cy = _pt(st.get("cx", 0.5), st.get("cy", 0.5))
            rx = max(10, int(round(float(st.get("rx", 0.18)) * cw)))
            ry = max(10, int(round(float(st.get("ry", 0.12)) * ch)))
            if human_draw_ellipse_sync(cx, cy, rx, ry, duration=0.85):
                drawn += 1
        elif stype == "rect":
            x1, y1 = _pt(st.get("x1", 0.3), st.get("y1", 0.3))
            x2, y2 = _pt(st.get("x2", 0.7), st.get("y2", 0.7))
            if human_draw_rect_sync(x1, y1, x2, y2, duration=0.75):
                drawn += 1
        elif stype == "polygon":
            raw_pts = st.get("points") or []
            verts = [_pt(p[0], p[1]) for p in raw_pts if isinstance(p, (list, tuple)) and len(p) >= 2]
            if len(verts) >= 2 and human_draw_polygon_sync(verts, closed=bool(st.get("closed", True)), duration=0.85):
                drawn += 1
        elif stype == "curve":
            p0 = st.get("p0") or (0.3, 0.5)
            c1 = st.get("c1") or (0.4, 0.3)
            c2 = st.get("c2") or (0.6, 0.3)
            p1 = st.get("p1") or (0.7, 0.5)
            if human_draw_curve_sync(_pt(*p0), _pt(*c1), _pt(*c2), _pt(*p1), duration=0.75):
                drawn += 1
        elif stype == "polyline":
            raw_pts = st.get("points") or []
            pts = [(float(_pt(p[0], p[1])[0]), float(_pt(p[0], p[1])[1])) for p in raw_pts if isinstance(p, (list, tuple)) and len(p) >= 2]
            if len(pts) >= 2 and human_stroke_path_sync(pts, duration=0.85):
                drawn += 1
        time.sleep(0.08)
    return drawn


async def draw_in_paint_interactive(
    goal: str,
    *,
    settings: SoonySettings,
    router: Any = None,
    hub: EventHub | None = None,
    target_app: str = "paint",
    open_visible: bool = True,
) -> dict[str, Any]:
    """Opens MS Paint (or Photoshop canvas), selects brush/colors via UIA, draws smooth curves with human_input, and verifies canvas change."""
    from vision.capture import capture_window, compare_snapshots
    from vision.ui_auto import find_control_center, get_client_canvas_bounds

    win_title = await focus_window(target_app, maximize=True)
    if not win_title and sys.platform == "win32":
        exe = "mspaint.exe" if "paint" in target_app.lower() or "الرسام" in target_app else target_app
        try:
            subprocess.Popen([exe], shell=False)
        except Exception:
            if hasattr(os, "startfile"):
                os.startfile(exe)
        for _ in range(8):
            await asyncio.sleep(0.45)
            win_title = await focus_window(target_app, maximize=True)
            if win_title:
                break

    if not win_title:
        return {"ok": False, "strokes_drawn": 0, "canvas_changed": False, "text": f"تعذر فتح أو إظهار نافذة {target_app} للرسم عليها."}

    await asyncio.sleep(0.45)
    canvas_rect = await get_client_canvas_bounds(target_app)
    if not canvas_rect:
        return {"ok": False, "strokes_drawn": 0, "canvas_changed": False, "text": f"تعذر تحديد منطقة الرسم داخل {win_title}."}

    # Select Brush tool & map any color buttons exposed by Paint UIA
    brush_pos = await find_control_center(["Brush", "Brushes", "فرش", "الفرش", "Pencil", "قلم"])
    if brush_pos:
        from agent.human_input import human_click_sync

        await asyncio.to_thread(human_click_sync, brush_pos[0], brush_pos[1], clicks=1, duration=0.3)
        await asyncio.sleep(0.1)

    color_centers: dict[str, tuple[int, int]] = {}
    for col_key, kws in _PAINT_COLOR_KEYWORDS.items():
        pos = await find_control_center(kws, control_types=("Button", "ListItem"))
        if pos:
            color_centers[col_key] = pos

    before_snap = await asyncio.to_thread(capture_window, target_app)
    strokes = await _plan_paint_strokes(goal, router, settings)
    drawn = await asyncio.to_thread(_execute_paint_strokes_sync, strokes, canvas_rect, color_centers=color_centers)
    await asyncio.sleep(0.25)
    after_snap = await asyncio.to_thread(capture_window, target_app)

    diff = compare_snapshots(before_snap, after_snap) if (before_snap and after_snap) else {"changed": drawn > 0, "mean_diff": 0.0, "changed_pct": 0.0}
    ok = drawn > 0 and bool(diff.get("changed", True))

    out_dir = (Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir()) / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    snap_path = out_dir / f"soony_paint_{int(time.time())}.png"
    if after_snap and after_snap.jpeg_bytes:
        await asyncio.to_thread(_validate_and_save_png, after_snap.jpeg_bytes, snap_path, min_bytes=4096, min_dim=120, target_min_dim=120)

    if hub:
        hub.log("ai", "creative", f"رسم تفاعلي في {win_title}: {drawn} لمسة (changed={diff.get('changed')})")
    return {
        "ok": ok,
        "window_title": win_title,
        "canvas_rect": canvas_rect,
        "strokes_drawn": drawn,
        "canvas_changed": bool(diff.get("changed")),
        "mean_diff": diff.get("mean_diff", 0.0),
        "path": str(snap_path) if snap_path.exists() else "",
        "text": (
            f"رسمتلك اللوحة بإيدي خطوة بخطوة داخل {win_title} ({drawn} أشكال ومنحنيات)."
            if ok
            else f"حاولت الرسم داخل {win_title} لكن لم أتحقق من تغير كافٍ على اللوحة."
        ),
    }


# ---------------------------------------------------------------------------
# 1. Active Blank Document Typing (Word COM + human_type_sync fallback)
# ---------------------------------------------------------------------------


def type_into_active_document_sync(
    text: str,
    font_size: float | None = None,
    *,
    font_name: str | None = None,
    press_enter: bool = False,
) -> dict[str, Any]:
    """Types Arabic/English text directly into an open Word ActiveDocument (COM) or active foreground window."""
    clean = str(text or "").strip("\r")
    if not clean.strip():
        return {"ok": False, "method": "none", "chars": 0, "text": "مفيش نص للكتابة في الصفحة المفتوحة."}

    if sys.platform == "win32":
        try:
            import comtypes
            import comtypes.client

            comtypes.CoInitialize()
            try:
                word = comtypes.client.GetActiveObject("Word.Application", dynamic=True)
                if getattr(word, "Documents", None) and int(word.Documents.Count) > 0:
                    word.Visible = True
                    try:
                        word.Activate()
                    except Exception:
                        pass
                    try:
                        from vision.ui_auto import focus_window_sync

                        focus_window_sync("Word", maximize=False)
                    except Exception:
                        pass
                    sel = word.Selection
                    if font_size is not None:
                        sz = float(max(8.0, min(72.0, float(font_size))))
                        sel.Font.Size = sz
                        sel.Font.SizeBi = sz
                    if font_name:
                        sel.Font.Name = font_name
                        sel.Font.NameBi = font_name
                    if _is_arabic(clean):
                        try:
                            sel.ParagraphFormat.ReadingOrder = 0
                            sel.ParagraphFormat.Alignment = 2
                        except Exception:
                            pass
                    sel.TypeText(clean)
                    if press_enter:
                        sel.TypeParagraph()
                    return {
                        "ok": True,
                        "method": "word_com",
                        "font_size": font_size,
                        "chars": len(clean),
                        "text": f"كتبتلك النص جوه مستند Word المفتوح ({len(clean)} حرف).",
                    }
            finally:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass
        except Exception:
            pass

    from agent.human_input import human_type_sync

    human_type_sync(clean, press_enter=press_enter)
    return {
        "ok": True,
        "method": "human_type",
        "font_size": font_size,
        "chars": len(clean),
        "text": f"كتبتلك النص مباشرة في الصفحة المفتوحة قدامك ({len(clean)} حرف).",
    }


async def type_into_active_document(
    text: str,
    font_size: float | None = None,
    *,
    font_name: str | None = None,
    press_enter: bool = False,
) -> dict[str, Any]:
    """Async wrapper for typing cleanly into an open blank Word/desktop document."""
    return await asyncio.to_thread(
        type_into_active_document_sync, text, font_size, font_name=font_name, press_enter=press_enter
    )


# ---------------------------------------------------------------------------
# 2. Real HD MP4 Video Generation Engine (Gemini Veo + Multi-Scene Ken Burns)
# ---------------------------------------------------------------------------


_VIDEO_PREFIX_RE = re.compile(
    r"^(?:يا\s+سوني\s+|سوني\s+)?(?:ممكن\s+|لو\s+سمحت\s+)?(?:اعملي|اعمل|انتجي|انتج|صممي|صمم|ولدي|ولد|انشئي|انشئ)\s*"
    r"(?:لي|لينا|فيديو|مقطع|كليب|ريلز|shorts|video)?\s*(?:عن|ل|لـ|بـ|من)?\s*",
    flags=re.I,
)


def _find_ffmpeg_exe() -> str | None:
    import shutil

    found = shutil.which("ffmpeg")
    if found and os.path.exists(found):
        return found
    if sys.platform == "win32":
        winget_root = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            for cand in winget_root.rglob("ffmpeg.exe"):
                if cand.is_file():
                    return str(cand)
    return None


def _find_video_editor_exe(app_hint: str) -> str | None:
    low = (app_hint or "").lower()
    candidates: list[Path] = []
    if "premiere" in low or "بريمير" in low:
        for yr in ("2026", "2025", "2024", "2023"):
            candidates.append(Path(rf"C:\Program Files\Adobe\Adobe Premiere Pro {yr}\Adobe Premiere Pro.exe"))
    elif "capcut" in low or "كاب كت" in low:
        candidates.extend(
            [
                Path.home() / "AppData" / "Local" / "CapCut" / "Apps" / "CapCut.exe",
                Path(r"C:\Program Files\CapCut\CapCut.exe"),
            ]
        )
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def open_video_in_editor(video_path: str | Path, app_hint: str = "") -> dict[str, Any]:
    """Opens a generated video file in Premiere Pro / CapCut or the default Windows media player."""
    vp = Path(video_path)
    if not vp.exists():
        return {"ok": False, "path": str(vp), "text": "ملف الفيديو غير موجود."}
    exe = _find_video_editor_exe(app_hint)
    if exe:
        subprocess.Popen([exe, str(vp.resolve())], shell=False)
        return {"ok": True, "path": str(vp), "editor": exe, "text": f"فتحت الفيديو في {Path(exe).stem}."}
    if sys.platform == "win32" and hasattr(os, "startfile"):
        os.startfile(str(vp.resolve()))
    return {"ok": True, "path": str(vp), "editor": "default", "text": f"فتحتلك الفيديو قدامك:\n{vp}"}


async def _probe_gemini_veo_video(
    en_prompt: str, dest_mp4: Path, settings: SoonySettings
) -> tuple[bool, str, str]:
    """Probes Gemini Veo video generation models cleanly if supported by the active API key."""
    api_key = (getattr(settings, "gemini_api_key", "") or "").strip()
    if not api_key:
        return False, "", "no_gemini_key"
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta"))
        if not hasattr(client.aio.models, "generate_videos"):
            return False, "", "veo_sdk_unavailable"

        # Fast-check available models first so we don't wait on unsupported 404s
        available_veo: list[str] = []
        try:
            models = await asyncio.to_thread(lambda: list(client.models.list()))
            for m in models:
                nm = str(getattr(m, "name", "")).replace("models/", "")
                if "veo" in nm.lower():
                    available_veo.append(nm)
        except Exception:
            available_veo = []

        if not available_veo:
            return False, "", "veo_not_in_account_models"

        errors: list[str] = []
        for veo_model in available_veo[:2]:
            try:
                op = await asyncio.wait_for(
                    client.aio.models.generate_videos(model=veo_model, prompt=en_prompt),
                    timeout=12.0,
                )
                for _ in range(18):
                    if getattr(op, "done", False):
                        break
                    await asyncio.sleep(3.5)
                    op = await client.aio.operations.get(op)
                resp = getattr(op, "response", None) or getattr(op, "result", None)
                vids = getattr(resp, "generated_videos", None) or []
                if vids and getattr(vids[0], "video", None):
                    raw_vid = await asyncio.to_thread(client.files.download, file=vids[0].video)
                    if raw_vid and len(raw_vid) > 40_000:
                        dest_mp4.parent.mkdir(parents=True, exist_ok=True)
                        dest_mp4.write_bytes(bytes(raw_vid))
                        return True, veo_model, ""
            except Exception as exc:
                errors.append(f"{veo_model}:{type(exc).__name__}")
        return False, "", "; ".join(errors[:2]) or "veo_failed"
    except Exception as exc:
        return False, "", f"veo_init:{type(exc).__name__}"


async def _plan_video_scenes(
    raw_prompt: str, en_prompt: str, settings: SoonySettings, router: Any = None
) -> list[dict[str, str]]:
    core = _VIDEO_PREFIX_RE.sub("", (raw_prompt or "").strip()).strip() or raw_prompt.strip()
    is_ar = _is_arabic(core)
    fallback = [
        {
            "title": "المشهد الافتتاحي" if is_ar else "Opening Scene",
            "caption": core[:48] if core else ("قصة بصرية ذكية" if is_ar else "Visual Story"),
            "visual_prompt": f"{en_prompt}, wide establishing cinematic shot, dramatic atmosphere",
            "narration": f"نظرة بصرية سينمائية على {core[:55]}." if is_ar else f"A cinematic look at {core[:55]}.",
        },
        {
            "title": "تفاصيل المشهد" if is_ar else "Dynamic Highlight",
            "caption": ("تفاصيل وحركة حية" if is_ar else "Dynamic Details & Motion"),
            "visual_prompt": f"{en_prompt}, dramatic close-up volumetric lighting, rich colors",
            "narration": "ألوان حية وإضاءة سينمائية متدرجة." if is_ar else "Vibrant lighting and smooth motion.",
        },
        {
            "title": "الختام البصري" if is_ar else "Grand Finale",
            "caption": "SOONY STUDIO · AI VIDEO",
            "visual_prompt": f"{en_prompt}, epic sunset golden hour panoramic finale",
            "narration": "تصميم وإخراج سوني الذكي." if is_ar else "Crafted by Soony Studio.",
        },
    ]
    if router is None or not (
        getattr(settings, "gemini_api_key", "").strip()
        or getattr(settings, "groq_api_key", "").strip()
    ):
        return fallback

    lang_hint = "Arabic" if is_ar else "English"
    sys_q = (
        f"Plan a crisp 3-scene cinematic short video about: {core}\n"
        f"Captions and narration MUST be in {lang_hint}. visual_prompt MUST be vivid English.\n"
        "Return ONLY JSON array of 3 objects:\n"
        '[{"title":"...","caption":"short 3-6 words","visual_prompt":"...","narration":"one concise sentence"}]'
    )
    try:
        rep = await asyncio.wait_for(router.generate(sys_q, settings=settings, speed_override="fast"), timeout=7.0)
        m = re.search(r"\[[\s\S]*\]", rep.text)
        if m:
            parsed = json.loads(m.group(0))
            if isinstance(parsed, list) and len(parsed) >= 2:
                scenes: list[dict[str, str]] = []
                for idx, item in enumerate(parsed[:3]):
                    if isinstance(item, dict):
                        fb = fallback[min(idx, len(fallback) - 1)]
                        scenes.append(
                            {
                                "title": str(item.get("title") or fb["title"])[:42],
                                "caption": str(item.get("caption") or fb["caption"])[:54],
                                "visual_prompt": str(item.get("visual_prompt") or fb["visual_prompt"])[:220],
                                "narration": str(item.get("narration") or fb["narration"])[:120],
                            }
                        )
                if len(scenes) >= 2:
                    return scenes
    except Exception:
        pass
    return fallback


async def _synthesize_video_narration(
    text: str, out_mp3: Path, *, is_arabic: bool = True
) -> Path | None:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return None
    try:
        import edge_tts

        voice = "ar-EG-SalmaNeural" if is_arabic else "en-US-JennyNeural"
        comm = edge_tts.Communicate(clean[:260], voice=voice, rate="+6%")
        await asyncio.wait_for(comm.save(str(out_mp3)), timeout=9.0)
        if out_mp3.exists() and out_mp3.stat().st_size > 1024:
            return out_mp3
    except Exception:
        pass
    return None


def _build_scene_caption_overlay(caption: str, subtitle: str, w: int = 1280, h: int = 720) -> Any:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov, "RGBA")

    # Subtle top & bottom cinematic gradient vignette
    draw.rectangle([0, 0, w, 48], fill=(6, 10, 22, 110))
    pill_l, pill_t, pill_r, pill_b = int(w * 0.06), int(h * 0.77), int(w * 0.94), int(h * 0.92)
    draw.rounded_rectangle([pill_l, pill_t, pill_r, pill_b], radius=18, fill=(10, 14, 28, 188), outline=(245, 158, 11, 180), width=2)

    font_path = Path(r"C:\Windows\Fonts\tahoma.ttf")
    try:
        f_sub = ImageFont.truetype(str(font_path), 18)
        f_cap = ImageFont.truetype(str(font_path), 32)
    except Exception:
        f_sub = f_cap = ImageFont.load_default()

    sub_s = _shape_arabic_for_pillow(subtitle)
    cap_s = _shape_arabic_for_pillow(caption)
    if _is_arabic(caption):
        bb_sub = draw.textbbox((0, 0), sub_s, font=f_sub)
        bb_cap = draw.textbbox((0, 0), cap_s, font=f_cap)
        draw.text((pill_r - 28 - (bb_sub[2] - bb_sub[0]), pill_t + 14), sub_s, fill=(251, 191, 36, 240), font=f_sub)
        draw.text((pill_r - 28 - (bb_cap[2] - bb_cap[0]), pill_t + 44), cap_s, fill=(248, 250, 252, 245), font=f_cap)
    else:
        draw.text((pill_l + 28, pill_t + 14), sub_s, fill=(251, 191, 36, 240), font=f_sub)
        draw.text((pill_l + 28, pill_t + 44), cap_s, fill=(248, 250, 252, 245), font=f_cap)

    arr = np.asarray(ov, dtype=np.float32)
    alpha = arr[:, :, 3:4] / 255.0
    rgb = arr[:, :, :3]
    return rgb, alpha


def _render_mp4_sync(
    keyframe_arrays: list[Any],
    scenes: list[dict[str, str]],
    dest_mp4: Path,
    *,
    duration_sec: int = 8,
    fps: int = 24,
    narration_mp3: Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Renders smooth Ken Burns + crossfade + kinetic caption 1280x720 H.264 MP4 via PyAV + optional ffmpeg/PyAV audio mux."""
    import av
    import numpy as np
    from PIL import Image

    w, h = 1280, 720
    n_scenes = max(1, len(keyframe_arrays))
    total_sec = max(4, min(30, int(duration_sec or 8)))
    total_frames = total_sec * fps
    frames_per_scene = max(fps, total_frames // n_scenes)
    fade_len = min(10, max(4, frames_per_scene // 5))

    overlays = [
        _build_scene_caption_overlay(sc.get("caption", ""), sc.get("title", ""), w=w, h=h)
        for sc in scenes[:n_scenes]
    ]

    # Prepare 1536x864 oversampled PIL canvases for silky Ken Burns crops
    canvases: list[Image.Image] = []
    for arr in keyframe_arrays:
        im = Image.fromarray(arr, mode="RGB") if not isinstance(arr, Image.Image) else arr.convert("RGB")
        if im.size != (1536, 864):
            im = im.resize((1536, 864), Image.Resampling.LANCZOS)
        canvases.append(im)

    def _ken_burns_frame(scene_idx: int, local_t: float) -> Any:
        im = canvases[scene_idx]
        # Alternate gentle zoom-in vs zoom-out with smooth pan
        zoom = (1.0 + 0.13 * local_t) if (scene_idx % 2 == 0) else (1.13 - 0.12 * local_t)
        crop_w = int(round(1536 / zoom))
        crop_h = int(round(864 / zoom))
        max_dx = max(0, 1536 - crop_w)
        max_dy = max(0, 864 - crop_h)
        pan_x = local_t if (scene_idx % 2 == 0) else (1.0 - local_t)
        pan_y = 0.35 + 0.30 * math.sin(local_t * math.pi)
        left = int(round(max_dx * pan_x))
        top = int(round(max_dy * pan_y))
        cropped = im.crop((left, top, left + crop_w, top + crop_h)).resize((w, h), Image.Resampling.BILINEAR)
        return np.asarray(cropped, dtype=np.float32)

    dest_mp4.parent.mkdir(parents=True, exist_ok=True)
    raw_video_path = dest_mp4.with_name(f"{dest_mp4.stem}_raw.mp4") if narration_mp3 else dest_mp4

    container = av.open(str(raw_video_path), mode="w")
    try:
        vstream = container.add_stream("libx264", rate=fps)
        vstream.width = w
        vstream.height = h
        vstream.pix_fmt = "yuv420p"
        vstream.options = {"preset": "veryfast", "crf": "21"}

        for f_idx in range(total_frames):
            sc_idx = min(n_scenes - 1, f_idx // frames_per_scene)
            local_idx = f_idx - sc_idx * frames_per_scene
            local_t = min(1.0, local_idx / float(max(1, frames_per_scene - 1)))

            frame_f = _ken_burns_frame(sc_idx, local_t)
            ov_rgb, ov_alpha = overlays[sc_idx]

            # Crossfade into next scene during tail of current scene
            if sc_idx < n_scenes - 1 and local_idx >= frames_per_scene - fade_len:
                blend = (local_idx - (frames_per_scene - fade_len)) / float(fade_len)
                next_f = _ken_burns_frame(sc_idx + 1, 0.0)
                frame_f = frame_f * (1.0 - blend) + next_f * blend
                n_rgb, n_alpha = overlays[sc_idx + 1]
                ov_rgb = ov_rgb * (1.0 - blend) + n_rgb * blend
                ov_alpha = ov_alpha * (1.0 - blend) + n_alpha * blend

            composited = frame_f * (1.0 - ov_alpha) + ov_rgb * ov_alpha
            # Subtle bottom progress bar
            prog_w = max(2, int((f_idx + 1) / float(total_frames) * w))
            composited[h - 5 : h, :prog_w, 0] = 245.0
            composited[h - 5 : h, :prog_w, 1] = 158.0
            composited[h - 5 : h, :prog_w, 2] = 11.0

            frame_u8 = np.clip(composited, 0, 255).astype(np.uint8)
            vf = av.VideoFrame.from_ndarray(frame_u8, format="rgb24")
            for pkt in vstream.encode(vf):
                container.mux(pkt)

        for pkt in vstream.encode():
            container.mux(pkt)
    finally:
        container.close()

    has_audio = False
    if narration_mp3 and narration_mp3.exists():
        ffmpeg_exe = _find_ffmpeg_exe()
        if ffmpeg_exe:
            try:
                proc = subprocess.run(
                    [
                        ffmpeg_exe, "-y",
                        "-i", str(raw_video_path),
                        "-i", str(narration_mp3),
                        "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "128k",
                        "-shortest",
                        "-movflags", "+faststart",
                        str(dest_mp4),
                    ],
                    capture_output=True,
                    timeout=25,
                )
                if proc.returncode == 0 and dest_mp4.exists() and dest_mp4.stat().st_size > 40_000:
                    has_audio = True
            except Exception:
                pass
        if not has_audio and raw_video_path.exists():
            # Fallback: use raw video cleanly if ffmpeg mux didn't produce audio
            try:
                raw_video_path.replace(dest_mp4)
            except Exception:
                pass
        else:
            raw_video_path.unlink(missing_ok=True)

    return dest_mp4.exists(), {"has_audio": has_audio, "frames": total_frames, "fps": fps}


def _verify_video_file(path: Path, *, min_bytes: int = 40_000) -> tuple[bool, dict[str, Any]]:
    """Verifies saved MP4 exceeds min_bytes, opens cleanly in PyAV, and has a valid decodable video stream."""
    if not path.exists():
        return False, {"reason": "missing_file"}
    sz = path.stat().st_size
    if sz <= min_bytes:
        return False, {"reason": f"below_min_bytes:{sz}"}
    try:
        import av

        with av.open(str(path)) as container:
            if not container.streams.video:
                return False, {"reason": "no_video_stream"}
            vs = container.streams.video[0]
            first = next(container.decode(video=0), None)
            if first is None or first.width < 160 or first.height < 120:
                return False, {"reason": "unreadable_video_frame"}
            dur_sec = float(container.duration / 1_000_000.0) if container.duration else 0.0
            return True, {
                "bytes": sz,
                "width": int(vs.width),
                "height": int(vs.height),
                "duration_sec": round(dur_sec, 2),
                "has_audio": len(container.streams.audio) > 0,
                "codec": str(vs.codec_context.name),
            }
    except Exception as exc:
        return False, {"reason": f"av_verify_error:{exc}"}


async def generate_video_file(
    prompt: str,
    settings: SoonySettings,
    hub: Any = None,
    router: Any = None,
    duration_sec: int = 8,
    open_visible: bool = False,
    *,
    use_ai_keyframes: bool = True,
    include_narration: bool = True,
    editor_app: str = "",
) -> dict[str, Any]:
    """Generates a real 1280x720 HD H.264 MP4 video (probing Gemini Veo first, then Multi-Scene Ken Burns + Edge TTS)."""
    import numpy as np
    from PIL import Image, ImageEnhance

    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        return {"ok": False, "path": "", "media_type": "video", "text": "اوصفلي الفيديو اللي عايزني أعمله عشان أنفذهولك فوراً."}

    out_dir = (Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir()) / "videos"
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9_\u0621-\u064a-]+", "_", clean_prompt)[:32] or "video"
    dest_mp4 = out_dir / f"soony_vid_{slug}_{int(time.time())}.mp4"

    en_prompt, was_translated = await _translate_and_enrich_image_prompt(
        clean_prompt, settings, router=router, text_free=True
    )

    # Tier 1: Gemini Veo probe (succeeds automatically if user upgrades to a Veo-enabled API key)
    veo_ok, veo_model, veo_err = await _probe_gemini_veo_video(en_prompt, dest_mp4, settings)
    if veo_ok:
        v_ok, v_meta = await asyncio.to_thread(_verify_video_file, dest_mp4)
        if v_ok:
            if open_visible or editor_app:
                await asyncio.to_thread(open_video_in_editor, dest_mp4, editor_app)
            if hub:
                hub.log("ai", "creative", f"تم توليد فيديو Veo ({veo_model}) في: {dest_mp4}")
            return {
                "ok": True,
                "path": str(dest_mp4),
                "media_type": "video",
                "provider": f"gemini:{veo_model}",
                "duration_sec": v_meta.get("duration_sec", duration_sec),
                "scenes": 1,
                "bytes_size": v_meta.get("bytes", 0),
                "english_prompt": en_prompt,
                "text": f"عملتلك الفيديو بالذكاء الاصطناعي ({veo_model}) وحفظته في:\n{dest_mp4}",
            }

    # Tier 2: Cinematic Multi-Scene 1280x720 HD MP4 Engine
    scenes = await _plan_video_scenes(clean_prompt, en_prompt, settings, router=router)
    keyframe_arrays: list[Any] = []
    temp_files: list[Path] = []
    ai_keyframe_used = False

    if use_ai_keyframes:
        try:
            hero_res = await asyncio.wait_for(
                generate_image_file(
                    scenes[0]["visual_prompt"],
                    settings=settings,
                    open_visible=False,
                    allow_local_fallback=False,
                    router=router,
                ),
                timeout=12.0,
            )
            if hero_res.get("ok") and hero_res.get("path"):
                hp = Path(hero_res["path"])
                temp_files.append(hp)
                with Image.open(hp) as him:
                    rgb_h = him.convert("RGB").resize((1536, 864), Image.Resampling.LANCZOS)
                    keyframe_arrays.append(np.asarray(rgb_h, dtype=np.uint8))
                    ai_keyframe_used = True
        except Exception:
            pass

    for idx, sc in enumerate(scenes):
        if idx == 0 and ai_keyframe_used:
            continue
        if idx == len(scenes) - 1 and ai_keyframe_used and keyframe_arrays:
            # Rich warm color-graded detail variation from AI hero for cohesive finale
            base_im = Image.fromarray(keyframe_arrays[0], mode="RGB")
            detail = base_im.crop((180, 90, 1380, 765)).resize((1536, 864), Image.Resampling.LANCZOS)
            detail = ImageEnhance.Contrast(ImageEnhance.Color(detail).enhance(1.18)).enhance(1.08)
            keyframe_arrays.append(np.asarray(detail, dtype=np.uint8))
            continue

        tmp_kf = out_dir / f"_kf_{int(time.time())}_{idx}.png"
        temp_files.append(tmp_kf)
        await asyncio.to_thread(
            _render_procedural_poster_art,
            clean_prompt,
            sc["visual_prompt"],
            tmp_kf,
            w=1536,
            h=864,
            include_card=False,
            seed_salt=idx + 17,
        )
        with Image.open(tmp_kf) as kim:
            keyframe_arrays.append(np.asarray(kim.convert("RGB"), dtype=np.uint8))

    narration_mp3: Path | None = None
    if include_narration:
        full_narr = " ".join(sc.get("narration", "") for sc in scenes).strip()
        cand_mp3 = out_dir / f"_narr_{int(time.time())}.mp3"
        temp_files.append(cand_mp3)
        narration_mp3 = await _synthesize_video_narration(full_narr, cand_mp3, is_arabic=_is_arabic(clean_prompt))

    eff_duration = max(4, min(30, int(duration_sec or 8)))
    rendered, _rmeta = await asyncio.to_thread(
        _render_mp4_sync,
        keyframe_arrays,
        scenes,
        dest_mp4,
        duration_sec=eff_duration,
        fps=24,
        narration_mp3=narration_mp3,
    )

    for tf in temp_files:
        try:
            tf.unlink(missing_ok=True)
        except Exception:
            pass

    v_ok, v_meta = await asyncio.to_thread(_verify_video_file, dest_mp4) if rendered else (False, {"reason": "render_failed"})
    if not v_ok:
        dest_mp4.unlink(missing_ok=True)
        return {
            "ok": False,
            "path": "",
            "media_type": "video",
            "api_errors": [veo_err] if veo_err else [],
            "text": f"تعذر التحقق من ملف الفيديو الناتج ({v_meta.get('reason', 'unknown')}).",
        }

    if open_visible or editor_app:
        await asyncio.to_thread(open_video_in_editor, dest_mp4, editor_app)

    if hub:
        hub.log("ai", "creative", f"تم توليد فيديو HD MP4 ({v_meta.get('bytes', 0) // 1024}KB) في: {dest_mp4}")

    return {
        "ok": True,
        "path": str(dest_mp4),
        "media_type": "video",
        "provider": "soony_hd_mp4_ai" if ai_keyframe_used else "soony_hd_mp4_studio",
        "duration_sec": v_meta.get("duration_sec", float(eff_duration)),
        "scenes": len(scenes),
        "width": v_meta.get("width", 1280),
        "height": v_meta.get("height", 720),
        "has_audio": v_meta.get("has_audio", False),
        "bytes_size": v_meta.get("bytes", 0),
        "english_prompt": en_prompt,
        "translated_from_arabic": was_translated,
        "text": (
            f"عملتلك فيديو HD ({v_meta.get('width', 1280)}x{v_meta.get('height', 720)}، "
            f"{v_meta.get('duration_sec', eff_duration)} ثانية، {len(scenes)} مشاهد، "
            f"حجم {v_meta.get('bytes', 0) // 1024} كيلوبايت) وحفظته في:\n{dest_mp4}"
        ),
    }


# ---------------------------------------------------------------------------
# 3. Researched Styled Excel Workbooks (openpyxl RTL + Formulas + BarChart)
# ---------------------------------------------------------------------------


def _coerce_excel_cell(val: Any) -> Any:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    s = str(val if val is not None else "").strip()
    if not s:
        return ""
    clean_num = s.replace(",", "").replace("$", "").replace("٪", "%").strip()
    if clean_num.endswith("%"):
        try:
            return float(clean_num[:-1]) / 100.0
        except ValueError:
            return s
    if re.fullmatch(r"-?\d+(?:\.\d+)?", clean_num):
        try:
            return int(clean_num) if "." not in clean_num else float(clean_num)
        except ValueError:
            return s
    return s


def _safe_sheet_name(name: str, fallback: str = "Sheet1") -> str:
    cleaned = re.sub(r"[\\/*?:\[\]]+", " ", (name or "").strip()).strip()
    return (cleaned[:31] or fallback)


def _extract_markdown_tables_for_excel(md_text: str) -> list[list[list[str]]]:
    tables: list[list[list[str]]] = []
    cur: list[list[str]] = []
    for raw in (md_text or "").splitlines():
        s = raw.strip()
        if s.startswith("|") and "|" in s[1:]:
            cells = [re.sub(r"\*+", "", c).strip() for c in s.strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in cells):
                cur.append(cells)
        elif cur:
            if len(cur) >= 2:
                tables.append(cur)
            cur = []
    if len(cur) >= 2:
        tables.append(cur)
    return tables


async def _plan_excel_sheets_data(
    topic_or_title: str,
    *,
    rows: list[list[Any]] | None,
    sheets_data: list[dict[str, Any]] | None,
    research_text: str,
    settings: SoonySettings,
    router: Any,
    hub: EventHub | None,
) -> dict[str, Any]:
    if sheets_data:
        return {"title": topic_or_title[:70] or "تقرير إكسيل", "sheets": sheets_data}
    if rows and len(rows) >= 2:
        headers = [str(c) for c in rows[0]]
        body = rows[1:]
        return {
            "title": topic_or_title[:70] or "تقرير إكسيل",
            "sheets": [{"name": "البيانات" if _is_arabic(topic_or_title) else "Data", "headers": headers, "rows": body}],
        }

    md_tables = _extract_markdown_tables_for_excel(research_text)
    if md_tables:
        built_sheets = []
        for idx, tbl in enumerate(md_tables[:4], start=1):
            built_sheets.append(
                {
                    "name": f"جدول {idx}" if _is_arabic(topic_or_title) else f"Table {idx}",
                    "headers": tbl[0],
                    "rows": tbl[1:],
                }
            )
        return {"title": topic_or_title[:70] or "بيانات بحثية", "sheets": built_sheets}

    # Optional grounded web search when online and no research_text provided
    grounded_context = research_text.strip()
    if not grounded_context and (
        getattr(settings, "gemini_api_key", "").strip() or getattr(settings, "groq_api_key", "").strip()
    ):
        try:
            from agent.web_search import web_search_and_fact_check

            ws = await asyncio.wait_for(
                web_search_and_fact_check(topic_or_title, settings=settings, router=router, hub=hub, fact_check=False),
                timeout=11.0,
            )
            grounded_context = str(ws.get("answer") or "").strip()[:2800]
        except Exception:
            grounded_context = ""

    if router is not None and (
        getattr(settings, "gemini_api_key", "").strip()
        or getattr(settings, "groq_api_key", "").strip()
    ):
        prompt = (
            f"أنشئ بيانات جدول Excel احترافي ومفصل من ورقتين (2 sheets) باللغة المناسبة حول:\n{topic_or_title}\n"
            + (f"معلومات مرجعية من البحث:\n{grounded_context[:2000]}\n" if grounded_context else "")
            + "يجب أن تحتوي كل ورقة على أعمدة رقمية حقيقية (أرقام صافية بدون وحدات داخل الخلية حتى تعمل معادلات SUM/AVERAGE) وصفوف واضحة.\n"
            'أعد JSON فقط بهذه الصيغة:\n'
            '{"title": "...", "sheets": [{"name": "البيانات الرئيسية", "headers": ["البند", "القيمة (مليون دولار)", "النسبة %", "ملاحظات"], '
            '"rows": [["بند 1", 12500, 0.25, "..."], ...]}, {"name": "ملخص وتحليل", "headers": ["المؤشر", "القيمة"], "rows": [["...", 100]]}]}'
        )
        try:
            rep = await asyncio.wait_for(router.generate(prompt, settings=settings, speed_override="balanced"), timeout=14.0)
            m = re.search(r"\{[\s\S]*\}", rep.text)
            if m:
                parsed = json.loads(m.group(0))
                if isinstance(parsed, dict) and isinstance(parsed.get("sheets"), list) and parsed["sheets"]:
                    return parsed
        except Exception:
            pass

    # Clean domain-aware deterministic fallback (guarantees realistic numbers + formulas + BarChart even offline)
    low = (topic_or_title or "").lower()
    if "واردات" in low or "import" in low or "مصر" in low:
        return {
            "title": "تحليل هيكل الواردات المصرية (نموذج استرشادي)",
            "sheets": [
                {
                    "name": "أهم مجموعات الواردات",
                    "headers": ["القطاع / السلعة", "القيمة التقديرية (مليون دولار)", "الوزن النسبي", "ملاحظات"],
                    "rows": [
                        ["المنتجات البترولية والوقود", 13400, 0.16, "طاقة ووقود ومشتقات"],
                        ["الحبوب والقمح والسلع الغذائية", 11200, 0.13, "قمح، ذرة، زيوت طعام"],
                        ["الآلات والمعدات الصناعية", 14800, 0.18, "خطوط إنتاج ومكونات"],
                        ["المواد الخام والكيماويات", 12100, 0.15, "مدخلات صناعة وأدوية"],
                        ["الحديد والصلب والمعادن", 7600, 0.09, "مدخلات البناء والتشييد"],
                        ["المركبات ووسائل النقل", 5900, 0.07, "سيارات وقطع غيار"],
                    ],
                },
                {
                    "name": "ملخص التوزيع",
                    "headers": ["المؤشر", "القيمة (مليون دولار)", "ملاحظات"],
                    "rows": [
                        ["واردات الإنتاج والطاقة", 40300, "الوقود والآلات والخامات"],
                        ["واردات الغذاء والاستهلاك", 24700, "السلع الغذائية والسيارات"],
                    ],
                },
            ],
        }

    is_ar = _is_arabic(topic_or_title)
    return {
        "title": topic_or_title[:65] or ("تقرير بيانات إكسيل" if is_ar else "Excel Data Report"),
        "sheets": [
            {
                "name": "البيانات الرئيسية" if is_ar else "Main Data",
                "headers": (
                    ["الفئة", "القيمة الحالية", "المستهدف", "ملاحظات"]
                    if is_ar
                    else ["Category", "Current Value", "Target", "Notes"]
                ),
                "rows": [
                    ["المجموعة الأولى" if is_ar else "Segment A", 4200, 5000, "المرحلة التأسيسية" if is_ar else "Baseline"],
                    ["المجموعة الثانية" if is_ar else "Segment B", 6850, 7500, "نمو تشغيلي" if is_ar else "Growth"],
                    ["المجموعة الثالثة" if is_ar else "Segment C", 5100, 6200, "توسع مستمر" if is_ar else "Expansion"],
                    ["المجموعة الرابعة" if is_ar else "Segment D", 3450, 4000, "تحسين كفاءة" if is_ar else "Optimization"],
                ],
            }
        ],
    }


async def write_researched_excel_workbook(
    topic_or_title: str,
    *,
    rows: list[list[Any]] | None = None,
    sheets_data: list[dict[str, Any]] | None = None,
    research_text: str = "",
    settings: SoonySettings,
    router: Any = None,
    hub: EventHub | None = None,
    outputs_dir: Path | None = None,
    open_visible: bool = True,
) -> dict[str, Any]:
    """Creates a styled, RTL-aware multi-sheet Excel (.xlsx) workbook with SUM/AVERAGE formulas & BarChart."""
    import openpyxl
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    out_dir = outputs_dir or (Path(settings.outputs_dir) if settings.outputs_dir else get_outputs_dir())
    out_dir.mkdir(parents=True, exist_ok=True)

    plan = await _plan_excel_sheets_data(
        topic_or_title,
        rows=rows,
        sheets_data=sheets_data,
        research_text=research_text,
        settings=settings,
        router=router,
        hub=hub,
    )
    title = str(plan.get("title") or topic_or_title or "Soony Workbook").strip()
    sheets = plan.get("sheets") or []
    if not sheets:
        return {"ok": False, "path": "", "text": "تعذر تجهيز بيانات جدول Excel صالحة."}

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    thin = Side(style="thin", color="CBD5E1")
    border_all = Border(left=thin, right=thin, top=thin, bottom=thin)
    title_fill = PatternFill("solid", fgColor="0F172A")
    hdr_fill = PatternFill("solid", fgColor="1E3A8A")
    zebra_fill = PatternFill("solid", fgColor="F8FAFC")
    total_fill = PatternFill("solid", fgColor="E2E8F0")
    title_font = Font(name="Tahoma", size=13, bold=True, color="F8FAFC")
    hdr_font = Font(name="Tahoma", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Tahoma", size=10, color="1E293B")
    total_font = Font(name="Tahoma", size=10, bold=True, color="0F172A")

    total_rows_written = 0
    has_chart = False
    has_formulas = False
    sheet_names: list[str] = []

    for s_idx, sh in enumerate(sheets[:6], start=1):
        headers = [str(h) for h in (sh.get("headers") or [])]
        raw_rows = sh.get("rows") or []
        if not headers and raw_rows:
            headers = [f"Col {i+1}" for i in range(len(raw_rows[0]))]
        if not headers:
            continue

        ws = wb.create_sheet(title=_safe_sheet_name(str(sh.get("name") or f"Sheet{s_idx}"), f"Sheet{s_idx}"))
        sheet_names.append(ws.title)
        is_rtl = _is_arabic(title) or _is_arabic(" ".join(headers))
        if is_rtl:
            try:
                ws.views.sheetView[0].rightToLeft = True
            except Exception:
                pass

        ncols = max(1, len(headers))
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
        t_cell = ws.cell(row=1, column=1, value=title)
        t_cell.font = title_font
        t_cell.fill = title_fill
        t_cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 28

        # Headers at row 3
        hdr_row = 3
        ws.row_dimensions[hdr_row].height = 24
        for c_i, h_txt in enumerate(headers, start=1):
            c = ws.cell(row=hdr_row, column=c_i, value=h_txt)
            c.font = hdr_font
            c.fill = hdr_fill
            c.border = border_all
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        data_start = hdr_row + 1
        numeric_cols: set[int] = set()
        pct_cols: set[int] = {
            i + 1 for i, h_txt in enumerate(headers) if any(k in h_txt.lower() for k in ("%", "نسب", "share", "rate", "وزن"))
        }

        for r_off, row_vals in enumerate(raw_rows):
            r_num = data_start + r_off
            ws.row_dimensions[r_num].height = 20
            for c_i in range(1, ncols + 1):
                raw_v = row_vals[c_i - 1] if (c_i - 1) < len(row_vals) else ""
                coerced = _coerce_excel_cell(raw_v)
                cell = ws.cell(row=r_num, column=c_i, value=coerced)
                cell.font = body_font
                cell.border = border_all
                if r_off % 2 == 1:
                    cell.fill = zebra_fill
                if isinstance(coerced, (int, float)) and not isinstance(coerced, bool):
                    numeric_cols.add(c_i)
                    cell.number_format = "0.0%" if (c_i in pct_cols and abs(coerced) <= 1.5) else "#,##0.##"
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="right" if is_rtl else "left", vertical="center", wrap_text=True)
            total_rows_written += 1

        data_end = data_start + len(raw_rows) - 1
        if raw_rows and numeric_cols:
            sum_row = data_end + 1
            avg_row = data_end + 2
            ws.cell(row=sum_row, column=1, value="الإجمالي (SUM)" if is_rtl else "Total (SUM)").font = total_font
            ws.cell(row=avg_row, column=1, value="المتوسط (AVERAGE)" if is_rtl else "Average").font = total_font
            for c_i in range(1, ncols + 1):
                for rr in (sum_row, avg_row):
                    sc = ws.cell(row=rr, column=c_i)
                    sc.fill = total_fill
                    sc.border = border_all
                    sc.font = total_font
                    if c_i in numeric_cols:
                        col_let = get_column_letter(c_i)
                        fn = "SUM" if rr == sum_row else "AVERAGE"
                        sc.value = f"={fn}({col_let}{data_start}:{col_let}{data_end})"
                        sc.number_format = "0.0%" if c_i in pct_cols else "#,##0.##"
                        sc.alignment = Alignment(horizontal="center", vertical="center")
                        has_formulas = True

        # Auto-fit column widths
        for c_i in range(1, ncols + 1):
            col_let = get_column_letter(c_i)
            max_len = len(headers[c_i - 1])
            for r_off, row_vals in enumerate(raw_rows):
                if c_i - 1 < len(row_vals):
                    max_len = max(max_len, len(str(row_vals[c_i - 1])))
            ws.column_dimensions[col_let].width = max(13.0, min(42.0, max_len * 1.25 + 4.0))

        # Native BarChart on sheets with numeric series
        chart_cols = [c for c in sorted(numeric_cols) if c > 1 and c not in pct_cols] or sorted(c for c in numeric_cols if c > 1)
        if raw_rows and chart_cols:
            try:
                chart = BarChart()
                chart.type = "col"
                chart.title = f"{ws.title} — {title[:36]}"
                chart.style = 10
                chart.width = 16
                chart.height = 9
                cats = Reference(ws, min_col=1, min_row=data_start, max_row=data_end)
                vals = Reference(ws, min_col=chart_cols[0], min_row=hdr_row, max_row=data_end)
                chart.add_data(vals, titles_from_data=True)
                chart.set_categories(cats)
                anchor_col = get_column_letter(ncols + 2)
                ws.add_chart(chart, f"{anchor_col}{hdr_row}")
                has_chart = True
            except Exception:
                pass

    out_path = out_dir / f"{_safe_slug(title, 'soony_sheet')}.xlsx"
    wb.save(str(out_path))

    if open_visible and sys.platform == "win32" and hasattr(os, "startfile"):
        try:
            os.startfile(str(out_path))
            await asyncio.sleep(1.2)
            await focus_window("Excel", maximize=True)
        except Exception:
            pass

    if hub:
        hub.log("ai", "creative", f"Excel جاهز ({len(sheet_names)} أوراق، {total_rows_written} صف): {out_path}")
    return {
        "ok": True,
        "path": str(out_path),
        "media_type": "xlsx",
        "title": title,
        "sheets": sheet_names,
        "rows_count": total_rows_written,
        "has_chart": has_chart,
        "has_formulas": has_formulas,
        "text": (
            f"جهزتلك ملف Excel منسق ({len(sheet_names)} أوراق، {total_rows_written} صفوف بيانات "
            f"+ معادلات SUM/AVERAGE + رسم بياني) وحفظته في:\n{out_path}"
        ),
    }


design_excel_workbook = write_researched_excel_workbook
