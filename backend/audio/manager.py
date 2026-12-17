from __future__ import annotations

import asyncio
from collections import deque
import concurrent.futures
import gc
import logging
import math
import queue
import re
import threading
import time
import types as _types
from pathlib import Path
from typing import Any

import numpy as np

_log = logging.getLogger("soony.audio.manager")

try:
    import sounddevice as sd  # type: ignore[import-untyped]

    _SD_AVAILABLE = True
except (ImportError, OSError) as _sd_exc:
    _SD_AVAILABLE = False
    _log.warning("sounddevice unavailable on this platform (%s); voice mic capture disabled", _sd_exc)

    def _sd_unavailable(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError(f"sounddevice unavailable: {_sd_exc}")

    sd = _types.SimpleNamespace(  # type: ignore[assignment]
        OutputStream=_sd_unavailable,
        InputStream=_sd_unavailable,
        stop=lambda *_a, **_kw: None,
    )

from agent.cua import ComputerUseAgent
from agent.web_search import web_search_and_fact_check
from audio.devices import AudioDevicesState, DefaultAudioTracker
from audio.openwakeword_detector import OpenWakeWordDetector
from audio.stt import (
    STTEngine,
    _is_garbage_transcript,
    float32_to_wav_bytes,
    preprocess_speech_audio,
)
from audio.tts import TTSEngine, _strip_ai_instructions_for_speech, detect_speech_language
from audio.vad import SileroVadONNX, compute_aec_human_speech, subtract_speaker_echo
from audio.wake_word import LocalWakeWordDetector
from config import SettingsManager
from logging_hub import EventHub, trim_process_working_set
from router.llm_router import (
    LLMRouter,
    build_soony_bilingual_intro,
    enforce_honest_execution_claims,
    extract_exec_goal_tag,
    is_self_introduction_request,
)
from storage.db import SoonyDB
from vision.camera import capture_webcam_frame
from vision.capture import (
    capture_active_screen,
    capture_cursor_focus,
    capture_swept_region,
    get_cursor_coords,
)
from vision.privacy import check_screen_privacy
from workspace.memory_engine import extract_explicit_memory_from_prompt
from workspace.routines import activate_routine
from workspace.scheduler import parse_natural_due_at

def _localized_voice_msg(lang: str, key: str, **kwargs: Any) -> str:
    """Returns a short natural system/status message matching the speaker's detected language."""
    lc = (lang or "ar").lower()
    if lc not in {"ar", "en", "fr", "es", "de", "it", "tr", "ru", "ja", "ko", "zh"}:
        lc = "en"
    user_name = str(kwargs.get("user_name") or "").strip()
    target = str(kwargs.get("target") or "").strip()
    reason = str(kwargs.get("reason") or "").strip()
    templates: dict[str, dict[str, str]] = {
        "retry": {
            "ar": "معلش مسمعتكش بوضوح، ممكن تقولها تاني؟",
            "en": "Sorry, I couldn't hear you clearly — could you say that once more?",
            "fr": "Désolée, je ne t'ai pas bien entendue — tu peux répéter ?",
            "es": "Perdón, no te escuché bien — ¿puedes repetirlo?",
            "de": "Entschuldigung, ich habe dich nicht klar verstanden — kannst du das wiederholen?",
            "it": "Scusa, non ti ho sentito bene — puoi ripeterlo?",
            "tr": "Kusura bakma, seni net duyamadım — tekrar söyler misin?",
            "ru": "Извини, я плохо расслышала — можешь повторить?",
            "ja": "すみません、よく聞き取れませんでした。もう一度言ってもらえますか？",
            "ko": "죄송해요, 잘 못 들었어요. 다시 한번 말씀해 주시겠어요?",
            "zh": "不好意思，我没听清，能再说一遍吗？",
        },
        "retry_toast": {
            "ar": "مسمعتكش بوضوح — جرب تقولي تاني",
            "en": "I couldn't hear you clearly — please try again",
            "fr": "Je n'ai pas bien entendu — réessaie",
            "es": "No te escuché bien — inténtalo de nuevo",
            "de": "Nicht klar verstanden — bitte erneut versuchen",
            "it": "Non ho sentito bene — riprova",
            "tr": "Net duyamadım — lütfen tekrar dene",
            "ru": "Плохо слышно — попробуй ещё раз",
            "ja": "よく聞き取れませんでした — もう一度お試しください",
            "ko": "잘 안 들렸어요 — 다시 시도해 주세요",
            "zh": "没听清 — 请再试一次",
        },
        "listen_again": {
            "ar": "قولي تاني...",
            "en": "Say that again...",
            "fr": "Je t'écoute...",
            "es": "Dime de nuevo...",
            "de": "Sag es nochmal...",
            "it": "Dimmi pure...",
            "tr": "Tekrar söyle...",
            "ru": "Повтори, пожалуйста...",
            "ja": "もう一度どうぞ...",
            "ko": "다시 말씀해 주세요...",
            "zh": "请再说一遍...",
        },
        "thinking": {
            "ar": "جاري الفهم والرد...",
            "en": "Thinking...",
            "fr": "Réflexion...",
            "es": "Pensando...",
            "de": "Denke nach...",
            "it": "Sto pensando...",
            "tr": "Düşünüyorum...",
            "ru": "Думаю...",
            "ja": "考えています...",
            "ko": "생각 중...",
            "zh": "思考中...",
        },
        "app_quit": {
            "ar": f"حاضر يا {user_name}، بقفل تطبيق سوني بالكامل دلوقتي. مع السلامة!" if user_name else "حاضر، بقفل تطبيق سوني بالكامل دلوقتي. مع السلامة!",
            "en": "Got it, closing Soony completely now. Goodbye!",
            "fr": "Compris, je ferme Soony complètement maintenant. À bientôt !",
            "es": "Entendido, cierro Soony por completo ahora. ¡Hasta luego!",
            "de": "Verstanden, ich schließe Soony jetzt komplett. Tschüss!",
            "it": "Capito, chiudo Soony completamente adesso. A presto!",
            "tr": "Tamam, Soony'yi tamamen kapatıyorum. Görüşürüz!",
            "ru": "Поняла, полностью закрываю Soony. До встречи!",
            "ja": "わかりました、Soonyを完全に終了します。またね！",
            "ko": "알겠어요, Soony를 완전히 종료할게요. 안녕히 계세요!",
            "zh": "好的，现在完全关闭 Soony。再见！",
        },
        "app_quit_spoken": {
            "ar": "حاضر، بقفل سوني دلوقتي.",
            "en": "Got it, closing Soony now.",
            "fr": "Compris, je ferme Soony maintenant.",
            "es": "Entendido, cierro Soony ahora.",
            "de": "Verstanden, ich schließe Soony jetzt.",
            "it": "Capito, chiudo Soony adesso.",
            "tr": "Tamam, Soony'yi kapatıyorum.",
            "ru": "Поняла, закрываю Soony.",
            "ja": "わかりました、Soonyを終了します。",
            "ko": "알겠어요, Soony를 종료할게요.",
            "zh": "好的，正在关闭 Soony。",
        },
        "stopped": {
            "ar": "حاضر، وقفت الصوت والطلب حالياً.",
            "en": "Got it, stopped speaking and cancelled the current request.",
            "fr": "Compris, j'ai arrêté et annulé la demande en cours.",
            "es": "Entendido, detuve la voz y cancelé la solicitud actual.",
            "de": "Verstanden, ich habe angehalten und die aktuelle Anfrage abgebrochen.",
            "it": "Capito, ho fermato la voce e annullato la richiesta.",
            "tr": "Tamam, sesi durdurdum ve isteği iptal ettim.",
            "ru": "Поняла, остановила озвучку и отменила текущий запрос.",
            "ja": "わかりました、音声と現在のリクエストを停止しました。",
            "ko": "알겠어요, 음성과 현재 요청을 멈췄어요.",
            "zh": "好的，已停止语音并取消当前请求。",
        },
        "camera_incognito": {
            "ar": "الوضع الخفي شغال دلوقتي — مقدرش أفتح الكاميرا لحماية خصوصيتك.",
            "en": "Incognito mode is active — I can't open the camera to protect your privacy.",
            "fr": "Le mode incognito est actif — je ne peux pas ouvrir la caméra pour protéger ta vie privée.",
            "es": "El modo incógnito está activo — no puedo abrir la cámara para proteger tu privacidad.",
            "de": "Der Inkognito-Modus ist aktiv — ich kann die Kamera zum Schutz deiner Privatsphäre nicht öffnen.",
            "it": "La modalità incognito è attiva — non posso aprire la fotocamera per proteggere la tua privacy.",
            "tr": "Gizli mod açık — gizliliğini korumak için kamerayı açamıyorum.",
            "ru": "Включён режим инкогнито — я не могу открыть камеру ради твоей конфиденциальности.",
            "ja": "シークレットモードが有効なため、プライバシー保護のためカメラを開けません。",
            "ko": "시크릿 모드가 켜져 있어서 개인정보 보호를 위해 카메라를 열 수 없어요.",
            "zh": "隐身模式已开启，为保护隐私无法打开摄像头。",
        },
        "camera_unavailable": {
            "ar": "ملقيتش كاميرا متاحة أو الكاميرا مشغولة ببرنامج تاني دلوقتي.",
            "en": "No camera is available right now, or another app is using it.",
            "fr": "Aucune caméra n'est disponible ou une autre application l'utilise.",
            "es": "No hay cámara disponible o otra aplicación la está usando.",
            "de": "Keine Kamera verfügbar oder sie wird gerade von einer anderen App verwendet.",
            "it": "Nessuna fotocamera disponibile o è usata da un'altra app.",
            "tr": "Kullanılabilir kamera yok veya başka bir uygulama kullanıyor.",
            "ru": "Камера недоступна или занята другим приложением.",
            "ja": "利用可能なカメラが見つからないか、他のアプリが使用中です。",
            "ko": "사용 가능한 카메라가 없거나 다른 앱에서 사용 중이에요.",
            "zh": "没有可用的摄像头，或者正被其他应用占用。",
        },
        "agent_started": {
            "ar": f"تمام يا {user_name}، بدأت أنفذ طلبك قدامك على الشاشة وهقولك النتيجة الحقيقية أول ما يخلص." if user_name else "تمام، بدأت أنفذ طلبك قدامك على الشاشة وهقولك النتيجة أول ما يخلص.",
            "en": "Got it, I'm running your request on screen right now and I'll tell you as soon as it's done.",
            "fr": "C'est parti, j'exécute ta demande à l'écran et je te préviens dès que c'est fini.",
            "es": "Listo, estoy ejecutando tu solicitud en pantalla y te aviso en cuanto termine.",
            "de": "Alles klar, ich führe deine Aufgabe jetzt auf dem Bildschirm aus und melde mich, sobald sie fertig ist.",
            "it": "Perfetto, sto eseguendo la tua richiesta sullo schermo e ti avviso appena finisce.",
            "tr": "Tamam, isteğini ekranda hemen yapıyorum, bitince haber vereceğim.",
            "ru": "Хорошо, выполняю твой запрос прямо на экране и сразу сообщу результат.",
            "ja": "わかりました、画面上で実行しています。終わったらすぐお知らせします。",
            "ko": "알겠어요, 화면에서 바로 실행하고 끝나면 알려드릴게요.",
            "zh": "好的，我正在屏幕上执行你的请求，完成后马上告诉你。",
        },
        "agent_done": {
            "ar": "خلصتلك المهمة قدامك على الشاشة أهو!",
            "en": "All done! I finished the task on your screen.",
            "fr": "C'est fait ! J'ai terminé la tâche à l'écran.",
            "es": "¡Listo! Terminé la tarea en tu pantalla.",
            "de": "Fertig! Ich habe die Aufgabe auf deinem Bildschirm abgeschlossen.",
            "it": "Fatto! Ho completato l'attività sullo schermo.",
            "tr": "Tamamlandı! Görevi ekranında bitirdim.",
            "ru": "Готово! Я выполнила задачу на экране.",
            "ja": "完了しました！画面上のタスクを終えました。",
            "ko": "완료했어요! 화면에서 작업을 마쳤습니다.",
            "zh": "完成了！我已经在屏幕上完成了任务。",
        },
        "agent_failed": {
            "ar": f"معرفتش أكمل المهمة دي، السبب إن {reason[:120]}" if reason else "معرفتش أكمل المهمة دي.",
            "en": f"I couldn't finish that task: {reason[:120]}" if reason else "I couldn't finish that task.",
            "fr": f"Je n'ai pas pu terminer cette tâche : {reason[:120]}" if reason else "Je n'ai pas pu terminer cette tâche.",
            "es": f"No pude completar esa tarea: {reason[:120]}" if reason else "No pude completar esa tarea.",
            "de": f"Ich konnte die Aufgabe nicht abschließen: {reason[:120]}" if reason else "Ich konnte die Aufgabe nicht abschließen.",
            "it": f"Non sono riuscita a completare l'attività: {reason[:120]}" if reason else "Non sono riuscita a completare l'attività.",
            "tr": f"Bu görevi tamamlayamadım: {reason[:120]}" if reason else "Bu görevi tamamlayamadım.",
            "ru": f"Не получилось завершить задачу: {reason[:120]}" if reason else "Не получилось завершить задачу.",
            "ja": f"タスクを完了できませんでした: {reason[:120]}" if reason else "タスクを完了できませんでした。",
            "ko": f"작업을 완료하지 못했어요: {reason[:120]}" if reason else "작업을 완료하지 못했어요.",
            "zh": f"无法完成该任务：{reason[:120]}" if reason else "无法完成该任务。",
        },
        "agent_confirm": {
            "ar": f"حاضر يا {user_name}، طالع لك نافذة التأكيد لتنفيذ {target}." if user_name else f"حاضر، طالع لك نافذة التأكيد لتنفيذ {target}.",
            "en": f"Please confirm on screen to run {target}.",
            "fr": f"Confirme à l'écran pour exécuter {target}.",
            "es": f"Confirma en pantalla para ejecutar {target}.",
            "de": f"Bitte auf dem Bildschirm bestätigen, um {target} auszuführen.",
            "it": f"Conferma sullo schermo per eseguire {target}.",
            "tr": f"{target} işlemini çalıştırmak için ekrandan onayla.",
            "ru": f"Подтверди на экране запуск: {target}.",
            "ja": f"{target} を実行するには画面で確認してください。",
            "ko": f"{target} 실행을 화면에서 확인해 주세요.",
            "zh": f"请在屏幕上确认以执行 {target}。",
        },
        "clarification_cancelled": {
            "ar": "تم إلغاء الطلب.",
            "en": "Request cancelled.",
            "fr": "Demande annulée.",
            "es": "Solicitud cancelada.",
            "de": "Anfrage abgebrochen.",
            "it": "Richiesta annullata.",
            "tr": "İstek iptal edildi.",
            "ru": "Запрос отменён.",
            "ja": "リクエストをキャンセルしました。",
            "ko": "요청이 취소되었어요.",
            "zh": "请求已取消。",
        },
    }
    bucket = templates.get(key) or {}
    return bucket.get(lc) or bucket.get("en") or bucket.get("ar") or ""


_ARABIC_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")


def _normalize_ar(text: str) -> str:
    clean = _ARABIC_DIACRITICS_RE.sub("", text.strip().lower())
    return clean.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه")


_SILENT_TAG_RE = re.compile(
    r"[\[\(]\s*(?:silent|silence|noise|inaudible|unintelligible|unclear|static|music|applause|laughter|breathing|cough|blank_audio|unk|صمت|ضوضاء|غير واضح|غير مسموع|موسيقى|همهمة|نفس)\s*[\]\)]",
    flags=re.I,
)
_STT_JUNK_EXACT = {
    "",
    "silent",
    "silence",
    "noise",
    "inaudible",
    "unclear",
    "unk",
    "music",
    "صمت",
    "ضوضاء",
    "سوني soony",
    "ترجمه",
    "اشتركوا",
    "اشتركوا في القناه",
    "شكرا للمشاهده",
    "thank you for watching",
    "thanks for watching",
    "subtitles by",
    "uh",
    "uhh",
    "um",
    "umm",
    "er",
    "erm",
    "ah",
    "ahh",
    "oh",
    "eh",
    "hmm",
    "hm",
    "mm",
    "mmm",
    "مم",
    "ممم",
    "هم",
    "همم",
    "هممم",
    "ام",
    "امم",
    "اممم",
    "ااا",
    "اه",
    "ااه",
    "يعني",
    "يعنى",
    "بس",
}


def _speech_band_energy_ratio(signal: np.ndarray, sample_rate: int = 16000) -> float:
    """Fast <0.1ms NumPy FFT ratio of human speech band (300-3400 Hz) energy to total non-DC energy."""
    flat = np.asarray(signal, dtype=np.float32).flatten()
    n = flat.size
    if n < 64:
        return 0.0
    if n > 8192:
        flat = flat[-8192:]
        n = 8192
    centered = flat - float(np.mean(flat))
    spec = np.fft.rfft(centered)
    power = spec.real * spec.real + spec.imag * spec.imag
    total = float(np.sum(power[1:]))
    if total <= 1e-12:
        return 0.0
    freqs = np.fft.rfftfreq(n, 1.0 / float(sample_rate))
    band_mask = (freqs >= 300.0) & (freqs <= 3400.0)
    return float(np.sum(power[band_mask])) / total


def is_valid_spoken_transcript(transcript: str) -> bool:
    """Returns True only when STT/audio comprehension captured real intelligible human speech (not silence/noise/hallucinations)."""
    raw = (transcript or "").strip()
    if not raw:
        return False
    if _SILENT_TAG_RE.search(raw):
        stripped = _SILENT_TAG_RE.sub("", raw).strip()
        if not stripped:
            return False
        raw = stripped
    if _is_garbage_transcript(raw):
        return False
    norm = re.sub(r"[^\w\u0600-\u06FF\s]", " ", _normalize_ar(raw))
    norm = " ".join(norm.split())
    if not norm or norm in _STT_JUNK_EXACT:
        return False
    letters = [ch for ch in norm if ch.isalpha() or ("\u0621" <= ch <= "\u064a")]
    return len(letters) >= 2


def _resolve_speech_pause_grace_sec(settings: Any) -> float:
    raw = getattr(settings, "speech_pause_grace_sec", 1.8)
    if raw is None or isinstance(raw, bool):
        return 1.8
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 1.8
    if not math.isfinite(val):
        return 1.8
    return max(0.5, min(4.5, val))


def _is_uncomprehended_voice_reply(reply_text: str, transcript: str = "") -> bool:
    """Prevents Soony from speaking 'I didn't hear/understand you' filler when audio wasn't clearly comprehended."""
    r_norm = _normalize_ar(reply_text or "")
    if not r_norm:
        return True
    t_norm = _normalize_ar(transcript or "")
    if any(k in t_norm for k in ("سامع", "فاهم", "hear", "understand", "واضح")):
        return False
    unheard_cues = (
        "مسمعتكش",
        "مسمعتش",
        "مش سامعاك",
        "مش سامعك",
        "لم اسمع",
        "لم افهم",
        "مش فاهماك",
        "مش فاهمك",
        "الصوت مش واضح",
        "صوتك مش واضح",
        "كلامك مش واضح",
        "مقدرتش اسمع",
        "didn't hear",
        "didnt hear",
        "couldn't hear",
        "couldnt hear",
        "didn't catch",
        "could not understand",
        "couldn't understand",
        "inaudible",
    )
    return any(cue in r_norm for cue in unheard_cues)


STOP_VOICE_COMMANDS = (
    "خلاص",
    "كفاية",
    "كفايه",
    "شكرا",
    "شكراً",
    "اسكت",
    "اسكتي",
    "وقف",
    "وقفي",
    "توقف",
    "توقفي",
    "ايقاف",
    "إيقاف",
    "الغي",
    "الغاء",
    "إلغاء",
    "بس خلاص",
    "stop",
    "cancel",
    "nevermind",
    "quiet",
    "shut up",
    "arrête",
    "arrete",
    "para",
    "detente",
    "stopp",
    "dur",
)

_STOP_CMD_FILLERS = {
    "يا",
    "سوني",
    "soony",
    "sony",
    "please",
    "now",
    "it",
    "talking",
    "speaking",
    "الصوت",
    "الكلام",
    "الطلب",
    "دلوقتي",
    "حالا",
    "لو",
    "سمحت",
    "سمحتي",
    "من",
    "فضلك",
}

_NORMALIZED_STOP_CMDS = tuple(_normalize_ar(cmd) for cmd in STOP_VOICE_COMMANDS)


def is_stop_command(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    clean = re.sub(r"[.,!?،؟!\"'()\[\]{}:;~\-]+", " ", _normalize_ar(raw))
    clean = " ".join(clean.split())
    if not clean:
        return False
    if clean in _NORMALIZED_STOP_CMDS:
        return True
    for cmd in _NORMALIZED_STOP_CMDS:
        if clean.startswith(cmd + " "):
            rest = clean[len(cmd) :].strip().split()
            if rest and all(tok in _STOP_CMD_FILLERS for tok in rest):
                return True
            if len(clean) <= len(cmd) + 6 and not any(t in _NON_SELF_QUIT_TOKENS for t in rest):
                return True
    return False


_APP_QUIT_VERBS = {
    "اقفل",
    "اقفلي",
    "قفل",
    "قفلي",
    "تقفلي",
    "اقفلو",
    "اخرج",
    "اخرجي",
    "تخرجي",
    "اطلع",
    "اطلعي",
    "تطلعي",
    "انهاء",
    "انهي",
    "close",
    "quit",
    "exit",
    "terminate",
    "shutdown",
}

_APP_QUIT_SELF_FILLER = {
    "يا",
    "سوني",
    "سونيي",
    "soony",
    "sony",
    "تطبيق",
    "التطبيق",
    "برنامج",
    "البرنامج",
    "نفسك",
    "نفسها",
    "نفسه",
    "yourself",
    "app",
    "the",
    "application",
    "program",
    "كله",
    "كلها",
    "كل",
    "حاجه",
    "شيء",
    "everything",
    "all",
    "completely",
    "totally",
    "حالا",
    "دلوقتي",
    "بسرعه",
    "خالص",
    "نهائي",
    "نهائيا",
    "بقا",
    "بقي",
    "يلا",
    "لو",
    "سمحت",
    "سمحتي",
    "من",
    "فضلك",
    "please",
    "now",
    "خلاص",
    "تماما",
    "بره",
    "مع",
    "السلامه",
    "bye",
    "goodbye",
    "ده",
    "دي",
    "و",
    "and",
}

_NON_SELF_QUIT_TOKENS = {
    "جهاز",
    "الجهاز",
    "كمبيوتر",
    "الكمبيوتر",
    "لاب",
    "اللابتوب",
    "ويندوز",
    "الويندوز",
    "شاشه",
    "الشاشه",
    "صوت",
    "الصوت",
    "مايك",
    "المايك",
    "ميك",
    "الميك",
    "ميكروفون",
    "الميكروفون",
    "تاسك",
    "بورت",
    "البورت",
    "port",
    "تبويب",
    "التبويب",
    "صفحه",
    "الصفحه",
    "ملف",
    "الملف",
    "ملفات",
    "الملفات",
    "مستند",
    "المستند",
    "نافذه",
    "النافذه",
    "شباك",
    "الشباك",
    "لعبه",
    "اللعبه",
    "كروم",
    "الكروم",
    "chrome",
    "ايدج",
    "edge",
    "فايرفوكس",
    "firefox",
    "فوتوشوب",
    "photoshop",
    "وورد",
    "الوورد",
    "word",
    "اكسيل",
    "اكسل",
    "excel",
    "باوربوينت",
    "بوربوينت",
    "powerpoint",
    "تليجرام",
    "telegram",
    "واتساب",
    "الواتساب",
    "whatsapp",
    "يوتيوب",
    "youtube",
    "ديسكورد",
    "discord",
    "سبوتيفاي",
    "spotify",
    "نوتباد",
    "notepad",
    "الرسام",
    "paint",
    "باورشيل",
    "powershell",
    "فيديو",
    "اغنيه",
    "كاميرا",
    "الكاميرا",
    "بلوتوث",
    "البلوتوث",
    "wifi",
    "نت",
    "النت",
    "انترنت",
    "الانترنت",
    "مجلد",
    "المجلد",
    "فولدر",
    "الفولدر",
    "سيرفر",
    "السيرفر",
    "server",
    "متصفح",
    "المتصفح",
    "شات",
    "الشات",
    "تذكير",
    "التذكير",
    "الوضع",
    "نور",
    "النور",
}


def is_app_quit_command(text: str) -> bool:
    """Returns True ONLY when the user asks Soony itself to close/exit completely (not PC/audio/other apps)."""
    if not text or not text.strip():
        return False
    norm = _normalize_ar(text).replace("shut down", "shutdown")
    clean = re.sub(r"[.,!?،؟!\"'()\[\]{}:;~\-]+", " ", norm)
    clean = " ".join(clean.split())
    if not clean:
        return False

    if any(p in clean for p in ("واي فاي", "google chrome", "turn off pc", "shutdown computer", "اعاده تشغيل", "ريستارت")):
        return False

    raw_tokens = clean.split()
    tokens: list[str] = []
    for tok in raw_tokens:
        if tok.startswith("و") and len(tok) > 2:
            tail = tok[1:]
            if tail in _APP_QUIT_VERBS or tail in _APP_QUIT_SELF_FILLER:
                tokens.append(tail)
                continue
        tokens.append(tok)

    if any(t in _NON_SELF_QUIT_TOKENS for t in tokens):
        return False

    m_named = re.search(r"\b(?:برنامج|تطبيق|app|program|application)\s+([a-z0-9_\u0621-\u064a]+)", clean)
    if m_named:
        after = m_named.group(1)
        if after not in _APP_QUIT_SELF_FILLER:
            return False

    if not any(t in _APP_QUIT_VERBS for t in tokens):
        return False

    leftover = [t for t in tokens if t not in _APP_QUIT_VERBS and t not in _APP_QUIT_SELF_FILLER]
    return len(leftover) == 0


_AGENT_VERBS = (
    "افتح",
    "تفتح",
    "افتحي",
    "تفتحي",
    "افتحل",
    "تفتحل",
    "شغل",
    "تشغل",
    "شغلي",
    "تشغلي",
    "اقفل",
    "اقفلي",
    "اكتب",
    "تكتب",
    "اكتبي",
    "تكتبي",
    "اكتبلي",
    "صمم",
    "تصمم",
    "صممي",
    "صمملي",
    "صمميلي",
    "ارسم",
    "ارسمي",
    "أنشئ",
    "انشئ",
    "اعمل",
    "اعملي",
    "اعمليلي",
    "جهز",
    "جهزي",
    "نظم",
    "تنظم",
    "نظمي",
    "نظملي",
    "رتب",
    "ترتب",
    "رتبي",
    "رتبلي",
    "انقل",
    "تنقل",
    "امسح",
    "تمسح",
    "احذف",
    "تحذف",
    "نفذ",
    "نفذي",
    "اعمل بحث",
    "ابحث",
    "ابحثي",
    "دور",
    "دوري",
    "دورلي",
    "تدور",
    "تدوري",
    "ادخل",
    "ادخلي",
    "نسق",
    "نسقي",
    "تنسق",
    "تنسقي",
    "ظبط",
    "ظبطي",
    "ظبطلي",
    "غير",
    "غيري",
    "اضبط",
    "اضبطي",
    "عدل",
    "عدلي",
    "احفظ",
    "احفظي",
    "انسخ",
    "انسخي",
    "ابعت",
    "ابعتي",
    "ارسل",
    "ارسلي",
    "هاتلي",
    "هات",
    "حرك",
    "حركي",
    "اسحب",
    "اسحبي",
    "اضغط",
    "اضغطي",
    "دوس",
    "دوسي",
    "كليك",
    "سكرول",
    "اقرا",
    "اقري",
    "نزل",
    "نزلي",
    "نزللي",
    "حمل",
    "حملي",
    "ثبت",
    "ثبتي",
    "سطب",
    "سطبي",
    "download",
    "install",
    "open",
    "launch",
    "close",
    "start",
    "organize",
    "design",
    "create",
    "delete",
    "remove",
    "draw",
    "click",
    "move",
    "drag",
    "scroll",
    "type",
    "press",
    "search",
    "research",
    "screenshot",
    "capture",
    "ouvre",
    "ouvrir",
    "lance",
    "lancer",
    "ferme",
    "fermer",
    "clique",
    "cliquer",
    "déplace",
    "deplace",
    "défile",
    "defile",
    "scrolle",
    "cherche",
    "chercher",
    "recherche",
    "crée",
    "cree",
    "créer",
    "supprime",
    "supprimer",
    "télécharge",
    "telecharge",
    "installe",
    "installer",
    "abre",
    "abrir",
    "lanza",
    "cierra",
    "cerrar",
    "clic",
    "mueve",
    "mover",
    "desplaza",
    "busca",
    "buscar",
    "crea",
    "elimina",
    "borra",
    "descarga",
    "instala",
    "öffne",
    "offne",
    "oeffne",
    "öffnen",
    "starte",
    "schließe",
    "schliesse",
    "klicke",
    "klick",
    "bewege",
    "suche",
    "erstelle",
    "lösche",
    "losche",
    "lade",
    "installiere",
    "aç",
    "başlat",
    "baslat",
    "kapat",
    "tıkla",
    "tikla",
    "kaydır",
    "kaydir",
    "ara",
    "oluştur",
    "olustur",
    "sil",
    "indir",
    "yükle",
    "yukle",
    "صلح",
    "صلحي",
    "صلحلي",
    "عالج",
    "عالجي",
    "افحص",
    "افحصي",
    "تشخيص",
    "نظف",
    "نظفي",
    "نضف",
    "نضفي",
    "فرغ",
    "فرغي",
    "سرع",
    "سرعي",
    "حدث",
    "حدثي",
    "فعل",
    "فعلي",
    "عطل",
    "عطلي",
    "دير",
    "ديري",
    "تحكم",
    "تحكمي",
    "fix",
    "repair",
    "troubleshoot",
    "clean",
    "diagnose",
    "optimize",
)

_AGENT_TARGETS = (
    "word",
    "وورد",
    "ورد",
    "excel",
    "اكسيل",
    "إكسيل",
    "اكسل",
    "powerpoint",
    "باوربوينت",
    "بوربوينت",
    "برزنتيشن",
    "سلايد",
    "سلايدات",
    "شرائح",
    "عرض تقديمي",
    "presentation",
    "slides",
    "chrome",
    "كروم",
    "كورم",
    "edge",
    "إيدج",
    "ايدج",
    "google",
    "جوجل",
    "يوتيوب",
    "youtube",
    "امازون",
    "أمازون",
    "ويكيبيديا",
    "wikipedia",
    "powershell",
    "باورشيل",
    "باور شيل",
    "بور شيل",
    "terminal",
    "ترمينال",
    "cmd",
    "notepad",
    "نوتباد",
    "المفكرة",
    "calculator",
    "calculatrice",
    "calculadora",
    "taschenrechner",
    "hesap makinesi",
    "جوجل شيت",
    "google sheets",
    "google docs",
    "libreoffice",
    "photoshop",
    "فوتوشوب",
    "illustrator",
    "اليستريتور",
    "vscode",
    "paint",
    "الرسام",
    "تصميم",
    "بوستر",
    "اعلان",
    "إعلان",
    "لوجو",
    "شعار",
    "كفر",
    "ثامبنيل",
    "برنامج",
    "تطبيق",
    "تطبيقات",
    "لعبة",
    "رابط",
    "لينك",
    "موقع",
    "مواقع",
    "تبويب",
    "صفحة",
    "المتصفح",
    "سرش",
    "السيرش",
    "التحميلات",
    "التنزيلات",
    "downloads",
    "الديسكتوب",
    "ديسكتوب",
    "desktop",
    "bureau",
    "escritorio",
    "schreibtisch",
    "masaustu",
    "masaüstü",
    "الواتساب",
    "واتساب",
    "whatsapp",
    "تليجرام",
    "telegram",
    "spotify",
    "vlc",
    "discord",
    "الحاسبة",
    "الاعدادات",
    "settings",
    "paramètres",
    "configuración",
    "einstellungen",
    "ayarlar",
    "الجهاز",
    "الكمبيوتر",
    "الشاشة",
    "screen",
    "screenshot",
    "écran",
    "ecran",
    "pantalla",
    "bildschirm",
    "bildschirmfoto",
    "ekran",
    "سطح المكتب",
    "المجلد",
    "فولدر",
    "folder",
    "directory",
    "dossier",
    "carpeta",
    "ordner",
    "klasör",
    "klasor",
    "ملفات",
    "ملف",
    "file",
    "fichier",
    "archivo",
    "datei",
    "dosya",
    "مستند",
    "document",
    "documento",
    "dokument",
    "belge",
    "فونت",
    "تنسيق",
    "مصادر",
    "بحث عميق",
    "بحث كامل",
    "بحث شامل",
    "الموس",
    "الماوس",
    "mouse",
    "souris",
    "ratón",
    "raton",
    "maus",
    "fare",
    "كيبورد",
    "keyboard",
    "اختصار",
    "http://",
    "https://",
    "ويندوز",
    "windows",
    "مشكله",
    "مشكلة",
    "عطل",
    "بيهنج",
    "مهنج",
    "بطيء",
    "بطئ",
    "تهنيج",
    "تيمب",
    "temp",
    "سله",
    "واي فاي",
    "wifi",
    "شبكه",
    "شبكة",
    "dns",
    "طابعه",
    "printer",
    "ريجستري",
    "registry",
    "درايف",
    "drive",
    "سيستم",
    "system",
    "browser",
    "navigateur",
    "navegador",
    "tarayıcı",
    "window",
    "fenêtre",
    "ventana",
    "fenster",
    "pencere",
    "tab",
    "onglet",
    "pestaña",
    "sekme",
    "app",
    "application",
    "aplicación",
    "anwendung",
    "uygulama",
    "program",
    "programme",
    "programa",
    "programm",
    "pdf",
    "docx",
    "pptx",
    "xlsx",
    "تقرير",
    "ريبورت",
    "report",
    "شيت",
    "sheet",
    "spreadsheet",
    "فيديو",
    "video",
    "صوره",
    "صورة",
    "image",
    "picture",
    "artwork",
    "اختبار",
    "اختبارات",
    "تست",
    "test",
    "tests",
    "pytest",
    "vitest",
    "امر",
    "أمر",
    "command",
    "instabox",
    "انستابوكس",
)

_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
_AR_AGENT_VERBS = tuple(_normalize_ar(v) for v in _AGENT_VERBS if _ARABIC_CHAR_RE.search(v))
_LATIN_AGENT_VERB_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    + "|".join(re.escape(_normalize_ar(v)) for v in _AGENT_VERBS if not _ARABIC_CHAR_RE.search(v))
    + r")(?![A-Za-z0-9_])"
)
_AR_AGENT_TARGETS = tuple(
    _normalize_ar(t)
    for t in _AGENT_TARGETS
    if _ARABIC_CHAR_RE.search(t) or "://" in t or " " in t
)
_LATIN_AGENT_TARGET_RE = re.compile(
    r"(?:^|(?<![A-Za-z0-9_])|ال)(?:"
    + "|".join(
        re.escape(_normalize_ar(t))
        for t in _AGENT_TARGETS
        if not _ARABIC_CHAR_RE.search(t) and "://" not in t and " " not in t
    )
    + r")(?![A-Za-z0-9_])"
)
_MULTILINGUAL_INTERROGATIVE_RE = re.compile(
    r"^(?:hey\s+soony[,\s]+|soony[,\s]+)?(?:what(?:'s|\s+is|\s+are|\s+can|\s+do|\s+does|\s+did|\s+happens)?|"
    r"who(?:'s|\s+is|\s+are|\s+made|\s+created)?|when\s|where\s|why\s|how(?:\s+do|\s+does|\s+did|\s+to|\s+is|\s+are)?|"
    r"is\s|are\s|do\s|does\s|did\s|explain\s|tell\s+me\s|"
    r"qu['’]est[- ]ce|pourquoi\s|comment\s|qui\s+es|que\s+peux|"
    r"qué\s|que\s|quién\s|quien\s|cómo\s|como\s|por\s+qué|"
    r"was\s|wer\s|warum\s|wie\s|erklär|erklar|"
    r"neden\s|nasıl\s|nasil\s|kim\s|ne\s+yap|nedir\b)"
)
_ARABIC_INFO_QUESTION_RE = re.compile(
    r"^(?:يا سوني\s+|سوني\s+)?(?:يعني\s+ايه|ما\s+هو|ما\s+هي|ايه\s+هو|ايه\s+هي|ايه\s+معنى|"
    r"ليه|لماذا|امتى|متى|مين\s+هو|مين\s+هي|اشرح(?:لي)?|احكي(?:لي)?|كلمني\s+عن)\b"
)
_MULTILINGUAL_POLITE_PREFIX = (
    r"(?:(?:hey\s+soony|soony|يا سوني|سوني)[,\s]+)*"
    r"(?:(?:please|can you|could you|would you|will you|peux[- ]tu|pouvez[- ]vous|s['’]il te pla[îi]t|"
    r"por favor|puedes|puede|bitte|kannst du|k[öo]nnen sie|l[üu]tfen|ممكن|تقدري?|لو سمحتي?)\s+)*"
)
_MULTILINGUAL_DIRECT_CMD_RE = re.compile(
    rf"^{_MULTILINGUAL_POLITE_PREFIX}"
    r"(?:افتح|افتحي|شغل|شغلي|نزل|نزلي|حمل|حملي|ثبت|ثبتي|سطب|سطبي|نفذ|نفذي|"
    r"open|launch|close|download|install|delete|remove|"
    r"ouvre|ouvrir|lance|lancer|ferme|fermer|t[ée]l[ée]charge(?:r)?|installe(?:r)?|supprime(?:r)?|"
    r"abre|abrir|lanza(?:r)?|cierra|cerrar|descarga(?:r)?|instala(?:r)?|elimina(?:r)?|borra(?:r)?|"
    r"[öo]ffne(?:n)?|oeffne(?:n)?|starte(?:n)?|schlie(?:ß|ss)e(?:n)?|lade|installiere(?:n)?|l[öo]sche(?:n)?|"
    r"a[çc]|kapat|ba[şs]lat|baslat|indir|y[üu]kle|yukle|sil)\s+\S+"
)
_MULTILINGUAL_SEARCH_CMD_RE = re.compile(
    rf"^{_MULTILINGUAL_POLITE_PREFIX}"
    r"(?:search|cherche(?:r)?|recherche(?:r)?|busca(?:r)?|suche(?:n)?)\s+"
    r"(?!(?:your|my|the)\s+memory\b)\S+"
)
_MULTILINGUAL_UI_ACTION_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"move\s+(?:the\s+)?mouse|click(?:\s+(?:on|the))?\s+\S+|double\s+click|right\s+click|"
    r"scroll\s+(?:up|down|left|right)|take\s+(?:a\s+)?screenshot|screenshot|"
    r"d[ée]place(?:r)?\s+la\s+souris|bouge(?:r)?\s+la\s+souris|clique(?:r)?\s+sur\s+\S+|"
    r"fais\s+d[ée]filer|scrolle(?:r)?|capture\s+d['’]?[ée]cran|prends\s+une\s+capture|"
    r"mueve\s+el\s+(?:rat[óo]n|mouse)|haz\s+clic|haz\s+scroll|desplaza|"
    r"captura\s+de\s+pantalla|toma\s+una\s+captura|"
    r"bewege\s+die\s+maus|klicke?\s+auf\s+\S+|mach\s+einen\s+screenshot|bildschirmfoto|"
    r"fareyi\s+hareket|t[ıi]kla|a[şs]a[ğg][ıi]\s+kayd[ıi]r|yukar[ıi]\s+kayd[ıi]r|ekran\s+g[öo]r[üu]nt[üu]s[üu]"
    r")(?![A-Za-z0-9_])"
)
_TURKISH_SOV_CMD_RE = re.compile(
    r"^(?:(?:hey\s+soony|soony|l[üu]tfen)[,\s]+)*\S+(?:\s+\S+){0,4}\s+"
    r"(?:a[çc]|kapat|ba[şs]lat|baslat|indir|y[üu]kle|yukle|sil|ekran\s+g[öo]r[üu]nt[üu]s[üu]\s+al)\s*[!.]*$"
)
_CONTINUATION_CMD_RE = re.compile(
    r"(?:^|\s)(?:"
    r"(?:ت)?(?:كمل|كملي|كمليلي|كمللي|استكمل|استكملي|تابع|تابعي|واصل|واصلي|زود|زودي|زودلي|زوديلي|وسع|وسعي|وسعلي|وسعيلي|اضف|اضيفي|اضيف|ضيف|ضيفي|ضف|طول|طولي)"
    r"[^؟?]{0,55}"
    r"(?:علي(?:ه|ها)?\b|في\s+(?:البحث|الملف|المستند|التقرير)|(?:اخر|آخر)\s*(?:بحث|ملف|مستند|تقرير|واحد)|"
    r"(?:البحث|الملف|المستند|التقرير|الورقه|الدراسه)|(?:اللي فات|اللي عملناه|اللي عملتيه|اللي كتبتيه)|"
    r"\d{1,4}\s*(?:صفحه|صفحات|ورقه|ورقات|فصل|فصول)|فصول|فصل\s+جديد|صفحات\s+جديده|docx|pdf|md|txt)"
    r"|(?:البحث|الملف|المستند|التقرير)\s+(?:اللي فات|السابق|الاخير)[^؟?]{0,40}(?:كمل|كملي|استكمل|استكملي|زود|زودي|وسع|وسعي|ضيف|ضيفي|اضف|اضيفي)"
    r"|ملف\s+\S+[^؟?]{0,40}(?:زود|زودي|كمل|كملي|وسع|وسعي|اضف|اضيفي|ضيف|ضيفي)"
    r"|(?:continue|resume|extend|expand|append|keep\s+writing)\b[^?]{0,55}\b(?:last|previous|prior|existing|my|the)?\s*"
    r"(?:research|report|document|paper|file|chapter|chapters|section|sections|pages?|docx|pdf|md|txt)\b"
    r"|(?:add|append)\s+\d{1,4}\s+(?:more\s+)?(?:pages?|chapters?|sections?)\b"
    r")",
    flags=re.IGNORECASE,
)
_LONG_RESEARCH_CMD_RE = re.compile(
    r"(?:^|\s)(?:"
    r"(?:اعمل|اعملي|اعمليلي|اعمللي|اكتب|اكتبي|اكتبلي|جهز|جهزي|جهزلي|حضر|حضري|حضرلي|الف|الفي|الفلي|انشئ|انشئي|عايز|عايزه|محتاج|محتاجه|ابحث|ابحثي|دور|دوري|سوي|write|create|make|generate|author|prepare|research)"
    r"[^؟?]{0,65}"
    r"(?:\d{1,4}\s*(?:صفحه|صفحات|ورقه|ورقات|ورق|pages?|pp\.?|sheets?)|"
    r"(?:خمسين|ستين|سبعين|تمانين|ثمانين|تسعين|ميه|مائه|ميتين|تلت\s*ميه|ثلاث\s*مائه)\s*(?:صفحه|صفحات|ورقه|ورقات|ورق))"
    r"|(?:اعمل|اعملي|اعمليلي|اعمللي|اكتب|اكتبي|اكتبلي|جهز|جهزي|جهزلي|حضر|حضري|حضرلي|الف|الفي|انشئ|انشئي|عايز|عايزه|محتاج|محتاجه)\s+(?:لي\s+|لينا\s+|من\s+)?(?:بحث|دراسه|تقرير|ريبورت|مستند|كتاب|موسوعه)\b"
    r")",
    flags=re.IGNORECASE,
)


