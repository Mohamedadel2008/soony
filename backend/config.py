from __future__ import annotations

import json
import math
import os
import string
import sys
import threading
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def get_project_root() -> Path:
    """Resolves the Soony project or bundle root dynamically without hardcoded drive paths."""
    if getattr(sys, "frozen", False):
        exe = getattr(sys, "executable", "")
        if exe:
            return Path(exe).resolve().parent
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
    return Path(__file__).resolve().parent.parent


def get_repo_root() -> Path:
    """Finds the nearest ancestor directory containing .git, or falls back to get_project_root()."""
    if not getattr(sys, "frozen", False):
        here = Path(__file__).resolve().parent
        for candidate in (here, *here.parents):
            try:
                if (candidate / ".git").exists():
                    return candidate
            except Exception:
                continue
    return get_project_root()


def get_assets_dir() -> Path:
    """Locates the backend assets directory across dev checkout, PyInstaller _MEIPASS, and exe_dir."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets")
    candidates.append(Path(__file__).resolve().parent / "assets")
    repo_root = get_repo_root()
    proj_root = get_project_root()
    candidates.extend(
        [
            repo_root / "backend" / "assets",
            proj_root / "backend" / "assets",
        ]
    )
    exe = getattr(sys, "executable", "")
    if exe:
        candidates.append(Path(exe).resolve().parent / "assets")
    candidates.append(proj_root / "assets")

    for candidate in candidates:
        try:
            if candidate.exists() and candidate.is_dir():
                return candidate
        except Exception:
            continue
    return Path(__file__).resolve().parent / "assets"


def get_app_version() -> str:
    """Reads the application version from VERSION (else frontend/package.json, fallback '1.4.21')."""
    version_candidates: list[Path] = [
        get_repo_root() / "VERSION",
        get_project_root() / "VERSION",
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        version_candidates.append(Path(meipass) / "VERSION")
    exe = getattr(sys, "executable", "")
    if exe:
        exe_dir = Path(exe).resolve().parent
        version_candidates.extend([exe_dir / "VERSION", exe_dir.parent / "VERSION"])
    version_candidates.append(Path(__file__).resolve().parent / "VERSION")

    for vf in version_candidates:
        try:
            if vf.is_file():
                raw = vf.read_text(encoding="utf-8-sig").strip().lstrip("vV")
                if raw:
                    return raw
        except Exception:
            continue

    pkg_candidates: list[Path] = [
        get_repo_root() / "frontend" / "package.json",
        get_project_root() / "frontend" / "package.json",
    ]
    if exe:
        pkg_candidates.append(Path(exe).resolve().parent.parent / "app" / "package.json")
    for pf in pkg_candidates:
        try:
            if pf.is_file():
                data = json.loads(pf.read_text(encoding="utf-8-sig"))
                ver = str((data or {}).get("version") or "").strip().lstrip("vV")
                if ver:
                    return ver
        except Exception:
            continue

    return "1.4.21"


def _platform_app_data_dir() -> Path:
    if sys.platform == "win32" or os.name == "nt":
        local_app = (os.environ.get("LOCALAPPDATA") or "").strip()
        if local_app:
            return Path(local_app) / "Soony" / "data"
        return Path.home() / "AppData" / "Local" / "Soony" / "data"
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return Path(xdg).expanduser() / "soony"
    return Path.home() / ".local" / "share" / "soony"


def _is_dir_writable(path: Path) -> bool:
    try:
        if not path.exists() or not path.is_dir():
            return False
        probe = path / f".soony_write_probe_{os.getpid()}"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def get_data_dir() -> Path:
    """Resolves persistent Soony data directory across env override, portable bundle, dev checkout, and OS app data."""
    custom = (os.environ.get("SOONY_DATA_DIR") or "").strip()
    if custom:
        base = Path(custom).expanduser()
    elif getattr(sys, "frozen", False):
        exe = getattr(sys, "executable", "")
        exe_dir = Path(exe).resolve().parent if exe else get_project_root()
        portable_data = exe_dir / "data"
        base = portable_data if _is_dir_writable(portable_data) else _platform_app_data_dir()
    else:
        repo_root = get_repo_root()
        base = (repo_root / "data") if (repo_root / ".git").exists() else _platform_app_data_dir()

    base.mkdir(parents=True, exist_ok=True)
    (base / "cache").mkdir(parents=True, exist_ok=True)
    (base / "logs").mkdir(parents=True, exist_ok=True)
    return base


def get_outputs_dir() -> Path:
    """Returns and ensures the persistent outputs directory inside get_data_dir()."""
    out = get_data_dir() / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    return out


def get_ollama_models_dir() -> Path:
    """Returns the local Ollama models directory inside get_data_dir()."""
    return get_data_dir() / "ollama_models"


def default_allowed_directories() -> list[str]:
    """Returns full access to local outputs, user home, and all mounted Windows drives."""
    dirs: list[str] = [str(get_outputs_dir()), str(Path.home())]
    if sys.platform == "win32":
        for letter in string.ascii_uppercase:
            drive_root = Path(f"{letter}:\\")
            try:
                if drive_root.exists():
                    dirs.append(str(drive_root))
            except Exception:
                continue
    return dirs


DEFAULT_PRIVACY_BLACKLIST: list[str] = [
    "1password",
    "bitwarden",
    "keepass",
    "lastpass",
    "dashlane",
    "inprivate",
    "incognito",
    "تصفح خفي",
    "password",
    "كلمة المرور",
    "bank",
    "بنك",
    "cib",
    "nbe",
    "qnb",
    "paypal",
    "binance",
    "metamask",
    "otp",
]


class HotkeySettings(BaseModel):
    toggle_window: str = "CommandOrControl+Shift+H"
    wake: str = "CommandOrControl+Shift+Space"
    silent_ask: str = "Alt+Shift+S"
    incognito: str = "CommandOrControl+Shift+P"
    mute_mic: str = "CommandOrControl+Shift+M"
    cancel: str = "Escape"
    gaming_mode: str = "CommandOrControl+Shift+G"


class SoonySettings(BaseModel):
    user_name: str = "باشمهندس محمد"
    city: str = "Cairo"
    wake_word: str = "سوني"
    wake_variants: list[str] = Field(
        default_factory=lambda: [
            "سوني",
            "يا سوني",
            "soony",
            "hey soony",
            "sooni",
            "soonie",
            "suni",
        ]
    )
    wake_cue_text: str = "معاك يا حبي"
    wake_cue_variants: list[str] = Field(
        default_factory=lambda: [
            "معاك يا حبي",
            "أيوه، معاك يا حبي",
            "عيوني ليك يا حبي",
            "جاهزة للشغل!",
            "يلا بينا!",
            "سامعاك، قولي يا حبي",
        ]
    )
    wake_mode: Literal["both", "voice", "hotkey"] = "both"
    wake_sensitivity: float = 0.78
    noisy_room_mode: bool = False
    mic_gain: float = 1.6
    auto_gain_control: bool = True
    mic_muted: bool = False

    voice_gender: Literal["female", "male"] = "female"
    voice_style: Literal["soft-lively", "enthusiastic", "calm-soft", "natural"] = "soft-lively"
    tts_engine: Literal["auto", "gemini", "piper", "edge"] = "auto"
    gemini_tts_voice: str = "Leda"
    piper_voice_id: str = "arabic-female"
    tts_voice: str = "ar-EG-SalmaNeural"
    tts_rate: str = "+6%"
    tts_pitch: str = "+2Hz"
    tts_profile_ver: int = 3
    voice_reply_enabled: bool = True
    continuous_window_sec: int = 10
    speech_pause_grace_sec: float = 1.8
    barge_in_enabled: bool = True
    offline_stt_model: str = "base"
    avatar_model_url: str = ""

    screen_awareness: bool = True
    hover_lookup_enabled: bool = True
    incognito: bool = False
    proactive_mode: bool = False
    proactive_output_mode: Literal["toast", "voice", "silent"] = "toast"
    proactive_interval_sec: int = 60
    activity_tracking_enabled: bool = True
    auto_memory_extraction: bool = True
    startup_briefing: bool = True
    persona: Literal["friendly-egyptian", "chill-smart", "excited-inventor", "lazy-sleepy"] = (
        "friendly-egyptian"
    )
    allow_casual_slang: bool = True
    outputs_dir: str = Field(default_factory=lambda: str(get_outputs_dir()))
    allowed_directories: list[str] = Field(default_factory=default_allowed_directories)
    full_pc_control: bool = True
    agent_confirm_mode: Literal[
        "ask_important",
        "full_with_destructive_confirm",
        "full_autonomous",
    ] = "full_with_destructive_confirm"
    gmail_enabled: bool = False
    gmail_email: str = ""
    gmail_app_password: str = ""
    gmail_quiet_night: bool = True
    gaming_mode: bool = False
    auto_detect_gaming: bool = True
    hud_position: Literal["top-left", "top-right"] = "top-left"
    hud_opacity: float = 0.85
    show_gaming_timer: bool = True
    tts_volume: int = 100
    lite_mode: bool = False
    dynamic_island: bool = True
    startup_with_windows: bool = True
    auto_launch: bool = True
    background_mode: bool = True
    theme: Literal[
        "superdesign-void",
        "aurora-light",
        "midnight-dark",
        "frutiger-aero",
        "emerald-crystal",
        "pearl",
        "grey",
    ] = "superdesign-void"

    speed_mode: Literal["auto", "fast", "balanced", "deep"] = "auto"
    gemini_api_key: str = ""
    groq_api_key: str = ""
    openrouter_api_key: str = ""

    gemini_fast_model: str = "gemini-3.1-flash-lite"
    gemini_balanced_model: str = "gemini-3.1-flash-lite"
    gemini_deep_model: str = "gemini-3.1-flash-lite"
    groq_fast_model: str = "openai/gpt-oss-20b"
    groq_balanced_model: str = "openai/gpt-oss-120b"
    groq_stt_model: str = "whisper-large-v3-turbo"
    openrouter_model: str = "google/gemini-2.0-flash-exp:free"

    ollama_enabled: bool = True
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:0.5b"

    cloud_db_provider: str = "auto"
    cloud_db_url: str = ""
    cloud_db_key: str = ""
    cloud_sync_repo: str = ""
    github_token: str = ""
    github_auto_push: bool = False
    auto_daily_study_enabled: bool = True
    daily_study_min_minutes: int = 60

    privacy_blacklist: list[str] = Field(default_factory=lambda: list(DEFAULT_PRIVACY_BLACKLIST))
    hotkeys: HotkeySettings = Field(default_factory=HotkeySettings)

    @field_validator("speech_pause_grace_sec", mode="before")
    @classmethod
    def _clamp_speech_pause_grace_sec(cls, value: Any) -> float:
        if value is None or isinstance(value, bool):
            return 1.8
        try:
            num = float(value)
        except (TypeError, ValueError):
            return 1.8
        if not math.isfinite(num):
            return 1.8
        return round(max(0.5, min(4.5, num)), 3)


_MALE_GEMINI_VOICES: frozenset[str] = frozenset(
    {"Achird", "Puck", "Zubenelgenubi", "Enceladus", "Umbriel", "Fenrir", "Charon", "Orus", "Pulcherrima"}
)
_FEMALE_GEMINI_VOICES: frozenset[str] = frozenset(
    {"Leda", "Achernar", "Sulafat", "Vindemiatrix", "Despina", "Laomedeia", "Autonoe", "Callirrhoe", "Zephyr", "Aoede", "Kore", "Erinome"}
)


def _sync_gendered_voices(data: dict[str, Any], *, explicit_keys: set[str] | None = None) -> bool:
    """Ensures Gemini, Edge, and Piper voices match voice_gender unless explicitly overridden."""
    skip = explicit_keys or set()
    gender = data.get("voice_gender", "female")
    changed = False
    cur_g = str(data.get("gemini_tts_voice") or "").strip()
    if gender == "male":
        if "gemini_tts_voice" not in skip and cur_g and cur_g not in _MALE_GEMINI_VOICES:
            data["gemini_tts_voice"] = "Achird"
            changed = True
        if "tts_voice" not in skip and "Salma" in str(data.get("tts_voice", "")):
            data["tts_voice"] = "ar-EG-ShakirNeural"
            changed = True
        if "piper_voice_id" not in skip and data.get("piper_voice_id") == "arabic-female":
            data["piper_voice_id"] = "arabic-kareem"
            changed = True
    else:
        if "gemini_tts_voice" not in skip and cur_g and cur_g in _MALE_GEMINI_VOICES and cur_g not in _FEMALE_GEMINI_VOICES:
            data["gemini_tts_voice"] = "Leda"
            changed = True
        if "tts_voice" not in skip and "Shakir" in str(data.get("tts_voice", "")):
            data["tts_voice"] = "ar-EG-SalmaNeural"
            changed = True
        if "piper_voice_id" not in skip and data.get("piper_voice_id") in {"arabic-kareem", "arabic-male"}:
            data["piper_voice_id"] = "arabic-female"
            changed = True
    return changed


class SettingsManager:
    """Thread-safe persistent settings backed by JSON under DATA_DIR."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._lock = threading.RLock()
        self.data_dir = data_dir or get_data_dir()
        self.settings_path = self.data_dir / "settings.json"
        self._settings = self._load()

    def _load(self) -> SoonySettings:
        if self.settings_path.exists():
            raw_text = ""
            try:
                raw_text = self.settings_path.read_text(encoding="utf-8")
                raw = json.loads(raw_text)
                changed = False
                if raw.get("gemini_balanced_model") in {
                    "gemini-3-flash-preview",
                    "gemini-3.5-flash",
                    "gemini-3.7-flash",
                    "gemini-3.8-flash",
                    "gemini-flash-latest",
                    "gemini-2.5-flash",
                    "gemini-3.6-flash",
                }:
                    raw["gemini_balanced_model"] = "gemini-3.1-flash-lite"
                    changed = True
                if raw.get("gemini_fast_model") in {
                    "gemini-3.5-flash",
                    "gemini-2.5-flash",
                    "gemini-3-flash-preview",
                    "gemini-3.6-flash",
                    "gemini-3.7-flash",
                    "gemini-3.8-flash",
                    "gemini-flash-latest",
                }:
                    raw["gemini_fast_model"] = "gemini-3.1-flash-lite"
                    changed = True
                if raw.get("gemini_deep_model") in {
                    "gemini-3-flash-preview",
                    "gemini-3.5-flash",
                    "gemini-3.5-flash-lite",
                    "gemini-3.6-flash",
                    "gemini-3.7-flash",
                    "gemini-3.8-flash",
                    "gemini-2.5-flash",
                    "gemini-flash-latest",
                }:
                    raw["gemini_deep_model"] = "gemini-3.1-flash-lite"
                    changed = True
                if raw.get("wake_cue_text") in {"أيوه، معاك", "أؤمرني يا فندم", "اوؤمرني يا فندم"}:
                    raw["wake_cue_text"] = "معاك يا حبي"
                    changed = True
                if isinstance(raw.get("wake_cue_variants"), list) and any(
                    v in {"أؤمرني يا فندم", "اوؤمرني يا فندم"} for v in raw["wake_cue_variants"]
                ):
                    raw["wake_cue_variants"] = [
                        ("معاك يا حبي" if v in {"أؤمرني يا فندم", "اوؤمرني يا فندم"} else v)
                        for v in raw["wake_cue_variants"]
                    ]
                    changed = True
                if isinstance(raw.get("avatar_model_url"), str) and "soony.vrm" in raw["avatar_model_url"].lower():
                    raw["avatar_model_url"] = ""
                    changed = True
                if isinstance(raw.get("wake_variants"), list):
                    stale_ambiguous = {
                        "sunny",
                        "sonny",
                        "soney",
                        "soni",
                        "so knee",
                        "su ni",
                        "سون",
                        "سني",
                        "صني",
                        "سنى",
                        "ثوني",
                        "زوني",
                    }
                    raw_variants = [str(v).strip() for v in raw["wake_variants"] if str(v).strip()]
                    existing_variants = [v for v in raw_variants if v.lower() not in stale_ambiguous]
                    variants_changed = len(existing_variants) != len(raw_variants)
                    existing_low = {v.lower() for v in existing_variants}
                    required_variants = ("سوني", "يا سوني", "soony", "hey soony", "sooni", "soonie", "suni")
                    for rv in required_variants:
                        if rv.lower() not in existing_low:
                            existing_variants.append(rv)
                            existing_low.add(rv.lower())
                            variants_changed = True
                    if variants_changed:
                        raw["wake_variants"] = existing_variants
                        changed = True
                try:
                    tts_profile_ver = int(raw.get("tts_profile_ver") or 1)
                except (TypeError, ValueError):
                    tts_profile_ver = 1
                if tts_profile_ver < 3:
                    if raw.get("voice_gender", "female") != "male":
                        if raw.get("tts_rate") in {"", "+0%", "+2%", "+4%", "-3%"}:
                            raw["tts_rate"] = "+6%"
                        if raw.get("tts_pitch") in {"", "+0Hz", "+2Hz", "+5Hz", "-2Hz"}:
                            raw["tts_pitch"] = "+2Hz"
                    raw["tts_profile_ver"] = 3
                    changed = True
                if _sync_gendered_voices(raw):
                    changed = True
                if "background_mode" not in raw:
                    raw["background_mode"] = True
                    changed = True
                if "auto_launch" in raw and "startup_with_windows" not in raw:
                    raw["startup_with_windows"] = bool(raw["auto_launch"])
                    changed = True
                elif "startup_with_windows" in raw and "auto_launch" not in raw:
                    raw["auto_launch"] = bool(raw["startup_with_windows"])
                    changed = True

                def _is_stale_legacy_outputs(val: Any) -> bool:
                    if not isinstance(val, str) or not val.strip():
                        return False
                    parts = [p.lower() for p in val.strip().replace("\\", "/").split("/") if p]
                    if parts == ["d:", "soony", "data", "outputs"]:
                        return not Path(f"{parts[0]}/{parts[1]}").exists()
                    return False

                if _is_stale_legacy_outputs(raw.get("outputs_dir")):
                    raw["outputs_dir"] = str(get_outputs_dir())
                    changed = True
                if isinstance(raw.get("allowed_directories"), list):
                    cur_outputs = str(get_outputs_dir())
                    migrated_dirs = [
                        (cur_outputs if _is_stale_legacy_outputs(item) else item)
                        for item in raw["allowed_directories"]
                    ]
                    if migrated_dirs != raw["allowed_directories"]:
                        raw["allowed_directories"] = migrated_dirs
                        changed = True
                cfg = SoonySettings.model_validate(raw)
                if changed:
                    self._write(cfg)
                return cfg
            except Exception:
                # Never silently wipe API keys or user settings on a malformed file
                try:
                    self.settings_path.with_suffix(".json.bak").write_text(raw_text, encoding="utf-8")
                except Exception:
                    pass
                try:
                    partial = json.loads(raw_text) if raw_text else {}
                    if isinstance(partial, dict):
                        valid_fields = {k: v for k, v in partial.items() if k in SoonySettings.model_fields}
                        recovered = SoonySettings.model_validate(valid_fields)
                        return recovered
                except Exception:
                    pass
        default_cfg = SoonySettings()
        self._write(default_cfg)
        return default_cfg

    def _write(self, cfg: SoonySettings) -> None:
        tmp_path = self.settings_path.with_suffix(".json.tmp")
        tmp_path.write_text(
            cfg.model_dump_json(indent=2),
            encoding="utf-8",
        )
        os.replace(tmp_path, self.settings_path)

    @property
    def current(self) -> SoonySettings:
        with self._lock:
            return self._settings

    def update(self, patch: dict[str, Any]) -> SoonySettings:
        with self._lock:
            merged = self._settings.model_dump()
            for key, value in patch.items():
                if key == "hotkeys" and isinstance(value, dict):
                    merged["hotkeys"] = {**merged["hotkeys"], **value}
                elif key in merged:
                    merged[key] = value
            if "auto_launch" in patch and "startup_with_windows" not in patch:
                merged["startup_with_windows"] = bool(patch["auto_launch"])
            elif "startup_with_windows" in patch and "auto_launch" not in patch:
                merged["auto_launch"] = bool(patch["startup_with_windows"])
            if "voice_gender" in patch:
                _sync_gendered_voices(merged, explicit_keys=set(patch.keys()))
            updated = SoonySettings.model_validate(merged)
            self._settings = updated
            self._write(updated)
            return updated

    def masked_public_view(self) -> dict[str, Any]:
        """Returns settings dict with API keys masked unless explicitly needed in editor."""
        with self._lock:
            data = self._settings.model_dump()
            for secret_key in (
                "gemini_api_key",
                "groq_api_key",
                "openrouter_api_key",
                "gmail_app_password",
                "cloud_db_key",
                "github_token",
            ):
                val = data.get(secret_key, "")
                data[f"{secret_key}_configured"] = bool(val)
                data[secret_key] = (
                    f"{val[:4]}...{val[-4:]}" if len(val) > 10 else ("***" if val else "")
                )
            return data