def _is_continuation_or_long_research(text: str) -> bool:
    low = _normalize_ar(text)
    if not low:
        return False
    return bool(_CONTINUATION_CMD_RE.search(low) or _LONG_RESEARCH_CMD_RE.search(low))


def is_camera_vision_query(text: str) -> bool:
    """Detects natural requests asking Soony to look through the webcam and describe/analyze what she sees."""
    low = _normalize_ar(text)
    if not low:
        return False
    if any(
        k in low
        for k in (
            "بص في الكاميرا",
            "بصي في الكاميرا",
            "شايف ايه في الكاميرا",
            "شايفه ايه في الكاميرا",
            "شوف الكاميرا",
            "شوفي الكاميرا",
            "افتح الكاميرا",
            "افتحي الكاميرا",
            "شغل الكاميرا",
            "شغلي الكاميرا",
            "صوريني",
            "خد صوره بالكاميرا",
            "التقط صوره بالكاميرا",
            "what do you see on camera",
            "look at camera",
            "check camera",
            "open camera",
            "what am i holding",
            "do you see me",
            "look at me",
            "شايفاني",
            "شايفني",
            "بص عليا",
            "بصي عليا",
            "انا لابس ايه",
            "ايه اللي في ايدي",
            "اللي في ايدي",
            "شكلي ايه",
        )
    ):
        return True
    if ("الكاميرا" in low or "كاميرا" in low or "webcam" in low or "cam" == low) and any(
        k in low for k in ("شايف", "بص", "شوف", "صور", "مين", "ايه ده", "قدامي", "افتح", "شغل")
    ):
        return True
    return False


_MIC_UNMUTE_PHRASES = (
    "افتحي المايك",
    "افتح المايك",
    "افتحي الميك",
    "افتح الميك",
    "افتحي الميكروفون",
    "افتح الميكروفون",
    "شغلي المايك",
    "شغل المايك",
    "شغلي الميك",
    "شغل الميك",
    "شغلي الميكروفون",
    "شغل الميكروفون",
    "فعلي المايك",
    "فعل المايك",
    "فكي كتم المايك",
    "فك كتم المايك",
    "الغي كتم المايك",
    "unmute mic",
    "unmute the mic",
    "unmute microphone",
    "unmute the microphone",
    "open mic",
    "open the mic",
    "open microphone",
    "open the microphone",
    "turn on mic",
    "turn on the mic",
    "turn on microphone",
    "enable mic",
    "enable microphone",
)

_MIC_MUTE_PHRASES = (
    "اقفلي المايك",
    "اقفل المايك",
    "قفلي المايك",
    "قفل المايك",
    "اقفلي الميك",
    "اقفل الميك",
    "اقفلي الميكروفون",
    "اقفل الميكروفون",
    "اكتمي المايك",
    "اكتم المايك",
    "اكتمي الميك",
    "اكتم الميك",
    "اكتمي الميكروفون",
    "اكتم الميكروفون",
    "كتم المايك",
    "كتم الميكروفون",
    "اطفي المايك",
    "اطفئ المايك",
    "عطلي المايك",
    "عطل المايك",
    "mute mic",
    "mute the mic",
    "mute microphone",
    "mute the microphone",
    "close mic",
    "close the mic",
    "close microphone",
    "turn off mic",
    "turn off the mic",
    "turn off microphone",
    "disable mic",
    "disable microphone",
)


def match_mic_control_command(text: str) -> str | None:
    """Detects local Soony microphone open/unmute or close/mute commands (<0.1ms, never triggers desktop CUA)."""
    if not text or not text.strip():
        return None
    norm = re.sub(r"[.,!?،؟!\"'()\[\]{}:;~\-]+", " ", _normalize_ar(text))
    clean = " ".join(norm.split())
    if not clean:
        return None
    if any(p in clean for p in _MIC_UNMUTE_PHRASES):
        return "unmute"
    if any(p in clean for p in _MIC_MUTE_PHRASES):
        return "mute"
    return None


def should_trigger_voice_agent(transcript: str) -> bool:
    """Detects natural Arabic and multilingual desktop control, browser research, app launch, or file/screenshot goals."""
    low = _normalize_ar(transcript)
    if not low:
        return False
    if is_app_quit_command(transcript):
        return False
    if is_stop_command(transcript):
        return False
    if match_mic_control_command(transcript) is not None:
        return False
    if is_self_introduction_request(transcript):
        return False
    if is_camera_vision_query(transcript):
        return False
    if any(
        q in low
        for q in (
            "تعرف تعمل ايه",
            "تقدري تعملي ايه",
            "انت بتعمل ايه",
            "بتعملي ايه",
            "سامعني",
            "سمعاني",
            "فين اللي",
            "ما عملتهوش ليه",
            "معملتهوش ليه",
            "ما عملتيش ليه",
            "نتكلم زي",
            "اتكلم معايا",
            "اتكلمي معايا",
            "افتح معايا موضوع",
            "شغل دماغك",
            "what can you do",
            "what do you do",
            "who are you",
            "who made you",
            "who created you",
            "how are you",
            "que peux-tu faire",
            "qui es-tu",
            "comment vas-tu",
            "qu'est-ce que",
            "qué puedes hacer",
            "que puedes hacer",
            "quién eres",
            "quien eres",
            "cómo te llamas",
            "como te llamas",
            "cómo estás",
            "como estas",
            "was kannst du",
            "wer bist du",
            "wie geht es",
            "ne yapabilirsin",
            "sen kimsin",
            "nasılsın",
            "nasilsin",
        )
    ):
        return False
    clean_q = re.sub(r"^[¡¿\s]+", "", low)
    if _MULTILINGUAL_INTERROGATIVE_RE.search(clean_q) or _ARABIC_INFO_QUESTION_RE.search(clean_q):
        return False
    if _is_continuation_or_long_research(low):
        return True
    if "نفذ على الجهاز" in low or "نفذي على الجهاز" in low or "تحكم في الجهاز" in low or "تحكم في الكمبيوتر" in low:
        return True
    if any(
        k in low
        for k in (
            "صلح",
            "صلحي",
            "صلحلي",
            "عالج",
            "عالجي",
            "مشكله في",
            "عندي مشكله",
            "عطل في",
            "تشخيص",
            "افحص الجهاز",
            "افحصي الجهاز",
            "نظف الجهاز",
            "نظفي الجهاز",
            "نضف الجهاز",
            "نضفي الجهاز",
            "سرع الجهاز",
            "سرعي الجهاز",
            "الجهاز بيهنج",
            "الكمبيوتر بيهنج",
            "النت فصل",
            "troubleshoot",
            "fix windows",
            "fix network",
            "fix wifi",
            "fix audio",
        )
    ):
        return True
    if any(
        k in low
        for k in (
            "بحث عميق",
            "بحث كامل",
            "بحث شامل",
            "تلت مصادر",
            "ثلاث مصادر",
            "كذا موقع",
            "مواقع كتير",
            "مواقع مختلفه",
            "دوري في المواقع",
            "دور في المواقع",
            "ابحثي في المواقع",
            "ابحث في المواقع",
            "نسق الملف",
            "نسقي الملف",
            "نسق الوورد",
            "نسقي الوورد",
            "تنسيق الوورد",
            "تنسيق الملف",
        )
    ):
        return True
    has_verb = any(v in low for v in _AR_AGENT_VERBS) or bool(_LATIN_AGENT_VERB_RE.search(low))
    has_target = any(t in low for t in _AR_AGENT_TARGETS) or bool(_LATIN_AGENT_TARGET_RE.search(low))
    if has_verb and has_target:
        return True
    # Direct open/launch/close/download/install/delete/search/UI desktop command patterns across languages
    if _MULTILINGUAL_DIRECT_CMD_RE.match(low) and not any(
        k in low for k in ("موضوع", "دماغك", "نقاش", "حوار", "discussion", "topic", "mind", "heart", "up to")
    ):
        return True
    if _MULTILINGUAL_SEARCH_CMD_RE.match(low):
        return True
    if _MULTILINGUAL_UI_ACTION_RE.search(low):
        return True
    if _TURKISH_SOV_CMD_RE.match(low):
        return True
    if re.search(
        r"\b(?:اعمل|اعملي|اعمليلي|اعمللي|اكتب|اكتبي|اكتبلي|جهز|جهزي|جهزلي|حضر|حضري|حضرلي|صمم|صممي|صمملي|ارسم|ارسمي|انشئ|انشئي|عايز|عايزه|محتاج|محتاجه)\s+(?:لي\s+|لينا\s+|من\s+)?(?:بحث|ملف|مستند|تقرير|ريبورت|عرض تقديمي|برزنتيشن|شيت|جدول|بوستر|اعلان|لوجو|شعار|صوره|صورة|فيديو|فوتوشوب|وورد|باوربوينت|بوربوينت|اكسل|اكسيل|سكريبت|script|report|sheet|video|image|pdf|docx|pptx|xlsx)\b",
        low,
    ):
        return True
    if any(k in low for k in ("صممي ", "صمملي")) and not any(
        k in low for k in ("كود", "داله", "بايثون", "قاعده بيانات", "خوارزميه", "api", "sql", "react")
    ):
        return True
    if any(k in low for k in ("عايزك تفتح", "عايزك تشغل", "عايزك تنظم", "عايزك ترتب", "عايزك تصمم بوستر", "عايزك تنزل", "عايزك تثبت", "عايزك تصلح", "عايزك تنظف", "محتاجك تفتح", "محتاجك ترتب", "محتاجك تنظم", "محتاجك تصلح", "اعمل تقرير", "اعملي تقرير", "شغل الاختبارات", "شغلي الاختبارات", "شغل التست", "run tests", "run pytest", "run command", "نفذ امر", "نفذي امر", "شغل امر", "شغلي امر", "حرك الماوس", "حركي الماوس", "حرك الموس", "حركي الموس", "دوس على", "دوسي على", "اضغط على", "اضغطي على", "كليك يمين", "كليك شمال", "سكرول", "امسحي ", "امسح ", "احذفي ", "احذف ", "انقلي ", "انقل ", "اعمل فولدر", "اعملي مجلد", "وطي الصوت", "علي الصوت", "ارفع الصوت", "خلي الصوت", "غير الخلفيه", "غيري الخلفيه", "move mouse", "click on", "scroll down", "scroll up")):
        return True
    if re.match(
        r"^(?:يا سوني\s+|سوني\s+)?(?:ممكن\s+|تقدري?\s+|لو سمحتي?\s+)?(?:اقفل|اقفلي|قفل|قفلي)\s+(?!نفسك|التطبيق|البرنامج)\S+",
        low,
    ):
        return True
    return False


class VoiceManager:
    """Coordinates mic capture, Wake-word, 'معاك يا حبي' cue, STT, LLM+Vision, TTS, continuous follow-up & barge-in."""

    SAMPLE_RATE = 16000
    BLOCK_SAMPLES = 960  # 60ms @ 16kHz (halves Python frame callbacks to ~16.6/s)

    def __init__(
        self,
        settings_mgr: SettingsManager,
        hub: EventHub,
        db: SoonyDB,
        router: LLMRouter,
        agent: ComputerUseAgent | None = None,
    ) -> None:
        self.settings_mgr = settings_mgr
        self.hub = hub
        self.db = db
        self.router = router
        self.agent = agent

        self.tts = TTSEngine(cache_dir=settings_mgr.data_dir / "cache", hub=hub)
        self.wake = LocalWakeWordDetector(models_dir=settings_mgr.data_dir / "models", hub=hub)
        self.custom_wake = OpenWakeWordDetector(models_dir=settings_mgr.data_dir / "models", hub=hub)
        self.vad = SileroVadONNX(hub=hub, sample_rate=self.SAMPLE_RATE)
        self.stt = STTEngine(hub=hub, local_model_provider=lambda: self.wake.model)
        self.device_tracker = DefaultAudioTracker(on_change=self._on_audio_devices_changed)

        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_all = threading.Event()
        self._cancel_turn = threading.Event()
        self._reopen_stream = threading.Event()
        self._in_turn = threading.Event()
        self._manual_wake_event = threading.Event()
        self._enroll_active = threading.Event()
        self._enroll_frames: list[np.ndarray] = []

        self._audio_thread: threading.Thread | None = None
        self._frame_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=120)
        self._active_voice_session_id: str | None = None
        self._voice_retry_prompted = False
        self._last_level_broadcast = 0.0
        self._last_emitted_level = 0.0
        self._barge_in_triggered = False
        self._noise_floor = 0.004
        self._last_cursor_points: list[tuple[int, int]] = []
        self._last_region_scale = 1.0
        self._agent_task_active = False
        self._post_task_wake_cooldown = 0.0
        self._false_wake_cooldown_until = 0.0
        self._wake_confirm_exec = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="SoonyWakeConfirm"
        )
        self._on_app_quit: Any | None = None
        self._on_user_activity: Any | None = None

    def _notify_user_activity(self, ttl_sec: float = 15.0) -> None:
        """Signals adaptive resource governor to enter active burst during voice wake/processing."""
        cb = getattr(self, "_on_user_activity", None)
        if callable(cb):
            try:
                cb()
                return
            except Exception as exc:
                _log.debug("User activity callback skipped: %s", exc)
        gov = getattr(self.hub, "_governor", None)
        burst = getattr(gov, "enter_active_burst", None)
        if callable(burst):
            try:
                burst(ttl_sec)
            except Exception as exc:
                _log.debug("Governor burst skipped: %s", exc)

    def _trigger_app_quit(self, reason: str) -> None:
        self.hub.log("system", "shutdown", reason)
        self.hub.broadcast("app_quit", {"reason": reason})
        if self._on_app_quit is not None:
            try:
                self._on_app_quit(reason)
            except Exception as exc:
                self.hub.log("error", "shutdown", f"تعذر تنفيذ إغلاق التطبيق: {exc}")

    def _is_agent_busy(self) -> bool:
        """True whenever CUA or background agent execution is active so mic/follow-ups stay locked."""
        return bool((self.agent is not None and self.agent.is_running) or self._agent_task_active)

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self.wake.load_if_available()
        self.custom_wake.load_if_available()
        self.device_tracker.start(interval_sec=20.0)

        # Warm cached Egyptian female wake cues asynchronously
        asyncio.run_coroutine_threadsafe(
            self.tts.warm_wake_cue(self.settings_mgr.current),
            loop,
        )

        self._stop_all.clear()
        self._audio_thread = threading.Thread(
            target=self._audio_worker, daemon=True, name="SoonyAudioWorker"
        )
        self._audio_thread.start()
        self.hub.set_phase("standby")

    def stop(self) -> None:
        self._stop_all.set()
        self._cancel_turn.set()
        self.tts.stop_speaking()
        self.device_tracker.stop()
        if self._audio_thread and self._audio_thread.is_alive():
            self._audio_thread.join(timeout=2.0)
        try:
            self._wake_confirm_exec.shutdown(wait=False, cancel_futures=True)
        except Exception as exc:
            _log.debug("Wake confirm executor shutdown warning: %s", exc)

    def trigger_manual_wake(self) -> None:
        """Called via hotkey (Ctrl+Shift+Space) or clicking the Orb."""
        if self._is_agent_busy():
            self.hub.log("system", "audio", "سوني شغالة دلوقتي على طلبك قدامك — اضغط إلغاء لو عايز توقفها.")
            self.hub.broadcast("toast", {"kind": "info", "text": "سوني بتنفذ طلبك دلوقتي — استنى تخلص أو اضغط إلغاء"})
            return
        if self.settings_mgr.current.mic_muted:
            self.hub.log("warn", "audio", "المايك مكتوم حالياً — افتح المايك أولاً أو اكتب سؤالك.")
            self.hub.broadcast("toast", {"kind": "warn", "text": "المايك مكتوم حالياً"})
            return
        if self._in_turn.is_set():
            # Pressing wake while speaking interrupts and listens immediately
            self._barge_in_triggered = True
            self.tts.stop_speaking()
            return
        self._notify_user_activity()
        self._manual_wake_event.set()

    def cancel_current_turn(self) -> None:
        self._cancel_turn.set()
        self._manual_wake_event.clear()
        self._agent_task_active = False
        self.tts.stop_speaking()
        if self.agent and self.agent.is_running:
            self.agent.cancel()
        self.hub.set_phase("standby", "تم الإلغاء")
        self.hub.log("system", "audio", "تم إيقاف الجلسة الصوتية الحالية")

    def _on_audio_devices_changed(self, state: AudioDevicesState) -> None:
        self.hub.log("system", "audio", f"تبديل أجهزة الصوت الافتراضية: {state.input_name} / {state.output_name}")
        self.hub.broadcast(
            "audio_devices",
            {"input_name": state.input_name, "output_name": state.output_name},
        )
        self._reopen_stream.set()

    def _compute_rms(self, frame: np.ndarray, gain: float) -> float:
        scaled = np.clip(frame * gain, -1.0, 1.0)
        return float(math.sqrt(float(np.mean(scaled * scaled)) + 1e-12))

    @staticmethod
    def _highpass_75hz(frame: np.ndarray, state: list[float]) -> np.ndarray:
        """Vectorized C-speed NumPy DC + <75Hz rumble removal (zero Python per-sample loop)."""
        flat = np.asarray(frame, dtype=np.float32).flatten()
        n = flat.size
        if n == 0:
            return flat
        flat = flat - float(np.mean(flat))
        if n < 32:
            return flat
        # Fast O(N) cumulative-sum moving average high-pass (~75Hz cutoff @ 16kHz)
        k = min(95, max(15, n // 5))
        half = k // 2
        padded = np.pad(flat, (half, k - 1 - half), mode="edge")
        csum = np.empty(padded.size + 1, dtype=np.float32)
        csum[0] = 0.0
        np.cumsum(padded, out=csum[1:])
        low = (csum[k:] - csum[:-k]) / float(k)
        return (flat - low).astype(np.float32)

    def _vad_prob_boosted(self, hp_frame: np.ndarray, mic_gain: float) -> float:
        """Runs Silero VAD on AGC-lifted audio so quiet/distant whispers get reliable speech probability."""
        if not self.vad.is_ready:
            return 0.0
        vad_boost = min(24.0, max(1.0, 0.16 / max(self._noise_floor * 3.0, 0.0022)))
        lifted = np.tanh(hp_frame * max(mic_gain, 1.0) * vad_boost).astype(np.float32)
        return self.vad.speech_prob(lifted)

    def _audio_callback(self, indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
        if self._stop_all.is_set():
            return
        mono = indata[:, 0].copy() if indata.ndim > 1 else indata.flatten().copy()
        if self._enroll_active.is_set():
            self._enroll_frames.append(mono)
            return
        try:
            self._frame_queue.put_nowait(mono)
        except queue.Full:
            try:
                self._frame_queue.get_nowait()
                self._frame_queue.put_nowait(mono)
            except Exception as exc:
                _log.debug("Audio ring drop failed: %s", exc)

    def enroll_wake_from_mic_sync(self, duration_sec: float = 1.7) -> dict[str, Any]:
        """Captures a brief sample from the live mic stream to personalize «سوني» wake detection."""
        self._enroll_frames = []
        self._enroll_active.set()
        try:
            time.sleep(max(0.8, min(3.0, duration_sec)))
        finally:
            self._enroll_active.clear()
        if not self._enroll_frames:
            return {"ok": False, "count": self.custom_wake.template_count, "message": "الميكروفون لم يرسل صوتاً — تأكد أن المايك مفتوح."}
        joined = np.concatenate(self._enroll_frames) * float(self.settings_mgr.current.mic_gain)
        return self.custom_wake.enroll_audio(joined, sample_rate=self.SAMPLE_RATE)

    def _drain_frames(self) -> None:
        while not self._frame_queue.empty():
            try:
                self._frame_queue.get_nowait()
            except queue.Empty:
                break

    def _audio_worker(self) -> None:
        if not _SD_AVAILABLE:
            self.hub.log("warn", "audio", "مكتبة الصوت غير متاحة على هذا النظام — تم تعطيل الميكروفون التلقائي")
            return
        while not self._stop_all.is_set():
            self._reopen_stream.clear()
            try:
                with sd.InputStream(
                    samplerate=self.SAMPLE_RATE,
                    blocksize=self.BLOCK_SAMPLES,
                    channels=1,
                    dtype="float32",
                    callback=self._audio_callback,
                ):
                    self.hub.log("system", "audio", f"تم فتح الميكروفون: {self.device_tracker.state.input_name}")
                    self._standby_loop()
            except Exception as exc:
                self.hub.log("warn", "audio", f"تعذر فتح الميكروفون ({exc}) — إعادة المحاولة خلال 3 ثوانٍ")
                if self._stop_all.wait(3.0):
                    break

    _CONFIRMED_WAKE_RE = re.compile(
        r"(?<!\w)(?:يا\s*سوني|سوني|ياسوني|hey\s+soony|soony|sooni|soonie|suni|sony)(?!\w)",
        flags=re.I,
    )

    def _run_whisper_wake_check_sync(self, clip_f32: np.ndarray, hit_lang: str, model_id: str) -> str:
        from faster_whisper import WhisperModel

        if self.stt._whisper_model is None or self.stt._whisper_model_name != model_id:
            self.stt._whisper_model = WhisperModel(
                model_id,
                device="cpu",
                compute_type="int8",
                download_root=self.stt._whisper_root(),
                local_files_only=True,
                cpu_threads=1,
            )
            self.stt._whisper_model_name = model_id
        self.stt._whisper_last_used = time.monotonic()
        lang_hint = "en" if hit_lang == "en" else "ar"
        segments, _ = self.stt._whisper_model.transcribe(
            clip_f32.astype(np.float32),
            language=lang_hint,
            vad_filter=False,
            beam_size=1,
            without_timestamps=True,
            max_new_tokens=12,
            condition_on_previous_text=False,
        )
        self.stt._whisper_last_used = time.monotonic()
        return " ".join(seg.text.strip() for seg in segments if getattr(seg, "text", "").strip()).strip()

    def _confirm_wake_utterance(self, clip_f32: np.ndarray, hit_lang: str, settings: Any) -> bool:
        """Fast <0.1ms NumPy speech-band & duration gate (0 CPU Whisper in normal mode); Whisper(1 thread) only in noisy_room_mode."""
        flat = np.asarray(clip_f32, dtype=np.float32).flatten()
        if flat.size < int(self.SAMPLE_RATE * 0.28):
            return False

        flat = flat - float(np.mean(flat))
        peak = float(np.max(np.abs(flat))) if flat.size else 0.0
        min_rms = max(0.005, self._noise_floor * 2.2)
        if peak < 0.014:
            return False

        # 1) Measure active spoken duration (>=0.28s) and energy (rejects half-words & clicks)
        frame_len = 320  # 20ms @ 16kHz
        n_frames = flat.size // frame_len
        if n_frames <= 0:
            return False
        framed = flat[: n_frames * frame_len].reshape(n_frames, frame_len)
        f_rms = np.sqrt(np.mean(framed * framed, axis=1) + 1e-12)
        active_mask = f_rms >= min_rms
        voiced_sec = float(np.sum(active_mask)) * (frame_len / float(self.SAMPLE_RATE))
        if voiced_sec < 0.28:
            return False
        active_audio = framed[active_mask].reshape(-1)
        active_rms = float(np.sqrt(float(np.mean(active_audio * active_audio)) + 1e-12))
        if active_rms < min_rms:
            return False

        # 2) Human speech band energy ratio (300-3400 Hz >= 0.42 rejects knocks, air blasts, fan hum)
        if _speech_band_energy_ratio(active_audio, self.SAMPLE_RATE) < 0.42:
            return False

        # 3) In normal room mode, accept immediately with 0 CPU Whisper overhead
        noisy_mode = bool(getattr(settings, "noisy_room_mode", False))
        if not noisy_mode:
            return True

        model_id = str(getattr(settings, "offline_stt_model", "base") or "base").strip()
        already_loaded = self.stt._whisper_model is not None
        if not already_loaded and not self.stt.is_whisper_ready(model_id):
            return True

        if peak < 0.7:
            flat = np.clip(flat * min(18.0, 0.7 / max(peak, 1e-4)), -1.0, 1.0)

        try:
            fut = self._wake_confirm_exec.submit(
                self._run_whisper_wake_check_sync, flat, hit_lang, model_id
            )
            transcript = fut.result(timeout=1.1)
        except concurrent.futures.TimeoutError:
            self.hub.log("system", "wake", "مهلة تأكيد النداء السريعة انتهت — قبول النداء فوراً")
            return True
        except Exception as exc:
            self.hub.log("system", "wake", f"تخطي تأكيد النداء وقبول فوري ({type(exc).__name__}: {exc})")
            return True

        norm = _normalize_ar(transcript)
        if norm and self._CONFIRMED_WAKE_RE.search(norm):
            return True
        self.hub.log("system", "wake", f"تجاهل صوت خلفي (ليس «سوني»): «{transcript[:60]}»")
        return False

    def _handle_wake_candidate(
        self, wake_ring: deque[np.ndarray], hit_lang: str, settings: Any
    ) -> bool:
        ring_clip = np.concatenate(list(wake_ring)) if wake_ring else np.empty(0, dtype=np.float32)
        self.vad.reset()
        self.wake.reset()
        self.custom_wake.reset()
        if not self._confirm_wake_utterance(ring_clip, hit_lang, settings):
            self._false_wake_cooldown_until = time.monotonic() + 0.35
            wake_ring.clear()
            return False
        wake_ring.clear()
        self._notify_user_activity()
        if self._is_agent_busy():
            # Gracefully interrupt active background agent when user explicitly calls "سوني"
            if self.agent and self.agent.is_running:
                self.agent.cancel()
            self._agent_task_active = False
            self.tts.stop_speaking()
            self.hub.log("system", "wake", "تمت مقاطعة المهمة الجارية بنداء «سوني» للاستماع لك فوراً")
        elif self.tts.is_speaking:
            self._barge_in_triggered = True
            self.tts.stop_speaking()
        self.hub.log("ai", "wake", "تم سماع كلمة التنبيه: سوني")
        self._safe_run_conversation_session(wake_lang=hit_lang)
        return True

    def _standby_loop(self) -> None:
        speech_hangover = 0
        was_active = False
        quiet_frames = 0
        warmup_frames = 0
        wake_env = 0.004
        hp_state = [0.0, 0.0]
        pre_roll: list[np.ndarray] = []
        wake_ring: deque[np.ndarray] = deque(maxlen=26)  # ~1.56s audio buffer @ 60ms/frame for wake confirmation
        while not self._stop_all.is_set() and not self._reopen_stream.is_set():
            settings = self.settings_mgr.current
            if self._manual_wake_event.is_set():
                self._manual_wake_event.clear()
                if self._is_agent_busy():
                    if self.agent and self.agent.is_running:
                        self.agent.cancel()
                    self._agent_task_active = False
                    self.tts.stop_speaking()
                self._safe_run_conversation_session()
                speech_hangover = 0
                was_active = False
                hp_state = [0.0, 0.0]
                pre_roll.clear()
                wake_ring.clear()
                continue

            try:
                frame = self._frame_queue.get(timeout=0.15)
            except queue.Empty:
                continue

            if (
                settings.mic_muted
                or time.monotonic() < max(self._post_task_wake_cooldown, self._false_wake_cooldown_until)
            ):
                if settings.mic_muted:
                    self._emit_mic_level(0.0)
                speech_hangover = 0
                was_active = False
                hp_state = [0.0, 0.0]
                pre_roll.clear()
                wake_ring.clear()
                self.wake.reset()
                self.custom_wake.reset()
                self.vad.reset()
                continue

            raw_dc_zero = frame - float(np.mean(frame))
            raw_rms = self._compute_rms(raw_dc_zero, settings.mic_gain)
            idle_thresh = max(0.0020, self._noise_floor * 2.2)
            above_idle_gate = was_active or speech_hangover > 0 or raw_rms > idle_thresh

            if not above_idle_gate:
                # Pure silence fast-path: skip _highpass_75hz, Silero VAD, Vosk, and mic_level broadcast
                warmup_frames += 1
                if warmup_frames <= 15:
                    self._noise_floor = 0.85 * self._noise_floor + 0.15 * min(raw_rms, 0.05)
                elif raw_rms > self._noise_floor:
                    capped = min(raw_rms, self._noise_floor * 2.0 + 0.0012)
                    self._noise_floor = 0.990 * self._noise_floor + 0.010 * capped
                else:
                    self._noise_floor = 0.86 * self._noise_floor + 0.14 * raw_rms
                self._noise_floor = max(0.00022, min(0.12, self._noise_floor))
                wake_ring.append(np.clip(raw_dc_zero * settings.mic_gain, -1.0, 1.0))
                pre_roll.append(raw_dc_zero)
                if len(pre_roll) > 8:  # ~480ms lookback @ 60ms/frame
                    pre_roll.pop(0)
                quiet_frames += 1
                if quiet_frames >= 125:  # reset periodic drift & unload idle Whisper every ~7.5s silence
                    quiet_frames = 0
                    self.wake.reset()
                    self.custom_wake.reset()
                    self.vad.reset()
                    self.stt.unload_idle_models(idle_sec=60.0)
                continue

            hp_frame = self._highpass_75hz(frame, hp_state)
            rms = self._compute_rms(hp_frame, settings.mic_gain)
            self._emit_mic_level(min(1.0, (rms * 14.0) ** 0.72))
            wake_ring.append(np.clip(hp_frame * settings.mic_gain, -1.0, 1.0))

            # Fast first-second warmup, then asymmetric tracking so distant speech isn't swallowed
            warmup_frames += 1
            if warmup_frames <= 15:
                self._noise_floor = 0.85 * self._noise_floor + 0.15 * min(rms, 0.05)
            elif rms > self._noise_floor:
                capped = min(rms, self._noise_floor * 2.0 + 0.0012)
                self._noise_floor = 0.990 * self._noise_floor + 0.010 * capped
            else:
                self._noise_floor = 0.86 * self._noise_floor + 0.14 * rms
            self._noise_floor = max(0.00022, min(0.12, self._noise_floor))

            if settings.wake_mode in {"both", "voice"} and (self.wake.is_ready or self.custom_wake.is_ready):
                sens = max(0.15, min(0.98, settings.wake_sensitivity))
                gate_mult = (1.24 if settings.noisy_room_mode else 1.02) * (1.20 - sens * 0.24)
                speech_gate = max(0.00035, self._noise_floor * gate_mult)

                def _to_vosk_pcm(raw_f: np.ndarray, env: float) -> bytes:
                    agc = min(42.0, max(1.0, 0.18 / max(env, self._noise_floor * 1.8, 0.0018)))
                    boosted = (
                        np.tanh(raw_f * settings.mic_gain * agc)
                        if getattr(settings, "auto_gain_control", True)
                        else np.clip(raw_f * settings.mic_gain, -1.0, 1.0)
                    )
                    pcm16 = (np.clip(boosted, -1.0, 1.0) * 32767.0).astype(np.int16)
                    return pcm16.tobytes()

                def _wake_hit(pcm_b: bytes) -> str | None:
                    if self.wake.is_ready and self.wake.feed_int16(pcm_b, settings.wake_variants):
                        return self.wake.last_wake_language
                    if self.custom_wake.is_ready and self.custom_wake.feed_int16(
                        pcm_b, settings.wake_variants, sensitivity=sens
                    ):
                        return "ar"
                    return None

                vad_prob = self._vad_prob_boosted(hp_frame, settings.mic_gain)
                voiced = (
                    (vad_prob >= 0.30)
                    or (rms > max(speech_gate * 4.0, 0.005) and vad_prob >= 0.15)
                    if self.vad.is_ready
                    else (rms > speech_gate * 1.5)
                )

                if voiced:
                    alpha_env = 0.28 if rms > wake_env else 0.08
                    wake_env = (1.0 - alpha_env) * wake_env + alpha_env * max(rms, speech_gate)
                    if not was_active and pre_roll:
                        for pr_f in pre_roll:
                            hit_lang = _wake_hit(_to_vosk_pcm(pr_f, wake_env))
                            if hit_lang is not None:
                                speech_hangover = 0
                                was_active = False
                                pre_roll.clear()
                                self._handle_wake_candidate(wake_ring, hit_lang, settings)
                                break
                        else:
                            pre_roll.clear()
                    speech_hangover = 6  # ~360ms tail @ 60ms/frame captures trailing syllables with zero idle waste
                    was_active = True
                    quiet_frames = 0
                else:
                    pre_roll.append(hp_frame)
                    if len(pre_roll) > 8:  # ~480ms lookback @ 60ms/frame preserves initial "سو..."
                        pre_roll.pop(0)
                    quiet_frames += 1

                if speech_hangover > 0:
                    speech_hangover -= 1
                    hit_lang = _wake_hit(_to_vosk_pcm(hp_frame, wake_env))
                    if hit_lang is not None:
                        speech_hangover = 0
                        was_active = False
                        pre_roll.clear()
                        self._handle_wake_candidate(wake_ring, hit_lang, settings)
                elif was_active:
                    was_active = False
                    self.vad.reset()
                    self.custom_wake.reset()
                    if self.wake.is_ready and self.wake.flush_and_reset(settings.wake_variants):
                        pre_roll.clear()
                        self._handle_wake_candidate(wake_ring, self.wake.last_wake_language, settings)
                elif quiet_frames >= 125:  # reset periodic drift every ~7.5s silence
                    quiet_frames = 0
                    self.wake.reset()
                    self.custom_wake.reset()
                    self.vad.reset()
                    self.stt.unload_idle_models(idle_sec=60.0)

    def _safe_run_conversation_session(self, wake_lang: str = "ar") -> None:
        try:
            self._run_conversation_session(wake_lang=wake_lang)
        except Exception as exc:
            self.hub.log("warn", "audio", f"تعذر إكمال جلسة المحادثة الصوتية: {exc}")
        finally:
            self._drain_frames()
            self.wake.reset()
            self.custom_wake.reset()

    def _emit_mic_level(self, level: float) -> None:
        now = time.monotonic()
        active = self._in_turn.is_set()
        min_interval = 0.14 if active else 0.85
        if now - self._last_level_broadcast < min_interval:
            return
        rounded = round(level, 2)
        if not active and abs(rounded - self._last_emitted_level) < 0.05 and not (
            rounded == 0.0 and self._last_emitted_level > 0.0
        ):
            return
        self._last_level_broadcast = now
        self._last_emitted_level = rounded
        self.hub.broadcast("mic_level", {"level": rounded})

    def _speak_followup_sync(self, text: str, settings: Any) -> bool:
        if self._loop is None:
            return False

        async def _run() -> bool:
            self._barge_in_triggered = False
            barge_task = asyncio.create_task(self._watch_barge_in()) if settings.barge_in_enabled else None
            try:
                await self.tts.speak(text, settings)
                return self._barge_in_triggered
            finally:
                if barge_task and not barge_task.done():
                    barge_task.cancel()
                    try:
                        await barge_task
                    except asyncio.CancelledError:
                        pass

        try:
            return asyncio.run_coroutine_threadsafe(_run(), self._loop).result(timeout=20.0)
        except Exception as exc:
            self.hub.log("warn", "audio", f"تعذر متابعة الصوت: {exc}")
            return False

    def _run_conversation_session(self, wake_lang: str = "ar") -> None:
        """Runs initial wake turn + 30s follow-up loop with polite check-in before standby."""
        self._in_turn.set()
        self._cancel_turn.clear()
        self._voice_retry_prompted = False  # one-shot "please repeat" prompt fires at most once per wake session
        is_first_turn = True
        asked_followup = False

        try:
            while not self._stop_all.is_set() and not self._cancel_turn.is_set():
                if self._is_agent_busy():
                    break
                settings = self.settings_mgr.current
                if settings.mic_muted:
                    break

                if is_first_turn:
                    if self._cancel_turn.is_set() or self._stop_all.is_set() or self._is_agent_busy():
                        break
                    chosen_cue = self.tts.pick_wake_cue(
                        getattr(settings, "wake_cue_variants", None),
                        settings.wake_cue_text,
                        lang=wake_lang,
                    )
                    self.hub.set_phase("listening", chosen_cue)
                    try:
                        self.tts.play_wake_cue_sync(
                            tts_volume=settings.tts_volume,
                            cue_text=chosen_cue,
                            lang=wake_lang,
                        )
                    except Exception as exc:
                        self.hub.log("warn", "audio", f"تعذر تشغيل نغمة النداء: {exc}")
                    self._drain_frames()
                    start_wait = 8.5
                else:
                    self.hub.set_phase("listening", "في انتظار طلبك...")
                    start_wait = min(10.0, float(max(6, min(14, getattr(settings, "continuous_window_sec", 10)))))

                if self._cancel_turn.is_set() or self._stop_all.is_set() or self._is_agent_busy():
                    break

                pause_grace_sec = _resolve_speech_pause_grace_sec(settings)
                audio_clip = self._record_utterance(
                    start_timeout_sec=start_wait,
                    silence_tail_sec=pause_grace_sec,
                    max_record_sec=24.0,
                )
                was_first = is_first_turn
                is_first_turn = False

                if audio_clip is None or self._cancel_turn.is_set() or self._is_agent_busy():
                    if self._cancel_turn.is_set() or self._is_agent_busy():
                        break
                    if was_first:
                        self.hub.log(
                            "warn",
                            "audio",
                            "مسمعتش صوتك بوضوح بعد النداء — قرّب من المايك أو اضغط على الكرة وجرّب تاني",
                        )
                        self.hub.broadcast(
                            "toast",
                            {"kind": "warn", "text": "مسمعتش صوتك — قرّب من المايك أو زوّد Mic Gain"},
                        )
                    # Exit follow-up quietly instead of looping/talking on room background noise
                    break

                asked_followup = False
                try:
                    should_continue = self._process_voice_turn_sync(audio_clip, is_retry_hint=was_first)
                except Exception as exc:
                    self.hub.log("error", "audio", f"تعذر إكمال الرد الصوتي: {exc}")
                    break
                if not should_continue or self._cancel_turn.is_set() or self._is_agent_busy():
                    break
        finally:
            self._in_turn.clear()
            self._cancel_turn.clear()
            if not self._stop_all.is_set() and not self._is_agent_busy():
                self.hub.set_phase("standby")

    def _record_utterance(
        self,
        start_timeout_sec: float,
        silence_tail_sec: float,
        max_record_sec: float,
    ) -> np.ndarray | None:
        settings = self.settings_mgr.current
        base_floor = max(0.0008, self._noise_floor)
        mult = 1.65 if settings.noisy_room_mode else 1.35
        speech_thresh = max(0.0080, min(0.20, base_floor * (mult * 2.15)))
        sustain_thresh = max(0.0040, speech_thresh * 0.56)
        started_speaking = False
        voiced_streak = 0
        active_speech_frames = 0
        silence_frames = 0
        speech_loop_frames = 0
        pause_hint_shown = False
        frame_dur = float(self.BLOCK_SAMPLES) / float(self.SAMPLE_RATE)
        self.vad.reset()
        hp_state = [0.0, 0.0]
        pre_buffer: list[np.ndarray] = []
        recorded: list[np.ndarray] = []

        t_start = time.monotonic()
        t_speech_start = t_start
        last_speech_at = t_start
        self._last_cursor_points = []
        frame_idx = 0

        while not self._stop_all.is_set() and not self._cancel_turn.is_set():
            if self.settings_mgr.current.mic_muted:
                return None

            now = time.monotonic()
            if not started_speaking and (now - t_start) > start_timeout_sec:
                return None
            if started_speaking:
                silence_elapsed = max(now - last_speech_at, silence_frames * frame_dur)
                if silence_elapsed > silence_tail_sec:
                    break
                if (
                    not pause_hint_shown
                    and silence_tail_sec >= 0.8
                    and silence_elapsed > 0.45
                ):
                    pause_hint_shown = True
                    self.hub.set_phase("listening", "مستنيك لو هتكمل كلام...")
                speech_elapsed = max(now - t_speech_start, speech_loop_frames * frame_dur)
                if speech_elapsed > max_record_sec:
                    break

            try:
                frame = self._frame_queue.get(timeout=0.05)
            except queue.Empty:
                continue

            frame_idx += 1
            if frame_idx % 2 == 0 and len(self._last_cursor_points) < 60:
                pt = get_cursor_coords()
                if pt is not None:
                    self._last_cursor_points.append(pt)

            gain = self.settings_mgr.current.mic_gain
            hp_frame = self._highpass_75hz(frame, hp_state)
            rms = self._compute_rms(hp_frame, gain)
            vad_prob = self._vad_prob_boosted(hp_frame, gain)
            self._emit_mic_level(min(1.0, (rms * 14.0) ** 0.72))
            scaled = np.clip(hp_frame * gain, -1.0, 1.0)

            if not started_speaking:
                # Slowly keep noise floor fresh even while waiting for user to speak
                if rms < speech_thresh * 0.85 and (not self.vad.is_ready or vad_prob < 0.22):
                    self._noise_floor = 0.96 * self._noise_floor + 0.04 * rms
                    base_floor = max(0.0008, self._noise_floor)
                    speech_thresh = max(0.0080, min(0.20, base_floor * (mult * 2.15)))
                    sustain_thresh = max(0.0040, speech_thresh * 0.56)
                pre_buffer.append(scaled)
                if len(pre_buffer) > 10:  # ~600ms lookback @ 60ms/frame captures initial consonants cleanly
                    pre_buffer.pop(0)
                start_hit = (
                    (rms >= speech_thresh and (not self.vad.is_ready or vad_prob >= 0.30))
                    or (self.vad.is_ready and vad_prob >= 0.52 and rms >= max(sustain_thresh, 0.0055))
                )
                if start_hit:
                    voiced_streak += 1
                    if voiced_streak >= 2:  # require >=120ms genuine speech @ 60ms/frame (filters clicks/taps/fan hum)
                        started_speaking = True
                        active_speech_frames = voiced_streak
                        t_speech_start = now
                        recorded.extend(pre_buffer)
                        last_speech_at = now
                        silence_frames = 0
                        speech_loop_frames = 0
                else:
                    voiced_streak = 0
            else:
                recorded.append(scaled)
                speech_loop_frames += 1
                is_sustain = rms >= sustain_thresh or (
                    self.vad.is_ready and vad_prob >= 0.28 and rms >= sustain_thresh * 0.55
                )
                if is_sustain:
                    active_speech_frames += 1
                    last_speech_at = now
                    silence_frames = 0
                    if pause_hint_shown:
                        pause_hint_shown = False
                        self.hub.set_phase("listening", "في انتظار طلبك...")
                else:
                    silence_frames += 1
                    silence_elapsed = max(now - last_speech_at, silence_frames * frame_dur)
                    if (
                        not pause_hint_shown
                        and silence_tail_sec >= 0.8
                        and silence_elapsed > 0.45
                    ):
                        pause_hint_shown = True
                        self.hub.set_phase("listening", "مستنيك لو هتكمل كلام...")

        if not recorded:
            return None

        joined = np.concatenate(recorded)
        if joined.size < int(self.SAMPLE_RATE * 0.40):
            return None
        if float(np.max(np.abs(joined))) < 0.015:
            return None
        if self.vad.is_ready and active_speech_frames < 3:
            return None
        raw_rms_clip = float(np.sqrt(float(np.mean(joined * joined)) + 1e-12))
        if raw_rms_clip < max(0.0035, base_floor * 1.15):
            return None

        return joined

    def _process_voice_turn_sync(self, audio_clip: np.ndarray, *, is_retry_hint: bool = False) -> bool:
        if self._loop is None:
            return False
        fut = asyncio.run_coroutine_threadsafe(
            self._process_voice_turn_async(audio_clip, is_retry_hint=is_retry_hint),
            self._loop,
        )
        return fut.result(timeout=70.0)

    async def _process_voice_turn_async(self, audio_clip: np.ndarray, *, is_retry_hint: bool = False) -> bool:
        settings = self.settings_mgr.current
        if self._cancel_turn.is_set():
            return False
        self._notify_user_activity()

        # Strict pre-API human speech gate (pre-AGC): rejects fan/noise/clicks silently with 0 LLM/STT hallucinations
        raw_flat = np.asarray(audio_clip, dtype=np.float32).flatten()
        if raw_flat.size < int(self.SAMPLE_RATE * 0.28):
            if not self._is_agent_busy():
                self.hub.set_phase("standby")
            return False
        raw_flat = raw_flat - float(np.mean(raw_flat))
        frame_len = 320  # 20ms @ 16kHz
        n_f = raw_flat.size // frame_len
        min_clip_rms = max(0.007, self._noise_floor * 2.1)
        voiced_sec = 0.0
        clip_rms = 0.0
        band_ratio = 0.0
        if n_f > 0:
            framed = raw_flat[: n_f * frame_len].reshape(n_f, frame_len)
            f_rms = np.sqrt(np.mean(framed * framed, axis=1) + 1e-12)
            active_mask = f_rms >= max(0.0045, self._noise_floor * 1.8)
            voiced_sec = float(np.sum(active_mask)) * (frame_len / float(self.SAMPLE_RATE))
            if np.any(active_mask):
                active_audio = framed[active_mask].reshape(-1)
                clip_rms = float(np.sqrt(float(np.mean(active_audio * active_audio)) + 1e-12))
                band_ratio = _speech_band_energy_ratio(active_audio, self.SAMPLE_RATE)
            else:
                clip_rms = float(np.sqrt(float(np.mean(raw_flat * raw_flat)) + 1e-12))
                band_ratio = _speech_band_energy_ratio(raw_flat, self.SAMPLE_RATE)
        if voiced_sec < 0.28 or clip_rms < min_clip_rms or band_ratio < 0.38 or self._cancel_turn.is_set():
            if not self._is_agent_busy():
                self.hub.set_phase("standby")
            return False

        cleaned_audio, has_speech = preprocess_speech_audio(
            audio_clip,
            sample_rate=self.SAMPLE_RATE,
            noisy_room=bool(settings.noisy_room_mode),
        )
        wake_lang = getattr(self.wake, "last_wake_language", "ar") or "ar"
        if not has_speech or self._cancel_turn.is_set():
            if not self._is_agent_busy():
                self.hub.set_phase("standby")
            return False

        self.hub.set_phase("thinking", _localized_voice_msg(wake_lang, "thinking"))

        wav_bytes = float32_to_wav_bytes(cleaned_audio, sample_rate=self.SAMPLE_RATE)

        # Capture screen concurrently with a hard 0.45s ceiling so thinking latency stays <5s
        def _cap_screen():
            priv = check_screen_privacy(settings)
            if priv.allowed:
                return priv, capture_active_screen(
                    active_process=priv.active_process,
                    window_title=priv.window_title,
                )
            return priv, None

        privacy_task = asyncio.create_task(asyncio.to_thread(_cap_screen))
        existing_sid = self._active_voice_session_id
        pre_history = [] if (settings.incognito or not existing_sid) else self.db.get_messages(existing_sid, limit=8)
        memories = [] if settings.incognito else self.db.list_memories(limit=12)

        try:
            privacy, snapshot = await asyncio.wait_for(asyncio.shield(privacy_task), timeout=0.45)
        except asyncio.TimeoutError:
            privacy = check_screen_privacy(settings)
            snapshot = None
        if self._cancel_turn.is_set():
            return False
        if snapshot is None and not settings.incognito and not settings.screen_awareness:
            try:
                priv_retry = check_screen_privacy(settings, force_screen=True)
                if priv_retry.allowed:
                    snapshot = await asyncio.wait_for(
                        asyncio.to_thread(
                            capture_active_screen,
                            active_process=priv_retry.active_process,
                            window_title=priv_retry.window_title,
                        ),
                        timeout=0.45,
                    )
            except (TypeError, asyncio.TimeoutError):
                pass
        if not privacy.allowed and settings.screen_awareness and "حماية الخصوصية" in privacy.reason:
            self.hub.log("warn", "privacy", privacy.reason)
            self.hub.broadcast("privacy_notice", {"reason": privacy.reason})

        # Ultra-fast 1-Call path (Audio + Screen + Egyptian Reply in ~1.2s)
        one_call_res = None
        one_call_reply = None
        transcript = ""
        if settings.gemini_api_key.strip() and settings.speed_mode != "deep":
            # Omit screen attachment on low-clarity voice clips (<0.015 RMS) so Gemini never invents questions from the screen
            one_call_screen = snapshot if clip_rms >= 0.015 else None
            one_call_res = await self.router.generate_from_voice_clip(
                wav_bytes=wav_bytes,
                settings=settings,
                history=pre_history,
                screen=one_call_screen,
                memories=memories,
            )
            if one_call_res is not None:
                transcript, one_call_reply = one_call_res
                if one_call_reply is not None and (
                    not (one_call_reply.text or "").strip()
                    or "[SILENT]" in (one_call_reply.text or "").upper()
                    or _is_uncomprehended_voice_reply(one_call_reply.text, transcript)
                ):
                    # Model reported silence/unintelligible audio — discard any guessed transcript
                    transcript = ""
                    one_call_reply = None

        if one_call_res is None:
            transcript = await self.stt.transcribe(audio_clip, settings, sample_rate=self.SAMPLE_RATE)

        if self._cancel_turn.is_set():
            if not self._is_agent_busy():
                self.hub.set_phase("standby")
            del cleaned_audio, wav_bytes, snapshot
            return False
        if not is_valid_spoken_transcript(transcript):
            # Never forward noise hallucinations or guesses to the LLM; offer one polite retry or exit quietly.
            one_call_reply = None
            if (
                is_retry_hint
                and has_speech
                and clip_rms >= 0.0055
                and not self._voice_retry_prompted
                and not self._cancel_turn.is_set()
            ):
                self._voice_retry_prompted = True
                retry_lang = (
                    detect_speech_language(transcript)
                    if (transcript or "").strip()
                    else (getattr(self.wake, "last_wake_language", "ar") or "ar")
                )
                retry_line = _localized_voice_msg(retry_lang, "retry")
                if not self._cancel_turn.is_set():
                    try:
                        if not settings.incognito:
                            sid = self._active_voice_session_id
                            if not sid:
                                default_session_getter = getattr(self.db, "get_or_create_default_session", None)
                                if callable(default_session_getter):
                                    sid = default_session_getter()["id"]
                                else:
                                    sid = self.db.create_session(title="محادثة صوتية")["id"]
                            a_msg = self.db.add_message(
                                session_id=sid,
                                role="assistant",
                                content=retry_line,
                                provider="soony-system",
                                model_used="voice-retry",
                                speed_tier="fast",
                                latency_ms=1.0,
                                has_screen=False,
                            )
                            self.hub.broadcast("chat_message", a_msg)
                        else:
                            self.hub.broadcast(
                                "chat_message",
                                {
                                    "id": f"voice-retry-{int(time.time() * 1000)}",
                                    "session_id": self._active_voice_session_id or "incognito-session",
                                    "role": "assistant",
                                    "content": retry_line,
                                    "provider": "soony-system",
                                    "model_used": "voice-retry",
                                    "speed_tier": "fast",
                                    "latency_ms": 1.0,
                                    "has_screen": False,
                                },
                            )
                    except Exception as exc:
                        self.hub.log("warn", "audio", f"تعذر حفظ رسالة إعادة المحاولة الصوتية: {exc}")
                if getattr(settings, "voice_reply_enabled", False) and not self._cancel_turn.is_set():
                    try:
                        self.hub.set_phase("speaking", retry_line[:60])
                        await self.tts.speak(retry_line, settings)
                    except Exception as exc:
                        self.hub.log("warn", "audio", f"تعذر نطق رسالة إعادة المحاولة الصوتية: {exc}")
                    finally:
                        self._drain_frames()
                if not self._is_agent_busy():
                    self.hub.set_phase("listening", _localized_voice_msg(retry_lang, "listen_again"))
                del cleaned_audio, wav_bytes, snapshot
                return True
            if is_retry_hint and not self._voice_retry_prompted:
                toast_msg = _localized_voice_msg(wake_lang, "retry_toast")
                self.hub.log("warn", "stt", toast_msg)
                self.hub.broadcast("toast", {"kind": "warn", "text": toast_msg})
            if not self._is_agent_busy():
                self.hub.set_phase("standby")
            del cleaned_audio, wav_bytes, snapshot
            return False

        turn_lang = detect_speech_language(transcript)
        self.hub.log("ai", "stt", f"أنت قلت: «{transcript}»")
        if is_app_quit_command(transcript):
            if self.agent and self.agent.is_running:
                self.agent.cancel()
            farewell = _localized_voice_msg(turn_lang, "app_quit", user_name=settings.user_name)
            spoken_farewell = _localized_voice_msg(turn_lang, "app_quit_spoken")
            if not settings.incognito:
                try:
                    sid = self._active_voice_session_id or self.db.get_or_create_default_session()["id"]
                    u_msg = self.db.add_message(session_id=sid, role="user", content=transcript, has_screen=False)
                    self.hub.broadcast("chat_message", u_msg)
                    a_msg = self.db.add_message(
                        session_id=sid,
                        role="assistant",
                        content=farewell,
                        provider="soony-system",
                        model_used="app-quit",
                        speed_tier="fast",
                        latency_ms=1.0,
                        has_screen=False,
                    )
                    self.hub.broadcast("chat_message", a_msg)
                except Exception as exc:
                    self.hub.log("warn", "audio", f"تعذر حفظ رسالة إغلاق التطبيق: {exc}")
            if getattr(settings, "voice_reply_enabled", False):
                try:
                    self.hub.set_phase("speaking", spoken_farewell)
                    await self.tts.speak(spoken_farewell, settings)
                except Exception as exc:
                    self.hub.log("warn", "audio", f"تعذر نطق رسالة الوداع: {exc}")
            self._trigger_app_quit(f"أمر صوتي بإغلاق التطبيق بالكامل: {transcript}")
            return False
        if is_stop_command(transcript):
            if self.agent and self.agent.is_running:
                self.agent.cancel()
            self.tts.stop_speaking()
            self.hub.log("system", "audio", "تم إنهاء المحادثة الصوتية بطلبك")
            return False

        if hasattr(self.db, "touch_admin_order_activity"):
            self.db.touch_admin_order_activity()

        if not self._active_voice_session_id and not settings.incognito:
            sess = self.db.create_session(title=transcript[:42] or "محادثة صوتية")
            self._active_voice_session_id = sess["id"]

        session_id = self._active_voice_session_id or "incognito-session"
        history = [] if settings.incognito else self.db.get_messages(session_id, limit=12)

        low_t = _normalize_ar(transcript)
        if any(k in low_t for k in ("كبرها", "كبر التحديد", "expand", "وسع")):
            self._last_region_scale = min(2.0, round(self._last_region_scale * 1.35, 2))
        elif any(k in low_t for k in ("صغرها", "صغر التحديد", "smaller", "make it smaller")):
            self._last_region_scale = max(0.65, round(self._last_region_scale * 0.75, 2))
        else:
            self._last_region_scale = 1.0

        is_cursor_ref = any(
            k in low_t
            for k in (
                "ترجم ده",
                "ترجمي ده",
                "يعني ايه ده",
                "ايه ده",
                "اشرح ده",
                "اشرحي ده",
                "what is this",
                "translate this",
                "here",
                "هنا",
                "كبرها",
                "صغرها",
                "expand",
                "smaller",
            )
        )
        if is_cursor_ref and privacy.allowed:
            pts = list(self._last_cursor_points)
            swept = False
            if len(pts) >= 3:
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                swept = (max(xs) - min(xs) > 85) or (max(ys) - min(ys) > 70)
            cursor_snap = (
                capture_swept_region(
                    pts,
                    active_process=privacy.active_process,
                    window_title=privacy.window_title,
                    scale_factor=self._last_region_scale,
                )
                if swept
                else capture_cursor_focus(
                    active_process=privacy.active_process,
                    window_title=privacy.window_title,
                    scale_factor=self._last_region_scale,
                )
            )
            if cursor_snap is not None:
                snapshot = cursor_snap
                one_call_reply = None
                self.hub.log(
                    "ai",
                    "vision",
                    f"تم التقاط منطقة {'السحب بالماوس' if swept else 'مؤشر الماوس'} ({cursor_snap.width}x{cursor_snap.height})",
                )

        if not settings.incognito:
            user_msg = self.db.add_message(
                session_id=session_id,
                role="user",
                content=transcript,
                has_screen=snapshot is not None,
            )
            self.hub.broadcast("chat_message", user_msg)

            mem_fact = extract_explicit_memory_from_prompt(transcript)
            if mem_fact and settings.auto_memory_extraction:
                self.db.add_memory(content=mem_fact, tier="core", category="explicit")
                self.hub.log("ai", "memory", f"تم حفظ معلومة في الذاكرة: {mem_fact}")

        camera_image_bytes: bytes | None = None
        if is_camera_vision_query(transcript):
            if settings.incognito:
                reply_text = _localized_voice_msg(turn_lang, "camera_incognito")
                provider, model_used, speed_tier, latency_ms = "privacy-guard", "incognito", "fast", 2.0
            else:
                cam_snap = await asyncio.to_thread(capture_webcam_frame)
                if cam_snap is None:
                    reply_text = _localized_voice_msg(turn_lang, "camera_unavailable")
                    provider, model_used, speed_tier, latency_ms = "camera", "none", "fast", 5.0
                else:
                    camera_image_bytes = cam_snap.jpeg_bytes
                    self.hub.log("ai", "camera", f"التقطت لقطة حية من الكاميرا ({cam_snap.device_name})")
                    cam_prompt_prefix = (
                        f"[صورة مرفقة الآن من كاميرا الويب {cam_snap.device_name}]"
                        if turn_lang == "ar"
                        else f"[Live webcam photo attached from {cam_snap.device_name}]"
                    )
                    reply = await self.router.generate(
                        prompt=f"{cam_prompt_prefix} {transcript}",
                        settings=settings,
                        history=history,
                        screen=None,
                        is_voice=True,
                        memories=memories,
                        extra_image_bytes=camera_image_bytes,
                        extra_image_mime="image/jpeg",
                    )
                    reply_text = reply.text
                    provider, model_used, speed_tier, latency_ms = (
                        reply.provider,
                        reply.model_used,
                        reply.speed_tier,
                        reply.latency_ms,
                    )
        else:
            direct = await self.dispatch_direct_intent(transcript, settings, session_id=session_id)
            if direct is not None:
                reply_text, provider, model_used, speed_tier, latency_ms = direct
            elif any(
                k in low_t
                for k in (
                    "حقيقي",
                    "هل ده صح",
                    "ابحثي",
                    "ابحث عن",
                    "ابحث في النت",
                    "دوري في النت",
                    "دور في النت",
                    "اتاكد",
                    "تاكدي",
                    "fact check",
                    "verify ",
                    "search online",
                    "search the web",
                    "look up ",
                    "cherche sur internet",
                    "rechercher sur le web",
                    "busca en internet",
                    "suche im internet",
                    "internette ara",
                    "найди в интернете",
                )
            ):
                ws_res = await web_search_and_fact_check(
                    transcript,
                    settings=settings,
                    router=self.router,
                    hub=self.hub,
                    fact_check=("حقيقي" in low_t or "fact check" in low_t),
                )
                reply_text = ws_res["answer"]
                provider, model_used, speed_tier, latency_ms = ws_res["provider"], "web-search", "balanced", 500.0
            elif one_call_reply is not None and one_call_reply.text:
                reply_text = one_call_reply.text
                provider, model_used, speed_tier, latency_ms = (
                    one_call_reply.provider,
                    one_call_reply.model_used,
                    one_call_reply.speed_tier,
                    one_call_reply.latency_ms,
                )
            else:
                reply = await self.router.generate(
                    prompt=transcript,
                    settings=settings,
                    history=history,
                    screen=snapshot,
                    is_voice=True,
                    memories=memories,
                )
                reply_text = reply.text
                provider, model_used, speed_tier, latency_ms = (
                    reply.provider,
                    reply.model_used,
                    reply.speed_tier,
                    reply.latency_ms,
                )

        if self._cancel_turn.is_set():
            return False

        if _is_uncomprehended_voice_reply(reply_text, transcript):
            if is_retry_hint:
                toast_msg = _localized_voice_msg(turn_lang, "retry_toast")
                self.hub.log("warn", "stt", toast_msg)
                self.hub.broadcast("toast", {"kind": "warn", "text": toast_msg})
            if not self._is_agent_busy():
                self.hub.set_phase("standby")
            del cleaned_audio, wav_bytes, snapshot
            gc.collect()
            trim_process_working_set()
            return False

        cleaned_reply, exec_goal = extract_exec_goal_tag(reply_text)
        if exec_goal and self.agent and provider not in {"soony-agent", "soony-skills", "soony-presentation"}:
            self._agent_task_active = True
            self.hub.set_phase("thinking", f"{exec_goal[:45]}")
            asyncio.create_task(self._run_agent_and_notify(exec_goal, settings, session_id=session_id))
            reply_text = cleaned_reply or _localized_voice_msg(turn_lang, "agent_started", user_name=settings.user_name)
            provider, model_used, speed_tier = "soony-agent", "cua-escalated", "deep"
        elif provider not in {"soony-agent", "soony-skills", "soony-presentation", "soony-workflows"}:
            reply_text = enforce_honest_execution_claims(cleaned_reply or reply_text, transcript, agent_ran=self._is_agent_busy())

        agent_dispatched_now = self._is_agent_busy() or provider == "soony-agent"

        if not settings.incognito:
            ai_msg = self.db.add_message(
                session_id=session_id,
                role="assistant",
                content=reply_text,
                provider=provider,
                model_used=model_used,
                speed_tier=speed_tier,
                latency_ms=latency_ms,
                has_screen=snapshot is not None,
            )
            self.hub.broadcast("chat_message", ai_msg)
        else:
            self.hub.broadcast(
                "chat_message",
                {
                    "id": f"incognito-{int(time.time()*1000)}",
                    "session_id": session_id,
                    "role": "assistant",
                    "content": reply_text,
                    "provider": provider,
                    "model_used": model_used,
                    "speed_tier": speed_tier,
                    "latency_ms": latency_ms,
                    "has_screen": snapshot is not None,
                },
            )

        spoken_clean = _strip_ai_instructions_for_speech(reply_text)
        if settings.voice_reply_enabled and spoken_clean:
            self.hub.set_phase("speaking", spoken_clean[:70])
            self._barge_in_triggered = False
            barge_task = None
            if settings.barge_in_enabled and not agent_dispatched_now:
                barge_task = asyncio.create_task(self._watch_barge_in())
            try:
                completed = await self.tts.speak(spoken_clean, settings)
            finally:
                if barge_task and not barge_task.done():
                    barge_task.cancel()
                    try:
                        await barge_task
                    except asyncio.CancelledError:
                        pass
            if agent_dispatched_now or self._is_agent_busy():
                # Close follow-up mic cleanly so Soony focuses on executing the task visibly without asking more questions
                if self._is_agent_busy():
                    self.hub.set_phase("thinking", "جاري تنفيذ طلبك قدامك...")
                del cleaned_audio, wav_bytes, snapshot
                gc.collect()
                trim_process_working_set()
                return False
            if self._barge_in_triggered:
                self.hub.log("system", "audio", "تمت المقاطعة — جاري الاستماع لك فوراً")
                del cleaned_audio, wav_bytes, snapshot
                gc.collect()
                trim_process_working_set()
                return True
            if not completed and self._cancel_turn.is_set():
                del cleaned_audio, wav_bytes, snapshot
                gc.collect()
                trim_process_working_set()
                return False

        del cleaned_audio, wav_bytes, snapshot
        gc.collect()
        trim_process_working_set()
        return not (agent_dispatched_now or self._is_agent_busy())

    def _try_handle_workspace_voice_intent(self, transcript: str) -> str | None:
        low = transcript.strip().lower()
        if any(k in low for k in ("شغل وضع", "شغلي وضع", "فعلي وضع", "فعل وضع", "افتح وضع", "افتحي وضع", "activate ")):
            for r in self.db.list_routines():
                if r["name"].lower() in low or r["name"].replace("وضع ", "").lower() in low:
                    res = activate_routine(r["id"], self.db, self.settings_mgr, self.hub)
                    if res.get("ok"):
                        return f"تمام يا {self.settings_mgr.current.user_name}، شغّلتلك {r['name']}."

        if any(low.startswith(p) for p in ("فكريني", "فكرني", "ذكريني", "ذكرني", "remind me")):
            due_iso = parse_natural_due_at(transcript)
            title = transcript
            for sep in (" بإن ", " ب ", " أن ", " ان ", " to ", " about "):
                if sep in transcript:
                    title = transcript.split(sep, 1)[1].strip()
                    break
            rem = self.db.create_reminder(title=title, due_at=due_iso)
            self.hub.broadcast("workspace_updated", {"kind": "reminders"})
            return f"حاضر، سجلتلك تذكير: {rem['title']} وهفكرك بصوتي في ميعاده."

        norm = _normalize_ar(transcript)
        m_task_add = re.match(
            r"^(?:يا سوني\s+|سوني\s+)?(?:اضف|اضيف|ضيف|ضيفي|سجل|سجلي|اعمل|اعملي)\s+(?:لي\s+)?مهمه\s*(?:جديده\s*)?(?:بـ?\s*|ان\s+|هي\s+)?(.+)$",
            norm,
        ) or re.match(r"^(?:add|create)\s+(?:a\s+)?task\s+(.+)$", low)
        if m_task_add and m_task_add.group(1).strip():
            raw_title = re.sub(
                r"^(?:يا سوني\s+|سوني\s+)?(?:أضف|اضف|أضيف|اضيف|ضيف|ضيفي|سجل|سجلي|اعمل|اعملي)\s+(?:لي\s+)?مهم[ةه]\s*(?:جديد[ةه]\s*)?(?:بـ?\s*|إن\s+|ان\s+|هي\s+)?|^(?:add|create)\s+(?:a\s+)?task\s+",
                "",
                transcript.strip(),
                flags=re.I,
            ).strip()
            task = self.db.create_task(title=raw_title or m_task_add.group(1).strip(), source="voice")
            self.hub.broadcast("workspace_updated", {"kind": "tasks"})
            return f"تمام، أضفت مهمة: {task['title']}."

        if any(k in norm for k in ("ايه المهام", "اعرض المهام", "اعرضي المهام", "المهام المفتوحه", "المهام اللي عليا", "list tasks", "open tasks", "my tasks")):
            tasks = [t for t in self.db.list_tasks() if str(t.get("status") or "").lower() != "done"]
            if not tasks:
                return "مفيش مهام مفتوحة دلوقتي."
            top = " · ".join(t["title"][:45] for t in tasks[:4])
            return f"عندك {len(tasks)} مهام مفتوحة: {top}"

        if any(k in norm for k in ("ايه التذكيرات", "اعرض التذكيرات", "اعرضي التذكيرات", "list reminders", "my reminders")):
            rems = self.db.list_reminders()
            if not rems:
                return "مفيش تذكيرات مسجلة دلوقتي."
            top = " · ".join(r["title"][:45] for r in rems[:4])
            return f"عندك {len(rems)} تذكيرات: {top}"

        if any(k in norm for k in ("سجل الحافظه", "تاريخ الحافظه", "اخر حاجات نسختها", "clipboard history")):
            items = self.db.list_clipboard_history(limit=3)
            if not items:
                return "سجل الحافظة الذكية فاضي حالياً."
            joined = " · ".join(f"{idx + 1}: {it['preview'][:55]}" for idx, it in enumerate(items))
            return f"آخر حاجات اتنسخت: {joined}"

        return None

    async def _run_agent_and_notify(
        self, goal: str, settings: Any, session_id: str | None = None
    ) -> None:
        """Runs background CUA task and reports the verified real result/error back to chat & voice."""
        if not self.agent:
            self._agent_task_active = False
            return
        self._agent_task_active = True
        try:
            try:
                res = await self.agent.execute_goal(goal, settings)
            except Exception as exc:
                res = {"ok": False, "message": f"حصل خطأ أثناء التنفيذ: {exc}"}

            self.hub.broadcast("agent_finished", res)
            ok = bool(res.get("ok"))
            raw_msg = str(res.get("message") or ("خلصت المهمة." if ok else "معرفتش أكمل المهمة.")).strip()
            out_path = str(res.get("output_path") or "").strip()
            if ok and out_path:
                self.hub.broadcast("workspace_updated", {"kind": "outputs", "path": out_path})
            if ok:
                summary_msg = raw_msg if out_path in raw_msg or not out_path else f"{raw_msg}\n{out_path}"
                goal_lang = detect_speech_language(goal)
                if goal_lang == "ar":
                    voice_say = "خلصتلك المهمة قدامك على الشاشة أهو!"
                    if ".docx" in out_path.lower() or "Word" in raw_msg or "وورد" in raw_msg:
                        voice_say = "خلاص كتبتلك التقرير في الوورد ونسّقته قدامك أهو!"
                    elif "مصادر" in raw_msg or "مواقع" in raw_msg:
                        voice_say = "خلصت رحلة البحث في المواقع وطلّعتلك أفضل نتيجة أهو!"
                else:
                    voice_say = _localized_voice_msg(goal_lang, "agent_done")
            else:
                goal_lang = detect_speech_language(goal)
                summary_msg = f"للأسف المهمة ما كملتش: {raw_msg}" if goal_lang == "ar" else f"{raw_msg}"
                voice_say = _localized_voice_msg(goal_lang, "agent_failed", reason=raw_msg)

            try:
                target_sid = (
                    session_id
                    or getattr(self, "_active_voice_session_id", None)
                    or self.db.get_or_create_default_session()["id"]
                )
                if not getattr(settings, "incognito", False):
                    ai_msg = self.db.add_message(
                        session_id=target_sid,
                        role="assistant",
                        content=summary_msg,
                        provider="soony-agent",
                        model_used="cua-verified",
                        speed_tier="deep",
                        latency_ms=0.0,
                        has_screen=False,
                    )
                    if out_path and Path(out_path).exists():
                        from urllib.parse import quote as _url_quote

                        p_res = Path(out_path).resolve(strict=False)
                        ext = p_res.suffix.lower()
                        kind = "image" if ext in {".png", ".jpg", ".jpeg", ".webp"} else ("video" if ext in {".mp4", ".webm"} else "document")
                        ai_msg["attachments"] = [
                            {
                                "path": str(p_res),
                                "name": p_res.name,
                                "kind": kind,
                                "url": f"/media/file?path={_url_quote(str(p_res))}",
                            }
                        ]
                        ai_msg["output_files"] = [str(p_res)]
                    self.hub.broadcast("chat_message", ai_msg)
            except Exception as exc:
                self.hub.log("warn", "audio", f"تعذر حفظ نتيجة الوكيل في المحادثة: {exc}")

            if getattr(settings, "voice_reply_enabled", False) and not self._cancel_turn.is_set() and not self._in_turn.is_set():
                try:
                    self.hub.set_phase("speaking", voice_say[:70])
                    await self.tts.speak(voice_say, settings)
                except Exception as exc:
                    self.hub.log("warn", "audio", f"تعذر نطق ملخص الوكيل: {exc}")
                finally:
                    self._drain_frames()
                    if self.hub.phase == "speaking":
                        self.hub.set_phase("standby")
        finally:
            self._agent_task_active = False
            self._post_task_wake_cooldown = time.monotonic() + 0.25
            self._drain_frames()
            if not (self.agent and self.agent.is_running) and self.hub.phase in {"thinking", "researching"}:
                self.hub.set_phase("standby")

    async def dispatch_direct_intent(
        self, text: str, settings: Any, session_id: str | None = None
    ) -> tuple[str, str, str, str, float] | None:
        """Handles stop commands, pending clarifications, workspace intents, workflows, skills, and autonomous CUA goals."""
        text_lang = detect_speech_language(text)
        if is_stop_command(text):
            if self.agent and self.agent.pending_clarification:
                pid = self.agent.pending_clarification.id
                self.agent.pending_clarification = None
                self.hub.broadcast("agent_clarification_cleared", {"id": pid})
            self.cancel_current_turn()
            return _localized_voice_msg(text_lang, "stopped"), "soony-system", "stopped", "fast", 2.0

        if self.agent and self.agent.pending_clarification:
            pid = self.agent.pending_clarification.id
            c_res = self.agent.resolve_pending_clarification(text)
            self.hub.broadcast("agent_clarification_cleared", {"id": pid})
            if c_res.get("action") == "cancel":
                return (
                    str(c_res.get("reply_text") or _localized_voice_msg(text_lang, "clarification_cancelled")),
                    "soony-agent-question",
                    "cancelled",
                    "fast",
                    5.0,
                )
            if c_res.get("action") == "execute" and c_res.get("resolved_goal"):
                resolved_goal = str(c_res["resolved_goal"])
                self._agent_task_active = True
                self.hub.set_phase("thinking", f"{resolved_goal[:45]}")
                asyncio.create_task(self._run_agent_and_notify(resolved_goal, settings, session_id=session_id))
                return (
                    _localized_voice_msg(text_lang, "agent_started", user_name=settings.user_name),
                    "soony-agent",
                    "cua",
                    "deep",
                    15.0,
                )

        if is_self_introduction_request(text):
            return (
                build_soony_bilingual_intro(),
                "soony-presentation",
                "bilingual-intro",
                "fast",
                2.0,
            )

        low_t = _normalize_ar(text)
        if is_app_quit_command(text):
            if self.agent and self.agent.is_running:
                self.agent.cancel()
            self._trigger_app_quit(f"طلب المستخدم إغلاق التطبيق بالكامل: {text[:60]}")
            return (
                _localized_voice_msg(text_lang, "app_quit", user_name=settings.user_name),
                "soony-system",
                "app-quit",
                "fast",
                2.0,
            )

        mic_action = match_mic_control_command(text)
        if mic_action is not None:
            mute_val = mic_action == "mute"
            self.settings_mgr.update({"mic_muted": mute_val})
            self.hub.log("system", "audio", "تم كتم المايك" if mute_val else "تم تشغيل المايك")
            self.hub.broadcast("settings", self.settings_mgr.masked_public_view())
            if mute_val:
                reply_txt = (
                    "حاضر يا حبي، كتمت المايك دلوقتي. لو احتجتيني افتحيه في أي وقت!"
                    if text_lang == "ar"
                    else "Got it, I've muted the microphone. Unmute it anytime you need me!"
                )
                return reply_txt, "soony-system", "mic-mute", "fast", 1.0
            reply_txt = (
                "المايك مفتوح وشغال معاك يا حبي!"
                if text_lang == "ar"
                else "The microphone is open and ready!"
            )
            return reply_txt, "soony-system", "mic-unmute", "fast", 1.0

        quick_reply = self._try_handle_workspace_voice_intent(text)
        if quick_reply is not None:
            return quick_reply, "local-workspace", "intent", "fast", 5.0

        if any(k in low_t for k in ("شغل سلسله", "شغلي سلسله", "نفذ سلسله", "نفذي سلسله")) and self.agent:
            for wf in self.db.list_workflows():
                w_norm = _normalize_ar(wf["name"])
                if w_norm and w_norm in low_t:
                    outs: list[str] = []
                    for st in wf.get("steps", [])[:8]:
                        sid = str(st.get("skill_id") or "")
                        if sid:
                            r = await self.agent.execute_skill(sid, st.get("args") or {}, settings)
                            outs.append(str(r.get("text") or "").splitlines()[0])
                    self.db.mark_workflow_run(wf["id"])
                    reply_text = f"نفذت سلسلة {wf['name']}: " + " · ".join(o for o in outs if o)[:340]
                    return reply_text, "soony-workflows", wf["name"], "fast", 25.0

        is_repair_goal = any(
            k in low_t
            for k in (
                "صلح",
                "صلحي",
                "صلحلي",
                "عالج",
                "عالجي",
                "تشخيص",
                "مشكله",
                "عطل",
                "بيهنج",
                "مهنج",
                "تنظيف",
                "نظف",
                "نظفي",
                "نضف",
                "نضفي",
                "سرع",
                "سرعي",
                "troubleshoot",
                "repair",
                "diagnose",
                "fix ",
            )
        )
        is_long_or_continue = _is_continuation_or_long_research(text)
        matched_skill = (
            None
            if (is_repair_goal or is_long_or_continue)
            else (self.agent.skills.match_natural_goal(text) if self.agent else None)
        )
        if matched_skill and matched_skill[0] in {"document.continue", "agent.deep_research", "web.deep_research"}:
            matched_skill = None
        if matched_skill and self.agent:
            skill_id, skill_args = matched_skill
            spec = self.agent.skills.get_spec(skill_id)
            if spec and spec.requires_confirm:
                self._agent_task_active = True
                asyncio.create_task(self._run_agent_and_notify(text, settings, session_id=session_id))
                return (
                    _localized_voice_msg(
                        text_lang,
                        "agent_confirm",
                        user_name=settings.user_name,
                        target=(spec.title_ar if text_lang == "ar" else skill_id),
                    ),
                    "soony-skills",
                    skill_id,
                    "fast",
                    15.0,
                )
            sres = await self.agent.execute_skill(skill_id, skill_args, settings)
            raw_skill_txt = str(sres.get("text") or "تم التنفيذ.")
            s_path = str(sres.get("path") or "").strip()
            if s_path and s_path not in raw_skill_txt:
                raw_skill_txt = f"{raw_skill_txt}\n{s_path}"
            return (
                raw_skill_txt[:1200],
                "soony-skills",
                skill_id,
                "fast",
                15.0,
            )

        if self.agent and should_trigger_voice_agent(text):
            from agent.cua import _detect_generic_open_goal, _detect_simple_app_open

            clar = await self.agent.analyze_for_clarification(text, settings, session_id=session_id or "")
            if clar is not None:
                self.hub.broadcast("agent_question", clar.to_dict())
                return clar.question, "soony-agent-question", clar.kind, "fast", 10.0

            if _detect_simple_app_open(text) is not None or _detect_generic_open_goal(text) is not None:
                res = await self.agent.execute_goal(text, settings)
                steps_txt = " · ".join(str(s) for s in res.get("steps", []))
                msg = steps_txt or str(res.get("message") or "تم التنفيذ.")
                return msg[:400], "soony-agent", "cua-app", "fast", 40.0
            self._agent_task_active = True
            self.hub.set_phase("thinking", f"{text[:45]}")
            asyncio.create_task(self._run_agent_and_notify(text, settings, session_id=session_id))
            return (
                _localized_voice_msg(text_lang, "agent_started", user_name=settings.user_name),
                "soony-agent",
                "cua",
                "deep",
                20.0,
            )

        return None

    async def _watch_barge_in(self) -> None:
        """Stops TTS immediately (~120ms) when human speech or wake word 'سوني' rises above AEC speaker leakage + Silero VAD."""
        await asyncio.sleep(0.08)
        self._drain_frames()
        consecutive_speech = 0
        self.wake.reset()
        self.custom_wake.reset()

        while self.tts.is_speaking and not self._cancel_turn.is_set():
            await asyncio.sleep(0.05)
            settings = self.settings_mgr.current
            if settings.mic_muted:
                consecutive_speech = 0
                continue
            gain = settings.mic_gain
            noisy = bool(settings.noisy_room_mode)
            sens = max(0.15, min(0.98, settings.wake_sensitivity))
            speaker_ref = self.tts.recent_speaker_rms(0.28)
            speaker_pcm = self.tts.recent_speaker_pcm(5600)
            while not self._frame_queue.empty():
                try:
                    frame = self._frame_queue.get_nowait()
                except queue.Empty:
                    break
                raw_scaled = frame.flatten().astype(np.float32) * gain
                aec_frame = subtract_speaker_echo(raw_scaled, speaker_pcm) if speaker_pcm.size >= 512 else raw_scaled
                rms_aec = float(np.sqrt(float(np.mean(aec_frame * aec_frame)) + 1e-12))
                rms_raw = self._compute_rms(frame, gain)
                effective_rms = min(rms_raw, rms_aec * 1.15) if speaker_pcm.size >= 512 else rms_raw
                vad_prob = self.vad.speech_prob(aec_frame) if self.vad.is_ready else 0.0
                human_interrupt = compute_aec_human_speech(
                    mic_rms=effective_rms,
                    speaker_ref_rms=speaker_ref * 0.45 if speaker_pcm.size >= 512 else speaker_ref,
                    vad_prob=vad_prob,
                    vad_ready=self.vad.is_ready,
                    noisy_room=noisy,
                    noise_floor=self._noise_floor,
                )
                # Also allow explicit "سوني / Soony" wake-word barge-in on echo-cancelled speech frames
                if (human_interrupt or (vad_prob >= 0.32 and effective_rms > max(0.004, self._noise_floor * 2.0))) and (
                    self.wake.is_ready or self.custom_wake.is_ready
                ):
                    pcm16_b = (np.clip(aec_frame, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
                    wake_hit = (self.wake.is_ready and self.wake.feed_int16(pcm16_b, settings.wake_variants)) or (
                        self.custom_wake.is_ready
                        and self.custom_wake.feed_int16(pcm16_b, settings.wake_variants, sensitivity=sens)
                    )
                    if wake_hit:
                        self._barge_in_triggered = True
                        self.tts.stop_speaking()
                        self.wake.reset()
                        self.custom_wake.reset()
                        return
                if human_interrupt:
                    consecutive_speech += 1
                    if consecutive_speech >= 2:  # ~120ms instant interruption @ 60ms/frame
                        self._barge_in_triggered = True
                        self.tts.stop_speaking()
                        return
                else:
                    consecutive_speech = max(0, consecutive_speech - 1)
