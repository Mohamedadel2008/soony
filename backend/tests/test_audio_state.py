from __future__ import annotations

import asyncio
from pathlib import Path

import numpy as np
import pytest

from audio.manager import VoiceManager, is_stop_command, should_trigger_voice_agent
from agent.cua import ComputerUseAgent, _detect_simple_app_open
from agent.safety import SafetyGate
from audio.stt import preprocess_speech_audio
from audio.tts import TTSEngine, clean_text_for_tts, raw_pcm_chunk_to_float32, split_tts_sentences
from audio.wake_word import matches_wake_phrase
from config import SettingsManager, SoonySettings
from logging_hub import EventHub
from router.llm_router import LLMRouter
from storage.db import SoonyDB


def test_adaptive_noise_floor_prevents_ambient_hang(tmp_path: Path) -> None:
    mgr = SettingsManager(data_dir=tmp_path)
    mgr.update({"mic_gain": 1.0})
    hub = EventHub()
    db = SoonyDB(tmp_path / "t.db")
    vm = VoiceManager(mgr, hub, db, LLMRouter(hub))
    vm._noise_floor = 0.045
    # Push 15 frames of steady 0.045 ambient noise -> should NOT falsely trigger recording
    for _ in range(15):
        vm._frame_queue.put(np.full(480, 0.045, dtype=np.float32))
    clip = vm._record_utterance(start_timeout_sec=0.25, silence_tail_sec=0.2, max_record_sec=2.0)
    assert clip is None
    db.close()


def test_quiet_room_low_rms_still_captures_speech(tmp_path: Path) -> None:
    mgr = SettingsManager(data_dir=tmp_path)
    mgr.update({"mic_gain": 1.6})
    hub = EventHub()
    db = SoonyDB(tmp_path / "q.db")
    vm = VoiceManager(mgr, hub, db, LLMRouter(hub))
    vm._noise_floor = 0.002
    # Simulate quiet desk-distance speech (~0.009 raw -> ~0.0144 scaled) + brief pause tail
    t = np.linspace(0, 0.03, 480, endpoint=False)
    voice_frame = (0.012 * np.sin(2 * np.pi * 240 * t)).astype(np.float32)
    for _ in range(18):
        vm._frame_queue.put(voice_frame)
    for _ in range(24):
        vm._frame_queue.put(np.zeros(480, dtype=np.float32))
    clip = vm._record_utterance(start_timeout_sec=1.0, silence_tail_sec=0.25, max_record_sec=3.0)
    assert clip is not None
    assert clip.size >= 16 * 480
    db.close()


def test_wake_word_variants_and_rejections() -> None:
    variants = SoonySettings().wake_variants
    assert matches_wake_phrase("hey soony", variants) is True
    assert matches_wake_phrase("sony", variants) is True
    assert matches_wake_phrase("sunny what time is it", variants) is False
    assert matches_wake_phrase("sue me", variants) is False
    assert matches_wake_phrase("show me the news", variants) is False
    assert matches_wake_phrase("يا سوني افتحي الورد", variants) is True
    assert matches_wake_phrase("hello random conversation", variants) is False


def test_audio_preprocess_agc_and_wav_decode() -> None:
    silent = np.zeros(8000, dtype=np.float32)
    _, has_speech = preprocess_speech_audio(silent, sample_rate=16000)
    assert has_speech is False

    # Quiet 300Hz sine simulating distant speech -> should boost cleanly (up to 7.5x gain)
    t = np.linspace(0, 0.5, 8000, endpoint=False)
    quiet_voice = (0.04 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)
    boosted, ok = preprocess_speech_audio(quiet_voice, sample_rate=16000)
    assert ok is True
    assert float(np.max(np.abs(boosted))) >= 0.28

    mid_voice = (0.12 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)
    norm_voice, ok2 = preprocess_speech_audio(mid_voice, sample_rate=16000)
    assert ok2 is True
    assert 0.65 <= float(np.max(np.abs(norm_voice))) <= 0.75

    noisy_voice, ok_noisy = preprocess_speech_audio(mid_voice, sample_rate=16000, noisy_room=True)
    assert ok_noisy is True
    assert noisy_voice.size == mid_voice.size

    # L16 PCM raw decode check
    pcm_raw = (np.ones(100, dtype=np.int16) * 1000).tobytes()
    decoded, sr = TTSEngine.decode_audio_bytes(pcm_raw, "audio/L16;codec=pcm;rate=24000")
    assert sr == 24000
    assert decoded.shape == (100, 1)

    chunk_f32 = raw_pcm_chunk_to_float32(pcm_raw)
    assert chunk_f32.shape == (100, 1)
    with_hdr = b"RIFF" + b"\x00" * 40 + pcm_raw
    stripped_f32 = raw_pcm_chunk_to_float32(with_hdr, strip_wav_header=True)
    assert stripped_f32.shape == (100, 1)


def test_tts_markdown_cleanup_and_stop_phrases() -> None:
    raw = "**أهلاً** `print(1)` شوف [الموقع](https://example.com) ```python\nx=1\n```"
    cleaned = clean_text_for_tts(raw)
    assert "**" not in cleaned
    assert "https://" not in cleaned
    assert "كود برمجي" in cleaned

    assert is_stop_command("خلاص") is True
    assert is_stop_command("stop") is True
    assert is_stop_command("اكتبلي تقرير") is False

    chunks = split_tts_sentences("أهلاً بيك يا باشمهندس. الدنيا كلها تمام دلوقتي! تحب نبدأ في إيه؟")
    assert len(chunks) == 2
    assert "باشمهندس" in chunks[0]


def test_settings_masking_and_persistence(tmp_path: Path) -> None:
    mgr = SettingsManager(data_dir=tmp_path)
    mgr.update({"gemini_api_key": "AIzaSyTestSecretKey123456"})
    masked = mgr.masked_public_view()
    assert masked["gemini_api_key_configured"] is True
    assert "TestSecretKey" not in masked["gemini_api_key"]
    assert masked["gemini_api_key"].startswith("AIza")

    # Reload from disk
    mgr2 = SettingsManager(data_dir=tmp_path)
    assert mgr2.current.gemini_api_key == "AIzaSyTestSecretKey123456"


@pytest.mark.asyncio
async def test_stt_offline_vosk_fallback_when_online_unavailable(monkeypatch) -> None:
    import sys
    from types import ModuleType
    from audio.stt import STTEngine

    hub = EventHub()
    sentinel_model = object()
    stt = STTEngine(hub=hub, local_model_provider=lambda: sentinel_model)

    class FakeRecognizer:
        def __init__(self, model, sr: int) -> None:
            assert model is sentinel_model
            assert sr == 16000

        def AcceptWaveform(self, data: bytes) -> bool:
            assert len(data) > 0
            return True

        def FinalResult(self) -> str:
            return '{"text": "open settings"}'

    fake_vosk = ModuleType("vosk")
    setattr(fake_vosk, "KaldiRecognizer", FakeRecognizer)
    monkeypatch.setitem(sys.modules, "vosk", fake_vosk)

    t = np.linspace(0, 0.5, 8000, endpoint=False)
    speech = (0.05 * np.sin(2 * np.pi * 240 * t)).astype(np.float32)
    cfg = SoonySettings(gemini_api_key="", groq_api_key="")
    monkeypatch.setattr(stt, "_transcribe_faster_whisper", lambda *_a, **_kw: "")
    out = await stt.transcribe(speech, cfg, sample_rate=16000)
    assert out == "open settings"

    # When offline Whisper returns Egyptian Arabic + English code-switching, prefer Whisper over English Vosk
    monkeypatch.setattr(stt, "_transcribe_faster_whisper", lambda *_a, **_kw: "سوني افتح word")
    assert await stt.transcribe(speech, cfg, sample_rate=16000) == "سوني افتح word"


@pytest.mark.asyncio
async def test_voice_agent_intent_triggers_on_natural_egyptian(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert should_trigger_voice_agent("تعرف تفتح لي word") is True
    assert should_trigger_voice_agent("افتحي إكسيل واكتبي جدول") is True
    assert should_trigger_voice_agent("نظّم الملفات في سطح المكتب") is True
    assert should_trigger_voice_agent("تعرف تعمل ايه أنت؟") is False
    assert should_trigger_voice_agent("سامعني ولا مش سامعني؟") is False

    assert _detect_simple_app_open("تعرف تفتح لي word") == "word"
    assert _detect_simple_app_open("افتحي إكسيل واكتبي جدول") is None

    hub = EventHub()
    agent = ComputerUseAgent(hub=hub, router=LLMRouter(hub), safety=SafetyGate(hub))
    steps = await agent._plan_steps("تعرف تفتح لي word", SoonySettings(gemini_api_key=""))
    assert len(steps) == 1
    assert steps[0]["action"] == "open_or_fallback_app"
    assert steps[0]["params"]["app"] == "word"

    # Stopping/cancelling voice turn should also immediately cancel active agent execution
    agent._running = True
    vm = VoiceManager(
        SettingsManager(data_dir=tmp_path),
        hub,
        SoonyDB(tmp_path / "stop_agent.db"),
        LLMRouter(hub),
        agent=agent,
    )
    vm.cancel_current_turn()
    assert agent._cancel.is_set() is True

    # Direct intent dispatch must execute local/CUA command instead of passing through to plain chat LLM
    async def _fake_execute_goal(goal: str, _cfg: SoonySettings) -> dict[str, object]:
        return {"ok": True, "steps": [f"تم فتح التطبيق بنجاح: {goal}"]}

    monkeypatch.setattr(agent, "execute_goal", _fake_execute_goal)
    direct = await vm.dispatch_direct_intent("تعرف تفتح لي word", SoonySettings(gemini_api_key=""))
    assert direct is not None
    assert direct[1] == "soony-agent"
    assert "word" in direct[0].lower()

    # Regression: TTSEngine._play_pcm and play_wake_cue_sync must NEVER crash with NameError('settings')
    tts = TTSEngine(cache_dir=tmp_path, hub=hub)
    monkeypatch.setattr(
        "audio.tts.sd.OutputStream",
        lambda **_kw: type("_S", (), {"__enter__": lambda s: s, "__exit__": lambda *a: False, "write": lambda s, b: None})(),
    )
    tts.play_wake_cue_sync(tts_volume=90)
    assert tts._play_pcm(np.zeros((200, 1), dtype=np.float32), 24000, allow_barge_in=False) is True

    # Rotating non-repeating wake cues + lip envelope + standalone 'سوني' wake word
    from audio.tts import _compute_lip_shapes

    cues = ["معاك يا حبيبي", "يلا", "جاهز للشغل", "أطلب يا ملك الملوك"]
    picked = [tts.pick_wake_cue(cues) for _ in range(8)]
    assert all(p in cues for p in picked)
    assert all(picked[i] != picked[i - 1] for i in range(1, len(picked)))

    lip_silent = _compute_lip_shapes(np.zeros((480, 1), dtype=np.float32))
    assert lip_silent["level"] == 0.0
    t_sp = np.linspace(0, 0.03, 480, endpoint=False)
    lip_active = _compute_lip_shapes((0.15 * np.sin(2 * np.pi * 220 * t_sp)).astype(np.float32).reshape(-1, 1))
    assert lip_active["level"] > 0.2 and lip_active["open"] > 0.2

    assert matches_wake_phrase("سوني", SoonySettings().wake_variants) is True
    assert matches_wake_phrase("سوني افتح باور شيل", SoonySettings().wake_variants) is True
    assert matches_wake_phrase("soon we will start", SoonySettings().wake_variants) is False
    assert SoonySettings().continuous_window_sec == 10
    vm.db.close()


def test_silero_vad_onnx_aec_and_piper_keys(tmp_path: Path) -> None:
    from audio.tts import PIPER_ARABIC_VOICES
    from audio.vad import SileroVadONNX, compute_aec_human_speech, subtract_speaker_echo

    hub = EventHub()
    vad = SileroVadONNX(hub=hub, sample_rate=16000)
    assert vad.is_ready is True

    silence = np.zeros(512, dtype=np.float32)
    assert vad.speech_prob(silence) < 0.35
    vad.reset()

    # Sample-level NLMS delay-aligned echo subtraction cancels shifted speaker playback
    t = np.linspace(0, 0.25, 4000, endpoint=False)
    speaker_pcm = (0.25 * np.sin(2 * np.pi * 340 * t)).astype(np.float32)
    lag = 320
    mic_echo_only = (0.72 * speaker_pcm[lag : lag + 480]).astype(np.float32)
    residual = subtract_speaker_echo(mic_echo_only, speaker_pcm)
    assert float(np.sqrt(np.mean(residual ** 2))) < 0.01

    # AEC blocks loud speaker echo leakage when human isn't speaking louder than coupling floor
    assert compute_aec_human_speech(
        mic_rms=0.04,
        speaker_ref_rms=0.09,
        vad_prob=0.8,
        vad_ready=True,
        noisy_room=False,
    ) is False
    # AEC catches true human interruption when user speaks over loudspeaker output
    assert compute_aec_human_speech(
        mic_rms=0.11,
        speaker_ref_rms=0.09,
        vad_prob=0.72,
        vad_ready=True,
        noisy_room=False,
    ) is True

    assert "arabic-kareem" in PIPER_ARABIC_VOICES
    assert "arabic-male" in PIPER_ARABIC_VOICES
    tts = TTSEngine(cache_dir=tmp_path, hub=hub)
    # Test speaker reference envelope + PCM tracking
    tts._record_speaker_ref(np.full((480, 1), 0.18, dtype=np.float32), 16000)
    assert tts.recent_speaker_rms(0.5) >= 0.17
    assert tts.recent_speaker_pcm(480).size == 480


def test_egyptian_female_defaults_and_hybrid_wake_enrollment(tmp_path: Path) -> None:
    from audio.manager import is_camera_vision_query, should_trigger_voice_agent
    from audio.openwakeword_detector import OpenWakeWordDetector
    from audio.tts import (
        GEMINI_TTS_MODELS,
        _build_gemini_tts_prompt,
        _build_live_tts_instruction,
        _detect_speech_mood,
        _format_egyptian_tts_text,
        _resolve_tts_voice,
        clean_text_for_tts,
        detect_speech_language,
        extract_sfx_tags,
        polish_vocal_pcm,
        synthesize_sfx_pcm,
    )
    from audio.wake_word import _matches_grammar_wake

    cfg = SoonySettings()
    assert cfg.avatar_model_url == ""
    assert cfg.voice_gender == "female"
    assert cfg.gemini_tts_voice == "Leda"
    assert cfg.voice_style == "soft-lively"
    assert cfg.tts_rate == "+6%"
    assert cfg.tts_pitch == "+2Hz"
    assert cfg.tts_profile_ver == 3
    assert GEMINI_TTS_MODELS == (
        "gemini-3.8-flash-tts",
        "gemini-3.1-flash-tts-preview",
        "gemini-3.8-flash-lite-tts",
        "gemini-2.5-flash-preview-tts",
        "gemini-2.5-pro-preview-tts",
    )
    assert 0.70 <= cfg.wake_sensitivity <= 0.85
    assert cfg.wake_cue_text == "معاك يا حبي"
    assert all("أؤمرني" not in v and "اوؤمرني" not in v for v in cfg.wake_cue_variants)
    assert "سوني" in cfg.wake_variants
    assert "يا سوني" in cfg.wake_variants
    assert "sunny" not in cfg.wake_variants
    assert "صوني" not in cfg.wake_variants
    g_v, e_v, p_v = _resolve_tts_voice(cfg)
    assert g_v == "Leda" and e_v == "ar-EG-SalmaNeural" and p_v == "arabic-female"
    assert _resolve_tts_voice(cfg, text="Bonjour mon ami")[1] == "fr-FR-DeniseNeural"
    assert detect_speech_language("Bonjour tout le monde, merci!") == "fr"
    assert detect_speech_language("Hola amigos gracias") == "es"
    assert detect_speech_language("こんにちは") == "ja"
    assert detect_speech_language("إزيك يا بطل") == "ar"

    cleaned_sfx = clean_text_for_tts("أهلاً صوني [sfx:sparkle] يلا بينا!")
    assert "صوني" not in cleaned_sfx and "sfx" not in cleaned_sfx and "سوني" in cleaned_sfx
    plain_txt, tags = extract_sfx_tags("نكتة حلوة [sfx:laugh] [sfx:tada]")
    assert plain_txt == "نكتة حلوة" and tags == ["laugh", "tada"]
    for sfx_name in ("pop", "sparkle", "tada", "laugh"):
        sfx_arr = synthesize_sfx_pcm(sfx_name)
        assert sfx_arr.dtype == np.float32 and sfx_arr.size > 500 and np.all(np.isfinite(sfx_arr))

    assert "enthusiastic" in _detect_speech_mood("يلا بينا نبدأ تحفة!")
    assert "curious" in _detect_speech_mood("تحب نفتح كروم؟")
    live_instr = _build_live_tts_instruction("تحب نبدأ؟", cfg)
    assert "Cairo Egyptian" in live_instr and "monotone" in live_instr
    g_prompt = _build_gemini_tts_prompt("أهلاً يا محمد!", cfg)
    assert g_prompt == "أهلاً يا محمد!"
    assert "Audio performance direction" not in g_prompt
    assert "Cairo" not in g_prompt
    raw_tone = (0.4 * np.sin(2 * np.pi * 440 * np.linspace(0, 0.2, 4800))).astype(np.float32)
    polished = polish_vocal_pcm(raw_tone, sample_rate=24000)
    assert polished.dtype == np.float32 and np.all(np.isfinite(polished)) and float(np.max(np.abs(polished))) <= 0.96

    edge_txt = _format_egyptian_tts_text("أيوة معاك قدامك دلوقتي عشان النهارده", for_engine="edge")
    assert "مَعَاكْ" in edge_txt and "دِلْوَقْتِي" in edge_txt

    # Strict full-name wake matching + non-wake / half-name rejection
    assert _matches_grammar_wake("sony") is True
    assert _matches_grammar_wake("soony") is True
    assert _matches_grammar_wake("سوني") is True
    assert _matches_grammar_wake("su ni") is False
    assert _matches_grammar_wake("so knee") is False
    assert _matches_grammar_wake("sunny") is False
    assert _matches_grammar_wake("[unk]") is False
    assert _matches_grammar_wake("open google chrome") is False

    # Weak / distant whispered speech capture check (~0.0018 raw -> boosted cleanly)
    t_w = np.linspace(0, 0.5, 8000, endpoint=False)
    distant_whisper = (0.0022 * np.sin(2 * np.pi * 280 * t_w)).astype(np.float32)
    lifted_whisper, ok_whisper = preprocess_speech_audio(distant_whisper, sample_rate=16000)
    assert ok_whisper is True
    assert float(np.max(np.abs(lifted_whisper))) >= 0.08

    # Hybrid wake detector enroll + cosine Log-Mel acoustic recognition (including quiet 0.004 amplitude)
    hub = EventHub()
    oww = OpenWakeWordDetector(models_dir=tmp_path, hub=hub)
    t = np.linspace(0, 0.75, int(16000 * 0.75), endpoint=False)
    sample = (0.3 * np.sin(2 * np.pi * 220 * t) + 0.15 * np.sin(2 * np.pi * 660 * t)).astype(np.float32)
    enr = oww.enroll_audio(sample, sample_rate=16000)
    assert enr["ok"] is True and oww.is_ready is True and oww.template_count == 1

    # Feed chunked int16 audio matching enrolled voiceprint
    triggered = False
    pcm16 = (np.clip(sample, -1.0, 1.0) * 32767.0).astype(np.int16)
    for i in range(0, len(pcm16), 480):
        if oww.feed_int16(pcm16[i : i + 480].tobytes(), ["سوني"], sensitivity=0.88):
            triggered = True
            break
    assert triggered is True

    # Quiet quiet-scale matching (simulating distant voice before full saturation)
    quiet_pcm16 = (np.clip(sample * 0.025, -1.0, 1.0) * 32767.0).astype(np.int16)
    oww.reset()
    quiet_trig = False
    for i in range(0, len(quiet_pcm16), 480):
        if oww.feed_int16(quiet_pcm16[i : i + 480].tobytes(), ["سوني"], sensitivity=0.88):
            quiet_trig = True
            break
    assert quiet_trig is True

    # Unrelated white noise should NOT trigger enrolled wake detector
    noise = (np.random.default_rng(11).normal(0, 0.25, len(sample))).astype(np.float32)
    noise16 = (np.clip(noise, -1.0, 1.0) * 32767.0).astype(np.int16)
    noise_trig = False
    for i in range(0, len(noise16), 480):
        if oww.feed_int16(noise16[i : i + 480].tobytes(), ["سوني"], sensitivity=0.82):
            noise_trig = True
            break
    assert noise_trig is False

    # Camera vs universal open/download intent detection
    assert is_camera_vision_query("بصي في الكاميرا شايفة إيه قدامك") is True
    assert is_camera_vision_query("شايفاني؟ إيه اللي في إيدي؟") is True
    assert is_camera_vision_query("do you see me") is True
    assert should_trigger_voice_agent("بصي في الكاميرا شايفة إيه") is False
    assert should_trigger_voice_agent("افتحي واتساب") is True
    assert should_trigger_voice_agent("نزلي برنامج VLC") is True
    assert should_trigger_voice_agent("حركي الماوس ودوسي هنا") is True
    assert should_trigger_voice_agent("سوني قدمي نفسك") is False


@pytest.mark.asyncio
async def test_bilingual_intro_human_mouse_and_honest_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agent.human_input import bezier_mouse_path
    from audio.tts import split_bilingual_segments
    from router.llm_router import (
        SOONY_INTRO_AR,
        SOONY_INTRO_EN,
        enforce_honest_execution_claims,
        extract_exec_goal_tag,
        is_self_introduction_request,
    )

    hub = EventHub()
    vm = VoiceManager(
        SettingsManager(data_dir=tmp_path),
        hub,
        SoonyDB(tmp_path / "intro.db"),
        LLMRouter(hub),
        agent=ComputerUseAgent(hub=hub, router=LLMRouter(hub), safety=SafetyGate(hub)),
    )
    assert is_self_introduction_request("سوني قدمي نفسك") is True
    res = await vm.dispatch_direct_intent("سوني قدمي نفسك", SoonySettings())
    assert res is not None
    text, provider, *_ = res
    assert provider == "soony-presentation"
    assert text.startswith("Hey everyone… how's it going?")
    assert SOONY_INTRO_EN in text and SOONY_INTRO_AR in text

    segs = split_bilingual_segments(text)
    assert len(segs) == 2
    assert segs[0][0] == "en" and "I'm Soony" in segs[0][1]
    assert segs[1][0] == "ar" and "أنا سوني." in segs[1][1]

    path = bezier_mouse_path(100, 120, 880, 620, steps=24, seed=42)
    assert len(path) == 24
    assert path[-1] == (880, 620)
    assert any(120 < x < 860 and 140 < y < 600 for x, y in path[1:-1])

    cleaned, goal = extract_exec_goal_tag('تمام هبدأ <<EXEC_GOAL>>{"goal": "افتح كروم"}<</EXEC_GOAL>>')
    assert cleaned == "تمام هبدأ" and goal == "افتح كروم"

    honest = enforce_honest_execution_claims("خلاص فتحتلك كروم أهو!", prompt="افتحي كروم", agent_ran=False)
    assert "فتحتلك كروم أهو" not in honest

    monkeypatch.setattr("agent.cua._detect_generic_open_goal", lambda _g: "nonexistent_app_xyz")
    async def _fail_open(_action: str, _params: dict, _settings: SoonySettings) -> str:
        return "ملقيتش «nonexistent_app_xyz» متثبت على الجهاز حالياً."

    assert vm.agent is not None
    monkeypatch.setattr(vm.agent, "_run_single_step", _fail_open)
    fail_res = await vm.agent.execute_goal("افتحي nonexistent_app_xyz", SoonySettings())
    assert fail_res["ok"] is False

    # Topic change must release pending_clarification cleanly instead of hijacking unrelated chats
    from agent.reasoning import PendingClarification, resolve_clarification_reply

    pend = PendingClarification(
        id="c-1",
        original_goal="افتحي xyz",
        kind="missing_app_free",
        question="معندكش xyz",
        options=[{"id": "install_app", "label": "نزل xyz", "resolved_goal": "نزل xyz"}],
    )
    vm.agent.pending_clarification = pend
    assert resolve_clarification_reply(pend, "انتي اصلك ايه؟")["action"] == "none"
    vm.db.close()


@pytest.mark.asyncio
async def test_stop_speaking_aborts_bilingual_intro_before_segment_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading
    import time
    from router.llm_router import build_soony_bilingual_intro

    hub = EventHub()
    tts = TTSEngine(cache_dir=tmp_path, hub=hub)
    cfg = SoonySettings(tts_engine="edge", gemini_api_key="")
    synthesized_chunks: list[str] = []

    async def fake_synth_edge(chunk_text: str, settings: SoonySettings, gen_token: int | None = None):
        synthesized_chunks.append(chunk_text)
        sr = 24000
        # 0.30s PCM -> 10 chunks of 30ms inside _play_pcm
        pcm = (np.ones((int(sr * 0.30), 1), dtype=np.float32) * 0.1)
        return pcm, sr

    writes = 0
    stop_elapsed_ms: list[float] = []
    stop_recorded = threading.Event()

    class FakeStream:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def write(self, block):
            nonlocal writes
            writes += 1
            if writes == 2:
                t0 = time.perf_counter()
                tts.stop_speaking()
                stop_elapsed_ms.append((time.perf_counter() - t0) * 1000.0)
                stop_recorded.set()

    monkeypatch.setattr(tts, "_synthesize_edge_pcm", fake_synth_edge)
    monkeypatch.setattr("audio.tts.sd.OutputStream", lambda **kw: FakeStream(**kw))
    monkeypatch.setattr("audio.tts.sd.stop", lambda: None)

    intro_text = build_soony_bilingual_intro()
    ok = await tts.speak(intro_text, cfg)
    assert ok is False
    assert tts.is_speaking is False
    assert stop_recorded.wait(timeout=1.0)
    assert stop_elapsed_ms and stop_elapsed_ms[0] < 100.0
    # Segment 1 (English) aborted mid-stream (2 chunks out of 10); Arabic segment 2 must never be synthesized
    assert writes == 2
    assert len(synthesized_chunks) >= 1
    assert "Hey everyone" in synthesized_chunks[0]
    assert not any("\u0600" <= ch <= "\u06ff" for ch in "".join(synthesized_chunks))

    # _play_pcm must NOT clear _stop_flag once stop_speaking() was requested
    assert tts._play_pcm(np.zeros((480, 1), dtype=np.float32), 24000, allow_barge_in=False) is False


@pytest.mark.asyncio
async def test_stop_commands_via_chat_voice_and_multilingual_agent_triggers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import main as main_mod
    from agent.cua import _detect_download_or_install_goal, _detect_generic_open_goal

    assert is_stop_command("وقفي يا سوني") is True
    assert is_stop_command("stop talking") is True
    assert is_stop_command("cancel now") is True
    assert is_stop_command("arrête") is True
    assert is_stop_command("open chrome") is False

    # Multilingual CUA/voice agent triggers (EN/FR/ES/DE/TR)
    assert should_trigger_voice_agent("open chrome") is True
    assert should_trigger_voice_agent("ouvre word") is True
    assert should_trigger_voice_agent("abre calculadora") is True
    assert should_trigger_voice_agent("öffne notepad") is True
    assert should_trigger_voice_agent("hesap makinesini aç") is True
    assert should_trigger_voice_agent("what can you do?") is False
    assert should_trigger_voice_agent("qui es-tu ?") is False

    assert _detect_simple_app_open("open chrome") == "chrome"
    assert _detect_simple_app_open("ouvre word") == "word"
    assert _detect_simple_app_open("öffne notepad") == "notepad"
    assert _detect_generic_open_goal("abre calculadora") == "calculator"
    assert _detect_download_or_install_goal("install VLC") == ("install_app", "VLC")

    hub = EventHub(log_dir=tmp_path / "logs")
    mgr = SettingsManager(data_dir=tmp_path)
    db = SoonyDB(tmp_path / "stop_voice_chat.db")
    router = LLMRouter(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=SafetyGate(hub))
    vm = VoiceManager(mgr, hub, db, router, agent=agent)

    # 1. Voice direct intent stop command cancels active turn & running agent
    agent._running = True
    vm.tts._speaking.set()
    monkeypatch.setattr("audio.tts.sd.stop", lambda: None)
    direct = await vm.dispatch_direct_intent("وقفي يا سوني", mgr.current)
    assert direct is not None
    assert direct[1] == "soony-system" and direct[2] == "stopped"
    assert agent._cancel.is_set() is True
    assert vm.tts.is_speaking is False

    # 2. Voice turn pipeline stops immediately when transcript is a stop command
    vm._cancel_turn.clear()
    agent._cancel.clear()
    agent._running = True
    monkeypatch.setattr(
        vm.stt,
        "transcribe",
        lambda *_a, **_kw: asyncio.sleep(0, result="stop talking"),
    )
    monkeypatch.setattr(
        "audio.manager.check_screen_privacy",
        lambda *_a, **_kw: SimpleNamespace(allowed=False, reason="ok", active_process="", window_title=""),
    )
    t = np.linspace(0, 0.6, int(16000 * 0.6), endpoint=False)
    clip = (0.02 * np.sin(2 * np.pi * 600 * t)).astype(np.float32)
    cont = await vm._process_voice_turn_async(clip, is_retry_hint=False)
    assert cont is False
    assert agent._cancel.is_set() is True

    # 3. /chat stop command cancels active playback/agent without hitting LLM
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main_mod, "settings_mgr", mgr)
    monkeypatch.setattr(main_mod, "hub", hub)
    monkeypatch.setattr(main_mod, "db", db)
    monkeypatch.setattr(main_mod, "voice_mgr", vm)
    monkeypatch.setattr(main_mod, "cua_agent", agent)
    monkeypatch.setattr(vm, "start", lambda loop: None)
    monkeypatch.setattr(vm, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    async def fail_if_called(*_a, **_kw):
        raise AssertionError("router.generate must not be called for stop command")

    monkeypatch.setattr(main_mod.router, "generate", fail_if_called)
    with TestClient(main_mod.app) as client:
        r_ar = client.post("/chat", json={"prompt": "خلاص وقفي", "disable_screen": True})
        assert r_ar.status_code == 200
        d_ar = r_ar.json()
        assert d_ar.get("stopped") is True
        assert d_ar["message"]["model_used"] == "stopped"
        assert "وقفت" in d_ar["message"]["content"]

        r_en = client.post("/chat", json={"prompt": "stop talking", "disable_screen": True})
        assert r_en.status_code == 200
        d_en = r_en.json()
        assert d_en.get("stopped") is True
        assert "Stopped" in d_en["message"]["content"]

    db.close()


@pytest.mark.asyncio
async def test_arabic_only_wake_cues_and_valid_speech_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audio.manager import is_valid_spoken_transcript
    from audio.tts import DEFAULT_WAKE_CUES, ENGLISH_WAKE_CUES, detect_speech_language
    from audio.wake_word import detect_wake_language

    assert detect_wake_language("سوني") == "ar"
    assert detect_wake_language("يا سوني") == "ar"
    assert detect_wake_language("sony") == "ar"
    assert detect_wake_language("hey soony") == "en"
    assert detect_wake_language("hello sunny") == "en"

    hub = EventHub()
    tts = TTSEngine(cache_dir=tmp_path, hub=hub)
    mixed_variants = ["Hey, I'm here.", "معاك يا حبي", "جاهزة للشغل!", "What's up?"]
    for _ in range(10):
        ar_cue = tts.pick_wake_cue(mixed_variants, lang="ar")
        assert detect_speech_language(ar_cue) == "ar"
    en_cue = tts.pick_wake_cue(mixed_variants, lang="en")
    assert en_cue in mixed_variants or en_cue in ENGLISH_WAKE_CUES
    assert detect_speech_language(en_cue) != "ar"

    cfg = SoonySettings(gemini_api_key="", tts_engine="edge", wake_cue_variants=list(DEFAULT_WAKE_CUES[:2]))
    assert tts._cue_cache_key("معاك يا حبي", cfg) != ""
    stale_poison = tmp_path / "cue_deadbeef1234.wav"
    stale_poison.write_bytes(b"RIFF0000")
    v3_key = tts._cue_cache_key("معاك يا حبي", cfg)
    too_long_wav = tmp_path / f"cue_{v3_key}.wav"
    tts._write_wav(too_long_wav, np.zeros((24000 * 10, 1), dtype=np.float32), 24000)

    async def fake_edge_mp3(text: str, **_kw) -> bytes:
        return b"FAKE_MP3"

    monkeypatch.setattr(tts, "_synthesize_edge_mp3", fake_edge_mp3)
    monkeypatch.setattr(
        TTSEngine,
        "decode_audio_bytes",
        staticmethod(lambda *_a, **_kw: (np.ones((24000, 1), dtype=np.float32) * 0.1, 24000)),
    )
    await tts.warm_wake_cue(cfg)
    assert not stale_poison.exists()
    assert "معاك يا حبي" in tts._cue_cache
    assert 0.15 <= len(tts._cue_cache["معاك يا حبي"][0]) / 24000.0 <= 4.5

    assert is_valid_spoken_transcript("") is False
    assert is_valid_spoken_transcript("[SILENT]") is False
    assert is_valid_spoken_transcript("[NOISE]") is False
    assert is_valid_spoken_transcript("[unk]") is False
    assert is_valid_spoken_transcript("...") is False
    assert is_valid_spoken_transcript("امم") is False
    assert is_valid_spoken_transcript("ااا") is False
    assert is_valid_spoken_transcript("uh") is False
    assert is_valid_spoken_transcript("thank you for watching") is False
    assert is_valid_spoken_transcript("افتحي كروم") is True
    assert is_valid_spoken_transcript("hello soony") is True


def test_wake_confirmation_gate_rejects_background_arabic_speech(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import time
    from collections import deque

    db = SoonyDB(tmp_path / "wake_gate.db")
    hub = EventHub(log_dir=tmp_path / "logs")
    mgr = SettingsManager(data_dir=tmp_path)
    vm = VoiceManager(mgr, hub, db, LLMRouter(hub))
    cfg = mgr.current

    called: list[str] = []
    monkeypatch.setattr(vm, "_safe_run_conversation_session", lambda wake_lang="ar": called.append(wake_lang))
    monkeypatch.setattr(vm.stt, "is_whisper_ready", lambda *_a, **_kw: True)
    vm.stt._whisper_model = object()

    t_w = np.linspace(0, 0.03, 480, endpoint=False)
    speech_chunk = (0.08 * np.sin(2 * np.pi * 600 * t_w)).astype(np.float32)
    ring = deque([speech_chunk.copy() for _ in range(32)], maxlen=45)

    # In noisy_room_mode=True, Whisper confirmation rejects background Arabic speech
    cfg_noisy = cfg.model_copy(update={"noisy_room_mode": True})
    for fake_bg in ("يا رسول الله اليكم", "ولا يتمنوه أبداً", "سوف تتعلم بشكل مفتحة"):
        monkeypatch.setattr(vm, "_run_whisper_wake_check_sync", lambda *_a, txt=fake_bg, **_kw: txt)
        assert vm._handle_wake_candidate(deque(ring), "ar", cfg_noisy) is False
        assert vm._false_wake_cooldown_until > time.monotonic() - 0.5
        assert len(called) == 0

    monkeypatch.setattr(vm, "_run_whisper_wake_check_sync", lambda *_a, **_kw: "يا سوني قولي الساعة كام")
    assert vm._handle_wake_candidate(deque(ring), "ar", cfg_noisy) is True
    assert len(called) == 1

    # In normal mode (noisy_room_mode=False), wake accepts immediately without blocking on CPU Whisper
    def _boom_whisper(*_a, **_kw):
        raise AssertionError("CPU Whisper should not block normal-mode wake confirmation")

    monkeypatch.setattr(vm, "_run_whisper_wake_check_sync", _boom_whisper)
    vm._false_wake_cooldown_until = 0.0
    assert vm._handle_wake_candidate(deque(ring), "ar", cfg.model_copy(update={"noisy_room_mode": False})) is True
    assert len(called) == 2
    db.close()


def test_restored_soft_powerful_cairo_voice_config_and_loudness() -> None:
    from audio.tts import (
        _build_gemini_director_prompt,
        _build_gemini_tts_prompt,
        _build_live_tts_instruction,
        _detect_spoken_instruction_leak,
        _ordered_gemini_tts_models,
        _vocal_eq_gains,
        normalize_tts_loudness,
        polish_vocal_pcm,
    )

    ordered = _ordered_gemini_tts_models()
    assert ordered[:4] == (
        "gemini-3.8-flash-tts",
        "gemini-3.1-flash-tts-preview",
        "gemini-3.8-flash-lite-tts",
        "gemini-2.5-flash-preview-tts",
    )
    short_ar_models = _ordered_gemini_tts_models("معاك يا حبي")
    assert "gemini-3.8-flash-lite-tts" not in short_ar_models
    assert short_ar_models[0] == "gemini-3.8-flash-tts"
    assert "gemini-3.8-flash-lite-tts" in _ordered_gemini_tts_models("أهلاً يا محمد عامل إيه النهاردة؟")
    assert "gemini-3.8-flash-lite-tts" in _ordered_gemini_tts_models("Ready!")

    cfg = SoonySettings(gemini_tts_voice="Leda", voice_gender="female", voice_style="soft-lively")
    assert cfg.tts_rate == "+6%" and cfg.tts_pitch == "+2Hz" and cfg.tts_profile_ver == 3
    live_dir = _build_live_tts_instruction("أهلاً يا حبي، عامل إيه النهاردة؟", cfg)
    assert "Cairo" in live_dir
    assert "CRITICAL VOICE RULES" not in live_dir and "triple quotes" not in live_dir
    assert "H1-H2" not in live_dir and "220-235Hz" not in live_dir and "148 WPM" not in live_dir
    assert _detect_spoken_instruction_leak("Voice acting direction internal only") is True
    assert _detect_spoken_instruction_leak("أهلاً يا حبي، أنا سوني!") is False

    assert _build_gemini_tts_prompt("أهلاً يا حبي!", cfg) == "أهلاً يا حبي!"
    director = _build_gemini_director_prompt("أهلاً يا حبي، أنا سوني!", cfg)
    assert "# DIRECTOR'S NOTES" in director
    assert "Spoken Language: Everyday Cairo Egyptian Arabic (ar-EG), natural pronunciation." in director
    assert "Cairo Egyptian woman" in director
    assert "#### TRANSCRIPT\nأهلاً يا حبي، أنا سوني!" in director
    assert "H1-H2" not in director and "220-235Hz" not in director and "148 WPM" not in director

    sr = 24000
    quiet = (0.11 * np.sin(2 * np.pi * 280 * np.linspace(0, 0.3, int(sr * 0.3)))).astype(np.float32)
    leveled = normalize_tts_loudness(quiet)
    rms_out = float(np.sqrt(float(np.mean(leveled * leveled))))
    assert 0.15 <= rms_out <= 0.20

    # Active-speech RMS targeting ignores surrounding silence and preserves dynamic crest factor
    t_speech = np.linspace(0, 0.30, int(sr * 0.30), endpoint=False)
    env = np.where((t_speech >= 0.12) & (t_speech <= 0.15), 2.4, 1.0)
    speech_burst = (0.10 * env * np.sin(2 * np.pi * 260 * t_speech)).astype(np.float32)
    padded_burst = np.concatenate([np.zeros(int(sr * 0.25), dtype=np.float32), speech_burst, np.zeros(int(sr * 0.25), dtype=np.float32)])
    active_in = padded_burst[np.abs(padded_burst) > 0.01]
    crest_in = float(np.max(np.abs(padded_burst)) / np.sqrt(float(np.mean(active_in * active_in))))
    leveled_burst = normalize_tts_loudness(padded_burst)
    active_out = leveled_burst[np.abs(leveled_burst) > 0.01]
    active_rms_out = float(np.sqrt(float(np.mean(active_out * active_out))))
    overall_rms_out = float(np.sqrt(float(np.mean(leveled_burst * leveled_burst))))
    crest_out = float(np.max(np.abs(leveled_burst)) / active_rms_out)
    assert overall_rms_out < 0.13
    assert 0.16 <= active_rms_out <= 0.185
    assert abs(crest_out - crest_in) < 0.15
    assert float(np.max(np.abs(normalize_tts_loudness(padded_burst * 8.0)))) <= 0.96

    # polish_vocal_pcm boosts warmth band (150-350Hz) relative to nasal (1.6-3.4kHz) & sibilance (4.5-9kHz)
    t_eq = np.linspace(0, 0.40, int(sr * 0.40), endpoint=False)
    flat_tones = (
        0.12 * np.sin(2 * np.pi * 240.0 * t_eq)
        + 0.12 * np.sin(2 * np.pi * 2300.0 * t_eq)
        + 0.12 * np.sin(2 * np.pi * 6500.0 * t_eq)
    ).astype(np.float32)
    polished = polish_vocal_pcm(flat_tones, sample_rate=sr)
    assert polished.dtype == np.float32 and np.all(np.isfinite(polished))
    assert float(np.max(np.abs(polished))) <= 0.96
    freqs = np.fft.rfftfreq(polished.size, 1.0 / sr)
    mag_sq = np.abs(np.fft.rfft(polished)) ** 2
    warm_p = float(np.sum(mag_sq[(freqs >= 150.0) & (freqs <= 350.0)]))
    nasal_p = float(np.sum(mag_sq[(freqs >= 1600.0) & (freqs <= 3400.0)]))
    sib_p = float(np.sum(mag_sq[(freqs >= 4500.0) & (freqs <= 9000.0)]))
    assert warm_p > nasal_p * 1.35
    assert warm_p > sib_p * 1.45

    # _vocal_eq_gains keeps 1.2-3.5kHz consonant clarity crisp while trimming sub-80Hz rumble and >5.8kHz sibilance
    eq_probe = _vocal_eq_gains(np.array([40.0, 220.0, 1200.0, 2000.0, 2500.0, 3500.0, 8000.0]))
    assert float(eq_probe[0]) < 0.45
    assert float(eq_probe[1]) > 1.14
    assert all(float(g) >= 0.88 for g in eq_probe[2:6])
    assert float(eq_probe[6]) < 0.90


def test_tts_priority_order_and_legacy_rate_pitch_migration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import asyncio
    from audio.tts import TTSEngine

    v1_dir = tmp_path / "v1_legacy"
    v1_dir.mkdir()
    (v1_dir / "settings.json").write_text(
        '{"voice_gender": "female", "tts_rate": "+2%", "tts_pitch": "+2Hz"}',
        encoding="utf-8",
    )
    migrated = SettingsManager(data_dir=v1_dir).current
    assert migrated.tts_rate == "+6%" and migrated.tts_pitch == "+2Hz" and migrated.tts_profile_ver == 3

    v2_old_default = tmp_path / "v2_old_default"
    v2_old_default.mkdir()
    (v2_old_default / "settings.json").write_text(
        '{"voice_gender": "female", "tts_rate": "-3%", "tts_pitch": "-2Hz", "tts_profile_ver": 2}',
        encoding="utf-8",
    )
    migrated_v2 = SettingsManager(data_dir=v2_old_default).current
    assert migrated_v2.tts_rate == "+6%" and migrated_v2.tts_pitch == "+2Hz" and migrated_v2.tts_profile_ver == 3

    v3_custom = tmp_path / "v3_custom"
    v3_custom.mkdir()
    (v3_custom / "settings.json").write_text(
        '{"voice_gender": "female", "tts_rate": "-3%", "tts_pitch": "-2Hz", "tts_profile_ver": 3}',
        encoding="utf-8",
    )
    preserved = SettingsManager(data_dir=v3_custom).current
    assert preserved.tts_rate == "-3%" and preserved.tts_pitch == "-2Hz" and preserved.tts_profile_ver == 3

    v3_edited = tmp_path / "v3_edited"
    v3_edited.mkdir()
    (v3_edited / "settings.json").write_text(
        '{"voice_gender": "female", "tts_rate": "-6%", "tts_pitch": "+3Hz", "tts_profile_ver": 3}',
        encoding="utf-8",
    )
    preserved_edited = SettingsManager(data_dir=v3_edited).current
    assert preserved_edited.tts_rate == "-6%" and preserved_edited.tts_pitch == "+3Hz" and preserved_edited.tts_profile_ver == 3

    hub = EventHub(log_dir=tmp_path / "logs")
    tts = TTSEngine(hub=hub, cache_dir=tmp_path / "tts_cache")
    calls: list[str] = []

    async def fake_tts_stream(_text, _settings, **_kw):
        calls.append("tts")
        return True

    async def fake_live_stream(_text, _settings, **_kw):
        calls.append("live")
        return True

    monkeypatch.setattr(tts, "_speak_streamed_gemini", fake_tts_stream)
    monkeypatch.setattr(tts, "_speak_streamed_live_gemini", fake_live_stream)
    cfg = SoonySettings(gemini_api_key="AIzaDummyKeyForUnitTest", tts_engine="gemini")
    ok = asyncio.run(tts._speak_single_segment("أهلاً يا محمد!", cfg))
    assert ok is True
    assert calls == ["tts"]

    calls.clear()

    async def fail_tts_stream(_text, _settings, **_kw):
        calls.append("tts_fail")
        raise RuntimeError("tts busy")

    monkeypatch.setattr(tts, "_speak_streamed_gemini", fail_tts_stream)
    ok_backup = asyncio.run(tts._speak_single_segment("أهلاً يا محمد!", cfg))
    assert ok_backup is True
    assert calls == ["tts_fail", "live"]
    hub.close()


def test_tts_prosody_untruncated_splits_mood_and_edge_questions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from audio.tts import _detect_speech_mood

    long_story = "\n".join(
        [
            "الجملة الأولى دي طويلة كفاية علشان ما تتدمجش.",
            "الجملة التانية بتكمل الحكاية بهدوء شديد!",
            "الجملة التالتة بتسأل تحب نكمل دلوقتي؟",
            "الجملة الرابعة فيها تفاصيل واضحة عن الشغل.",
            "الجملة الخامسة بتوضح الخطوات واحدة واحدة.",
            "الجملة السادسة بتأكد إن الملفات كلها جاهزة.",
            "الجملة السابعة بتقول إن الصوت بقى دافي ورايق.",
            "الجملة الثامنة لسه مكملة من غير أي قطع.",
            "الجملة التاسعة والأخيرة وصلت كاملة تماماً.",
        ]
    )
    sentences = split_tts_sentences(long_story)
    assert len(sentences) == 9
    assert "التاسعة" in sentences[-1]

    # Single '!' or 'أهلاً' stays intimate/calm instead of announcer-enthusiastic
    greeting_mood = _detect_speech_mood("أهلاً يا محمد!")
    assert "enthusiastic" not in greeting_mood and "intimate" in greeting_mood

    calm_over_bang = _detect_speech_mood("أهلاً! متقلقش، أنا معاك براحة واحدة واحدة!")
    assert "calm" in calm_over_bang and "enthusiastic" not in calm_over_bang

    question_over_bang = _detect_speech_mood("أهلاً يا سيدي! تحب نبدأ بإيه دلوقتي؟")
    assert "curious" in question_over_bang and "enthusiastic" not in question_over_bang

    # _synthesize_edge_mp3 preserves both '?' and '؟' without flattening them to '.'
    captured: list[dict[str, str]] = []

    class FakeCommunicate:
        def __init__(self, text: str, voice: str, rate: str, pitch: str) -> None:
            captured.append({"text": text, "voice": voice, "rate": rate, "pitch": pitch})

        async def stream(self):
            yield {"type": "audio", "data": b"FAKE_EDGE_MP3"}

    monkeypatch.setattr("audio.tts.edge_tts.Communicate", FakeCommunicate)
    hub = EventHub(log_dir=tmp_path / "edge_q_logs")
    tts = TTSEngine(hub=hub, cache_dir=tmp_path / "edge_q_cache")
    mp3_out = asyncio.run(
        tts._synthesize_edge_mp3(
            "إزيك يا محمد؟؟ Ready to start?!",
            voice="ar-EG-SalmaNeural",
            rate="+6%",
            pitch="+2Hz",
        )
    )
    assert mp3_out == b"FAKE_EDGE_MP3"
    assert len(captured) == 1
    assert "؟" in captured[0]["text"] and "?" in captured[0]["text"]
    assert "؟؟" not in captured[0]["text"] and "??" not in captured[0]["text"]
    hub.close()


def test_tts_v3_wake_cue_quota_cooldown_ellipsis_and_engine_telemetry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import time
    from audio.tts import _format_egyptian_tts_text

    # 1. _format_egyptian_tts_text collapses '...' to Arabic comma pause for Edge while keeping Gemini intact
    edge_ellip = _format_egyptian_tts_text("أهلاً يا محمد... قولّي تحب نبدأ...", for_engine="edge")
    assert "..." not in edge_ellip
    assert "، قُولِي" in edge_ellip
    assert edge_ellip.endswith(".")
    gem_ellip = _format_egyptian_tts_text("أهلاً يا محمد... قولّي", for_engine="gemini")
    assert "..." in gem_ellip

    hub = EventHub(log_dir=tmp_path / "v3_logs")
    tts = TTSEngine(hub=hub, cache_dir=tmp_path / "v3_cache")
    assert tts.last_used_engine == "" and tts.last_used_model == ""

    # 2. _apply_model_cooldown cools 400/403 (1800s), 404/PerDay (3600s), 429/1008 (60s), ignoring false 4030
    before = time.monotonic()
    tts._apply_model_cooldown("m-400", RuntimeError("HTTP 400 INVALID_ARGUMENT"))
    tts._apply_model_cooldown("m-403", RuntimeError("HTTP 403 PERMISSION_DENIED"))
    tts._apply_model_cooldown("m-404", RuntimeError("404 NOT_FOUND"))
    tts._apply_model_cooldown("m-429", RuntimeError("429 RESOURCE_EXHAUSTED"))
    tts._apply_model_cooldown("m-safe", RuntimeError("custom code 4030"))
    assert 1750.0 <= tts._model_cooldowns["m-400"] - before <= 1810.0
    assert 1750.0 <= tts._model_cooldowns["m-403"] - before <= 1810.0
    assert 3550.0 <= tts._model_cooldowns["m-404"] - before <= 3610.0
    assert 50.0 <= tts._model_cooldowns["m-429"] - before <= 65.0
    assert "m-safe" not in tts._model_cooldowns

    # 3. warm_wake_cue hits bundled Gemini Voice Pack (0 Gemini & 0 Edge calls) for default cues,
    #    and falls back cleanly to Edge/Piper for custom phrases when Gemini API key is empty
    gem_calls: list[str] = []
    edge_calls: list[str] = []

    async def fail_if_gemini(*_a, **_kw):
        gem_calls.append("gemini")
        raise AssertionError("warm_wake_cue must not consume Gemini quota for bundled or keyless cues")

    async def fake_edge_cue(text: str, **_kw) -> bytes:
        edge_calls.append(text)
        return b"FAKE_MP3"

    monkeypatch.setattr(tts, "_synthesize_gemini_audio", fail_if_gemini)
    monkeypatch.setattr(tts, "_synthesize_live_gemini_audio", fail_if_gemini)
    monkeypatch.setattr(tts, "_synthesize_edge_mp3", fake_edge_cue)
    monkeypatch.setattr(
        TTSEngine,
        "decode_audio_bytes",
        staticmethod(lambda *_a, **_kw: (np.ones((24000, 1), dtype=np.float32) * 0.1, 24000)),
    )
    wake_cfg = SoonySettings(
        gemini_api_key="AIzaDummyKeyForUnitTest",
        tts_engine="auto",
        wake_cue_variants=["معاك يا حبي"],
    )
    asyncio.run(tts.warm_wake_cue(wake_cfg))
    assert gem_calls == []
    assert edge_calls == []
    assert "معاك يا حبي" in tts._cue_cache

    custom_cfg = SoonySettings(
        gemini_api_key="",
        tts_engine="auto",
        wake_cue_variants=["تحت أمرك يا فندم دلوقتي"],
    )
    asyncio.run(tts.warm_wake_cue(custom_cfg))
    assert gem_calls == []
    assert len(edge_calls) >= 1
    assert "تحت أمرك يا فندم دلوقتي" in tts._cue_cache

    # 4. last_used_engine and last_used_model record active Edge engine + model on speak()
    async def fake_edge_pcm(_text: str, _settings: SoonySettings, gen_token: int | None = None):
        return np.ones((2400, 1), dtype=np.float32) * 0.1, 24000

    monkeypatch.setattr(tts, "_synthesize_edge_pcm", fake_edge_pcm)
    monkeypatch.setattr(tts, "_play_pcm", lambda *_a, **_kw: True)
    ok = asyncio.run(tts.speak("أهلاً يا محمد!", SoonySettings(tts_engine="edge", gemini_api_key="")))
    assert ok is True
    assert tts.last_used_engine == "edge"
    assert tts.last_used_model == "ar-EG-SalmaNeural"

    monkeypatch.setattr(tts, "_play_pcm", lambda *_a, **_kw: False)
    ok_abort = asyncio.run(tts.speak("أهلاً يا محمد!", SoonySettings(tts_engine="edge", gemini_api_key="")))
    assert ok_abort is False
    assert tts.last_used_engine == "" and tts.last_used_model == ""
    hub.close()


def test_v1413_gendered_voices_cairo_acting_and_msa_bridges(tmp_path: Path) -> None:
    from audio.tts import (
        GEMINI_TTS_MALE_VOICES,
        GEMINI_TTS_VOICES,
        _build_gemini_director_prompt,
        _build_live_tts_instruction,
        _detect_spoken_instruction_leak,
        _format_egyptian_tts_text,
        _resolve_tts_voice,
    )

    female_names = [name for name, _ in GEMINI_TTS_VOICES]
    male_names = [name for name, _ in GEMINI_TTS_MALE_VOICES]
    assert "Leda" in female_names and "Achernar" in female_names
    assert "Pulcherrima" not in female_names
    assert male_names[:3] == ["Achird", "Puck", "Zubenelgenubi"]
    assert "Pulcherrima" in male_names
    assert "Kore" not in male_names and "Erinome" not in male_names

    # Regression for `"male" in "arabic-female"` substring bug + cross-gender voice fallback
    for legacy_wrong in ("Leda", "Kore", "Erinome"):
        male_cfg = SoonySettings(
            voice_gender="male",
            gemini_tts_voice=legacy_wrong,
            tts_voice="ar-EG-SalmaNeural",
            piper_voice_id="arabic-female",
        )
        assert _resolve_tts_voice(male_cfg) == ("Achird", "ar-EG-ShakirNeural", "arabic-kareem")

    male_puck_cfg = SoonySettings(voice_gender="male", gemini_tts_voice="Puck", piper_voice_id="arabic-female")
    assert _resolve_tts_voice(male_puck_cfg) == ("Puck", "ar-EG-ShakirNeural", "arabic-kareem")

    female_from_male_cfg = SoonySettings(
        voice_gender="female",
        gemini_tts_voice="Pulcherrima",
        tts_voice="ar-EG-ShakirNeural",
        piper_voice_id="arabic-kareem",
    )
    assert _resolve_tts_voice(female_from_male_cfg) == ("Leda", "ar-EG-SalmaNeural", "arabic-female")

    # SettingsManager._load heals misgendered legacy voices on load
    male_heal_dir = tmp_path / "heal_male"
    male_heal_dir.mkdir()
    (male_heal_dir / "settings.json").write_text(
        '{"voice_gender": "male", "gemini_tts_voice": "Kore", "tts_voice": "ar-EG-SalmaNeural", "piper_voice_id": "arabic-female"}',
        encoding="utf-8",
    )
    healed_male = SettingsManager(data_dir=male_heal_dir).current
    assert healed_male.gemini_tts_voice == "Achird"
    assert healed_male.tts_voice == "ar-EG-ShakirNeural"
    assert healed_male.piper_voice_id == "arabic-kareem"

    # Rich # AUDIO PROFILE / # SCENE / # DIRECTOR'S NOTES + Cairo phonetics for both genders + leak detection
    female_dir = _build_gemini_director_prompt("أهلاً يا محمد، عامل إيه؟", SoonySettings(voice_gender="female"))
    male_dir = _build_gemini_director_prompt("أهلاً يا محمد، عامل إيه؟", SoonySettings(voice_gender="male"))
    for prompt_txt in (female_dir, male_dir):
        assert "# AUDIO PROFILE: Soony" in prompt_txt
        assert "# SCENE" in prompt_txt
        assert "# DIRECTOR'S NOTES" in prompt_txt
        assert "ج" in prompt_txt and 'hard "g"' in prompt_txt
        assert "#### TRANSCRIPT\nأهلاً يا محمد، عامل إيه؟" in prompt_txt
        assert "H1-H2" not in prompt_txt and "220-235Hz" not in prompt_txt and "148 WPM" not in prompt_txt
    assert "Cairo Egyptian woman" in female_dir
    assert "Cairo Egyptian man" in male_dir

    female_live = _build_live_tts_instruction("عامل إيه؟", SoonySettings(voice_gender="female"))
    male_live = _build_live_tts_instruction("عامل إيه؟", SoonySettings(voice_gender="male"))
    assert "Cairo Egyptian woman" in female_live and "ج" in female_live and 'hard "g"' in female_live
    assert "Cairo Egyptian man" in male_live and "ج" in male_live and 'hard "g"' in male_live
    assert _detect_spoken_instruction_leak("# AUDIO PROFILE: Soony") is True

    # Edge glossary bridges standalone MSA phrases to Cairo colloquial while leaving Gemini plain text untouched
    msa_sample = "كيف حالك الآن؟ شكراً لك، حسناً لماذا أهلاً بك؟"
    edge_cairo = _format_egyptian_tts_text(msa_sample, for_engine="edge")
    assert "إِزَّيَّك" in edge_cairo
    assert "دِلْوَقْتِي" in edge_cairo
    assert "تِسْلَم" in edge_cairo
    assert "تَمَام" in edge_cairo
    assert "لِيه" in edge_cairo
    assert "أَهْلاً بِيْك" in edge_cairo
    assert _format_egyptian_tts_text(msa_sample, for_engine="gemini") == msa_sample


def test_v1415_unified_gemini_voice_pack_streaming_and_fast_turn_dispatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import inspect
    import queue as py_queue
    from audio.tts import TTSEngine, _format_egyptian_tts_text
    from audio.voice_pack import find_voice_pack_entry, get_voice_pack_status, load_voice_pack

    # 1. Bundled Gemini Voice Pack manifest.json ready=True & entries indexed cleanly
    vp_status = get_voice_pack_status()
    assert vp_status["ready"] is True
    assert vp_status["count"] >= 21
    pack = load_voice_pack()
    assert len(pack["entries"]) == vp_status["count"]
    assert find_voice_pack_entry("معاك يا حبي", gender="female") is not None
    assert find_voice_pack_entry("Hey! I'm here.", gender="female") is not None

    # 2. _cue_cache_key uses v10, purges stale cache files, and caches custom live Gemini cue once
    hub = EventHub(log_dir=tmp_path / "v1415_logs")
    cache_dir = tmp_path / "v1415_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    stale_cue = cache_dir / "cue_deadbeef0000.wav"
    stale_cue.write_bytes(b"RIFF0000")

    tts = TTSEngine(hub=hub, cache_dir=cache_dir)
    cfg = SoonySettings(gemini_api_key="AIzaDummyKey", tts_engine="auto", wake_cue_variants=["معاك يا حبي"])
    assert tts._cue_cache_key("معاك يا حبي", cfg) != tts._cue_cache_key("معاك يا حبي", SoonySettings(tts_engine="edge"))

    custom_phrase = "حاضر يا باشمهندس تحت أمرك"
    gem_synth_calls: list[str] = []

    async def fake_gem_audio(text: str, _settings: SoonySettings, **_kw):
        gem_synth_calls.append(text)
        return b"FAKE_WAV", "audio/L16;codec=pcm;rate=24000"

    monkeypatch.setattr(tts, "_synthesize_gemini_audio", fake_gem_audio)
    monkeypatch.setattr(
        TTSEngine,
        "decode_audio_bytes",
        staticmethod(lambda *_a, **_kw: (np.ones((12000, 1), dtype=np.float32) * 0.12, 24000)),
    )
    custom_cfg = SoonySettings(
        gemini_api_key="AIzaDummyKey",
        tts_engine="auto",
        wake_cue_variants=[custom_phrase],
        wake_cue_text=custom_phrase,
    )
    asyncio.run(tts.warm_wake_cue(custom_cfg))
    assert not stale_cue.exists()
    assert len(gem_synth_calls) == 1
    assert custom_phrase in tts._cue_cache

    # Second warm loads from persisted cue_*.wav without burning Gemini quota again
    asyncio.run(tts.warm_wake_cue(custom_cfg))
    assert len(gem_synth_calls) == 1

    # 3. 12ms prebuffer threshold starts playback on first ~15ms PCM chunk
    q_pcm: py_queue.Queue = py_queue.Queue()
    prebuf: list[np.ndarray] = []
    sr_box = [24000]
    play_err: list[Exception] = []
    started_players: list[int] = []
    raw_15ms = (np.ones(int(24000 * 0.015), dtype=np.int16) * 2000).tobytes()

    async def _probe_12ms_prebuffer() -> tuple[bool, int]:
        monkeypatch.setattr(
            tts,
            "_start_pcm_stream_player",
            lambda sr_b, aq, pe, gen_token=None: (started_players.append(sr_b[0]), asyncio.get_running_loop().create_future())[1],
        )
        _, _, started, fut = tts._enqueue_raw_pcm_bytes(
            raw_15ms,
            first_chunk=True,
            mime_type="audio/L16;codec=pcm;rate=24000",
            pending_byte=b"",
            sr_box=sr_box,
            prebuf=prebuf,
            audio_q=q_pcm,
            stream_started=False,
            player_fut=None,
            play_err=play_err,
            gen_token=tts._speak_gen,
        )
        q_item = q_pcm.get_nowait()
        return started and fut is not None, len(q_item)

    started_ok, q_frames = asyncio.run(_probe_12ms_prebuffer())
    assert started_ok is True
    assert started_players == [24000]
    assert q_frames == int(24000 * 0.015)
    assert prebuf == []

    # 4. Concurrent sentence-pipelined TTS via speak_streaming_sentences & _can_pipeline_gemini
    long_reply = (
        "أهلاً يا محمد دي الجملة الأولى الطويلة علشان نختبر التدفق الفوري للصوت. "
        "ودي الجملة التانية اللي بتتجهز في الخلفية من غير أي تأخير خالص."
    )
    assert tts._can_pipeline_gemini(long_reply, cfg) is True

    pipelined_calls: list[str] = []
    played_lengths: list[int] = []

    async def fake_pipeline_synth(text: str, _settings: SoonySettings, **_kw):
        pipelined_calls.append(text)
        return b"FAKE_WAV", "audio/L16;codec=pcm;rate=24000"

    monkeypatch.setattr(tts, "_synthesize_gemini_audio", fake_pipeline_synth)
    monkeypatch.setattr(tts, "_play_pcm", lambda pcm, *_a, **_kw: (played_lengths.append(len(pcm)), True)[1])

    async def _gen_sentences():
        yield "دي الجملة الأولى الجاهزة فوراً."
        yield "ودي الجملة التانية اللي وراها."

    stream_ok = asyncio.run(tts.speak_streaming_sentences(_gen_sentences(), cfg))
    assert stream_ok is True
    assert len(pipelined_calls) == 2
    assert len(played_lengths) == 2

    # 5. Configurable speech pause grace (default 1.8s, clamped 0.5..4.5s), cooldown <= 0.5 & action-first dispatch
    from audio.manager import _resolve_speech_pause_grace_sec

    assert SoonySettings().speech_pause_grace_sec == 1.8
    assert SoonySettings(speech_pause_grace_sec=0.1).speech_pause_grace_sec == 0.5
    assert SoonySettings(speech_pause_grace_sec=9.0).speech_pause_grace_sec == 4.5
    assert SoonySettings(speech_pause_grace_sec=True).speech_pause_grace_sec == 1.8
    assert SoonySettings(speech_pause_grace_sec="invalid").speech_pause_grace_sec == 1.8
    assert _resolve_speech_pause_grace_sec(SoonySettings(speech_pause_grace_sec=2.6)) == 2.6
    assert _resolve_speech_pause_grace_sec(object()) == 1.8

    src_loop = inspect.getsource(VoiceManager._run_conversation_session)
    assert "_resolve_speech_pause_grace_sec(settings)" in src_loop
    assert "silence_tail_sec=pause_grace_sec" in src_loop
    src_agent_notify = inspect.getsource(VoiceManager._run_agent_and_notify)
    m_cool = __import__("re").search(r"_post_task_wake_cooldown\s*=\s*time\.monotonic\(\)\s*\+\s*([0-9.]+)", src_agent_notify)
    assert m_cool is not None and float(m_cool.group(1)) <= 0.5

    vm_db = SoonyDB(tmp_path / "vm_fast.db")
    vm_agent = ComputerUseAgent(hub=hub, router=LLMRouter(hub), safety=SafetyGate(hub))
    vm = VoiceManager(SettingsManager(data_dir=tmp_path), hub, vm_db, LLMRouter(hub), agent=vm_agent)
    assert should_trigger_voice_agent("اعملي تقرير عن المبيعات") is True
    assert should_trigger_voice_agent("شغل الاختبارات") is True
    assert should_trigger_voice_agent("هات صناديق انستابوكس") is True
    assert should_trigger_voice_agent("يعني إيه Docker؟") is False
    assert should_trigger_voice_agent("اشرحلي الفرق بين HTTP و HTTPS") is False

    add_res = asyncio.run(vm.dispatch_direct_intent("أضف مهمة مراجعة الكود", cfg))
    assert add_res is not None and add_res[1] == "local-workspace" and "مراجعة الكود" in add_res[0]
    list_res = asyncio.run(vm.dispatch_direct_intent("اعرض المهام المفتوحة", cfg))
    assert list_res is not None and list_res[1] == "local-workspace" and "مراجعة الكود" in list_res[0]
    lic_res = asyncio.run(vm.dispatch_direct_intent("حالة التفعيل", cfg))
    assert lic_res is not None and lic_res[1] == "soony-skills" and lic_res[2] == "license.status"

    vm_db.close()
    hub.close()


@pytest.mark.asyncio
async def test_v1416_voice_agent_continuation_and_long_research_triggers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = SoonySettings(gemini_api_key="", outputs_dir=str(tmp_path), allowed_directories=[str(tmp_path)])
    for cmd in (
        "كملي على البحث اللي فات",
        "زودي 30 صفحة على ملف الذكاء الاصطناعي",
        "اعملي بحث 70 صفحة عن الطاقة المتجددة في مصر",
        "extend the previous research by 25 pages",
    ):
        assert should_trigger_voice_agent(cmd) is True, f"Expected voice agent trigger for: {cmd}"

    hub = EventHub()
    agent = ComputerUseAgent(hub=hub, router=LLMRouter(hub), safety=SafetyGate(hub))
    vm_db = SoonyDB(tmp_path / "vm_v1416.db")
    vm = VoiceManager(SettingsManager(data_dir=tmp_path), hub, vm_db, LLMRouter(hub), agent=agent)

    executed_goals: list[str] = []

    async def fake_execute_goal(goal: str, _cfg: SoonySettings) -> dict[str, object]:
        executed_goals.append(goal)
        return {"ok": True, "steps": [f"تم استكمال/تنفيذ: {goal}"], "output_path": str(tmp_path / "out.docx")}

    monkeypatch.setattr(agent, "execute_goal", fake_execute_goal)

    for cmd in (
        "كملي على البحث اللي فات",
        "زودي 30 صفحة على ملف الذكاء الاصطناعي",
        "اعملي بحث 70 صفحة عن الطاقة المتجددة",
    ):
        res = await vm.dispatch_direct_intent(cmd, cfg)
        assert res is not None
        assert res[1] == "soony-agent", f"Expected soony-agent route (not blocking skill/chat) for: {cmd}"
    await asyncio.sleep(0.05)
    assert len(executed_goals) == 3

    vm_db.close()
    hub.close()


def test_v1417_speech_pause_grace_keeps_mid_sentence_pause_in_one_clip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = SettingsManager(data_dir=tmp_path)
    mgr.update({"mic_gain": 1.6, "speech_pause_grace_sec": 1.8})
    hub = EventHub()
    db = SoonyDB(tmp_path / "pause_grace_v1417.db")
    vm = VoiceManager(mgr, hub, db, LLMRouter(hub))
    vm._noise_floor = 0.002

    phases: list[tuple[str, str]] = []
    orig_set_phase = hub.set_phase
    monkeypatch.setattr(
        hub,
        "set_phase",
        lambda phase, detail="": (phases.append((phase, detail)), orig_set_phase(phase, detail))[1],
    )

    t = np.linspace(0, 0.03, 480, endpoint=False)
    voice_frame = (0.035 * np.sin(2 * np.pi * 240 * t)).astype(np.float32)
    silence_frame = np.zeros(480, dtype=np.float32)

    import threading

    def _feed_frames(frames: list[np.ndarray]) -> None:
        for fr in frames:
            vm._frame_queue.put(fr, timeout=5.0)

    # First sentence (18 frames = 0.54s) -> 0.72s pause (24 frames > legacy 0.24s, < 1.8s grace) -> continuation (18 frames) -> final tail (64 frames = 1.92s)
    stream_frames = [voice_frame] * 18 + [silence_frame] * 24 + [voice_frame] * 18 + [silence_frame] * 64
    feeder = threading.Thread(target=_feed_frames, args=(stream_frames,), daemon=True)
    feeder.start()

    clip = vm._record_utterance(
        start_timeout_sec=2.0,
        silence_tail_sec=mgr.current.speech_pause_grace_sec,
        max_record_sec=10.0,
    )
    feeder.join(timeout=2.0)
    assert clip is not None
    # Both sentences + mid-sentence 0.72s pause captured in ONE clip
    assert clip.size >= 60 * 480
    part1 = clip[4 * 480 : 16 * 480]
    mid_pause = clip[22 * 480 : 38 * 480]
    part2 = clip[44 * 480 : 58 * 480]
    assert float(np.sqrt(np.mean(part1 * part1))) > 0.02
    assert float(np.sqrt(np.mean(mid_pause * mid_pause))) < 0.002
    assert float(np.sqrt(np.mean(part2 * part2))) > 0.02

    assert ("listening", "مستنيك لو هتكمل كلام...") in phases
    assert ("listening", "في انتظار طلبك...") in phases

    # Contrast: legacy 0.24s tail cuts off before part 2 arrives
    while not vm._frame_queue.empty():
        vm._frame_queue.get_nowait()
    vm._noise_floor = 0.002
    feeder2 = threading.Thread(target=_feed_frames, args=(stream_frames,), daemon=True)
    feeder2.start()

    short_clip = vm._record_utterance(start_timeout_sec=2.0, silence_tail_sec=0.24, max_record_sec=10.0)
    feeder2.join(timeout=2.0)
    assert short_clip is not None
    assert short_clip.size < 35 * 480

    db.close()
    hub.close()


@pytest.mark.asyncio
async def test_v1417_stt_whisper_preserve_hallucinations_and_groq_no_speech_filter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace
    from audio.stt import (
        EGYPTIAN_BILINGUAL_STT_PROMPT,
        STTEngine,
        _extract_groq_transcript,
        _highpass_80hz_vectorized,
        _is_garbage_transcript,
    )
    from audio.vad import subtract_speaker_echo
    from audio.manager import is_valid_spoken_transcript

    sr = 16000
    t = np.linspace(0, 1.2, int(sr * 1.2), endpoint=False)
    dc_plus_hum = 0.02 + 0.004 * np.sin(2 * np.pi * 60.0 * t)
    whisper_burst = np.zeros_like(t)
    speech_mask = (t >= 0.25) & (t <= 0.95)
    whisper_burst[speech_mask] = (
        0.007 * np.sin(2 * np.pi * 420.0 * t[speech_mask])
        + 0.004 * np.sin(2 * np.pi * 880.0 * t[speech_mask])
    )
    whisper_sig = (dc_plus_hum + whisper_burst).astype(np.float32)

    cleaned, has_speech = preprocess_speech_audio(whisper_sig, sample_rate=sr, noisy_room=True)
    assert has_speech is True
    assert cleaned.dtype == np.float32
    assert np.all(np.isfinite(cleaned))
    assert abs(float(np.mean(cleaned))) < 0.005
    noise_rms = float(np.sqrt(np.mean(cleaned[int(sr * 0.03) : int(sr * 0.20)] ** 2)))
    speech_rms = float(np.sqrt(np.mean(cleaned[int(sr * 0.35) : int(sr * 0.85)] ** 2)))
    assert speech_rms >= 0.05
    assert speech_rms > noise_rms * 2.5

    pure_dc_and_low_hum = (0.02 + 0.001 * np.sin(2 * np.pi * 40.0 * t)).astype(np.float32)
    _, hum_has_speech = preprocess_speech_audio(pure_dc_and_low_hum, sample_rate=sr, noisy_room=True)
    assert hum_has_speech is False
    hp_60hz = _highpass_80hz_vectorized((0.004 * np.sin(2 * np.pi * 60.0 * t)).astype(np.float32), sr)
    assert float(np.sqrt(np.mean(hp_60hz * hp_60hz))) < 0.0015

    # Echo canceller handles silence and NaN/Inf cleanly without spikes
    noisy_nan = np.array([np.nan, np.inf] + [0.0] * 478, dtype=np.float32)
    ref_wave = (0.2 * np.sin(2 * np.pi * 300.0 * np.linspace(0, 0.06, 960, endpoint=False))).astype(np.float32)
    echo_clean = subtract_speaker_echo(noisy_nan, ref_wave)
    assert echo_clean.dtype == np.float32
    assert np.all(np.isfinite(echo_clean))
    assert float(np.max(np.abs(echo_clean))) == 0.0

    # Hallucinations, silence tags, prompt echoes, and 4x+ repetitions must be rejected
    bad_transcripts = [
        "",
        "...",
        "شكرا لمشاهدتكم",
        "اشترك بالقناة",
        "سبسكرايب",
        "thanks for watching!",
        "[SILENT]",
        "[صمت]",
        "سوني، soony.",
        "اللهجة المصرية القاهرية المخلوطة بالإنجليزي",
        "يا يا يا يا",
        "hello hello hello hello",
        "لالالالا",
    ]
    for bad in bad_transcripts:
        assert _is_garbage_transcript(bad) is True, f"Expected garbage rejection for: {bad!r}"
        assert is_valid_spoken_transcript(bad) is False

    for good in (
        "افتح جوجل كروم وابحث عن Python",
        "سوني افتح VS Code",
        "ممكن توضحلي الفرق بين HTTP و HTTPS",
    ):
        assert _is_garbage_transcript(good) is False
        assert is_valid_spoken_transcript(good) is True

    # Groq verbose_json segment filtering (no_speech_prob > 0.72 & avg_logprob < -1.15, etc.)
    assert _extract_groq_transcript(
        {
            "text": "كلام مشبوه",
            "segments": [{"text": "كلام مشبوه", "no_speech_prob": 0.79, "avg_logprob": -1.32, "compression_ratio": 1.1}],
        }
    ) == ""
    assert _extract_groq_transcript(
        {
            "text": "صمت طويل",
            "segments": [{"text": "صمت طويل", "no_speech_prob": 0.91, "avg_logprob": -0.40, "compression_ratio": 1.0}],
        }
    ) == ""
    assert _extract_groq_transcript(
        {
            "text": "شكرا لمشاهدتكم",
            "segments": [{"text": "شكرا لمشاهدتكم", "no_speech_prob": 0.05, "avg_logprob": -0.20, "compression_ratio": 1.1}],
        }
    ) == ""
    assert _extract_groq_transcript(
        {
            "text": "هلوسة افتح الوورد",
            "segments": [
                {"text": "همهمة", "no_speech_prob": 0.82, "avg_logprob": -1.40, "compression_ratio": 1.1},
                {"text": "افتح الوورد", "no_speech_prob": 0.08, "avg_logprob": -0.25, "compression_ratio": 1.1},
            ],
        }
    ) == "افتح الوورد"

    posted_groq: dict[str, object] = {}

    class _FakeGroqResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "text": "شكرا لمشاهدتكم",
                "segments": [
                    {"text": "شكرا لمشاهدتكم", "no_speech_prob": 0.78, "avg_logprob": -1.25, "compression_ratio": 1.2}
                ],
            }

    class _FakeAsyncClient:
        def __init__(self, **_kw) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def post(self, url: str, **kwargs):
            posted_groq["url"] = url
            posted_groq["data"] = kwargs.get("data")
            return _FakeGroqResp()

    monkeypatch.setattr("audio.stt.httpx.AsyncClient", _FakeAsyncClient)
    hub = EventHub()
    stt = STTEngine(hub=hub)
    cfg_groq = SoonySettings(gemini_api_key="", groq_api_key="gsk_dummy")
    groq_out = await stt._transcribe_groq(b"RIFF0000", cfg_groq)
    assert groq_out == ""
    assert posted_groq["data"]["prompt"] == EGYPTIAN_BILINGUAL_STT_PROMPT
    assert posted_groq["data"]["response_format"] == "verbose_json"

    # VoiceManager never forwards hallucinations or [SILENT] guesses to LLM/agent
    mgr = SettingsManager(data_dir=tmp_path)
    mgr.update({"gemini_api_key": "", "voice_reply_enabled": False})
    db = SoonyDB(tmp_path / "no_guess_v1417.db")
    router = LLMRouter(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=SafetyGate(hub))
    vm = VoiceManager(mgr, hub, db, router, agent=agent)

    called_llm = False

    async def fail_generate(*_a, **_kw):
        nonlocal called_llm
        called_llm = True
        raise AssertionError("LLM must not be called on hallucination/silence")

    async def fail_dispatch(*_a, **_kw):
        raise AssertionError("Agent dispatch must not be called on hallucination/silence")

    monkeypatch.setattr(router, "generate", fail_generate)
    monkeypatch.setattr(vm, "dispatch_direct_intent", fail_dispatch)
    monkeypatch.setattr(vm.stt, "transcribe", lambda *_a, **_kw: asyncio.sleep(0, result="شكرا لمشاهدتكم"))
    monkeypatch.setattr(
        "audio.manager.check_screen_privacy",
        lambda *_a, **_kw: SimpleNamespace(allowed=False, reason="ok", active_process="", window_title=""),
    )

    clip_speech = (0.04 * np.sin(2 * np.pi * 260.0 * np.linspace(0, 0.5, 8000, endpoint=False))).astype(np.float32)
    res_halluc = await vm._process_voice_turn_async(clip_speech, is_retry_hint=False)
    assert res_halluc is False
    assert called_llm is False

    # Also test 1-call voice clip returning [SILENT] -> discarded without calling router.generate
    mgr.update({"gemini_api_key": "fake-key"})
    monkeypatch.setattr(
        router,
        "generate_from_voice_clip",
        lambda **_kw: asyncio.sleep(0, result=("", SimpleNamespace(text="", provider="gemini"))),
    )
    res_silent = await vm._process_voice_turn_async(clip_speech, is_retry_hint=False)
    assert res_silent is False
    assert called_llm is False

    db.close()
    hub.close()


def test_v1417_tts_egyptian_pronunciation_deharsh_and_v10_cache(tmp_path: Path) -> None:
    import inspect
    from audio.tts import (
        TTSEngine,
        _build_gemini_director_prompt,
        _detect_spoken_instruction_leak,
        _format_egyptian_tts_text,
        _soft_deharsh_hf,
        polish_vocal_pcm,
    )

    # Preserve v11 cache key versioning
    src_key = inspect.getsource(TTSEngine._cue_cache_key)
    assert "v11|" in src_key

    # Egyptian pronunciation + breath pauses + tech acronyms + prefix separation
    msa_bridge = "لا أعرف إذا كان هناك حل، بالطبع بكل سرور!"
    edge_text = _format_egyptian_tts_text(msa_bridge, for_engine="edge")
    assert "مَعْرَفْش" in edge_text
    assert "طَبْعاً" in edge_text
    assert "مِنْ عَيْنَيَّا" in edge_text

    glued_tech = _format_egyptian_tts_text("شغل الAPI بPython الساعة 10:30 (بسرعة) — كله تمام", for_engine="piper")
    assert "10:30" in glued_tech
    assert "إِيه بِي آي" in glued_tech
    assert "بَايثُون" in glued_tech
    assert "(" not in glued_tech and ")" not in glued_tech

    gemini_paused = _format_egyptian_tts_text("افتح التقرير (بتاع المبيعات) دلوقتي.", for_engine="gemini")
    assert "(" not in gemini_paused and "، " in gemini_paused

    for gender in ("female", "male"):
        dir_prompt = _build_gemini_director_prompt("شغلي الـ API على GitHub.", SoonySettings(voice_gender=gender))
        assert "Pacing & Breath:" in dir_prompt
        assert "Code-Switching:" in dir_prompt
    assert _detect_spoken_instruction_leak("تمام يا محمد هفتح الملف دلوقتي.") is False
    assert _detect_spoken_instruction_leak("# DIRECTOR'S NOTES") is True

    # polish_vocal_pcm & _soft_deharsh_hf remove DC, tame HF sibilant spikes, and remain bounded [-0.96, 0.96]
    sr = 24000
    t = np.linspace(0, 0.3, int(sr * 0.3), endpoint=False)
    harsh = (0.04 + 0.25 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    harsh[1000] = 0.95
    harsh[1001] = -0.95
    deharshed = _soft_deharsh_hf(harsh, hf_thresh=0.22, ratio=0.35)
    assert abs(float(deharshed[1001])) < 0.95
    polished = polish_vocal_pcm(harsh, sample_rate=sr)
    assert np.all(np.isfinite(polished))
    assert float(np.max(np.abs(polished))) <= 0.961
    assert abs(float(np.mean(polished))) < 0.02


def test_v1419_tts_clean_text_only_and_instant_wake_while_busy(tmp_path: Path, monkeypatch) -> None:
    import inspect
    from collections import deque
    from audio.tts import TTSEngine, _resolve_tts_voice, _strip_ai_instructions_for_speech

    # 1. Gemini TTS sends clean stripped text only (no # AUDIO PROFILE / Audio performance direction) and passes text to _resolve_tts_voice
    stream_src = inspect.getsource(TTSEngine._speak_streamed_gemini)
    synth_src = inspect.getsource(TTSEngine._synthesize_gemini_audio)
    for src in (stream_src, synth_src):
        assert "_build_gemini_director_prompt" not in src
        assert "_build_gemini_tts_prompt" in src
        assert "_resolve_tts_voice(settings, text=" in src
    assert "v11|" in inspect.getsource(TTSEngine._cue_cache_key)

    leaked_sample = (
        "# AUDIO PROFILE: Soony\n"
        "# DIRECTOR'S NOTES\n"
        "Audio performance direction: warm Cairo voice\n"
        "#### TRANSCRIPT\n"
        "أهلاً يا محمد، إزيك النهاردة؟"
    )
    cleaned = _strip_ai_instructions_for_speech(leaked_sample)
    assert "AUDIO PROFILE" not in cleaned
    assert "DIRECTOR" not in cleaned
    assert "Audio performance" not in cleaned
    assert "أهلاً يا محمد" in cleaned

    cfg = SoonySettings()
    assert _resolve_tts_voice(cfg, text="Hello world, how are you?")[1].startswith("en-")
    assert _resolve_tts_voice(cfg, text="أهلاً بك يا صديقي")[1] == "ar-EG-SalmaNeural"

    # 2. Instant wake works in normal mode without CPU Whisper and even while agent is busy (cancels active agent cleanly)
    hub = EventHub()
    db = SoonyDB(tmp_path / "wake_busy_v1419.db")
    mgr = SettingsManager(tmp_path)
    mgr.update({"noisy_room_mode": False})
    cancelled_agent: list[bool] = []
    started_sessions: list[str] = []

    class _FakeBusyAgent:
        is_running = True

        def cancel(self) -> None:
            self.is_running = False
            cancelled_agent.append(True)

    fake_agent = _FakeBusyAgent()
    vm = VoiceManager(mgr, hub, db, LLMRouter(hub), agent=fake_agent)  # type: ignore[arg-type]
    vm._agent_task_active = True
    monkeypatch.setattr(vm, "_safe_run_conversation_session", lambda wake_lang="ar": started_sessions.append(wake_lang))
    monkeypatch.setattr(vm, "_run_whisper_wake_check_sync", lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("no cpu whisper")))

    t_w = np.linspace(0, 0.03, 480, endpoint=False)
    speech_chunk = (0.08 * np.sin(2 * np.pi * 600 * t_w)).astype(np.float32)
    ring = deque([speech_chunk.copy() for _ in range(32)], maxlen=45)

    assert vm._handle_wake_candidate(deque(ring), "ar", mgr.current) is True
    assert len(cancelled_agent) == 1
    assert vm._agent_task_active is False
    assert started_sessions == ["ar"]

    db.close()
    hub.close()


@pytest.mark.asyncio
async def test_v1420_strict_full_name_wake_and_anti_hallucination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v1.4.20: Proves strict full-name-only wake matching, zero duplicate _grammar_recognizer,
    no single-partial misfire, and silent rejection of knocks/noise/fillers without calling router.generate.
    """
    import json
    from types import SimpleNamespace
    from audio.wake_word import LocalWakeWordDetector, matches_wake_phrase

    cfg = SoonySettings()

    # 1. Reject half-names & ambiguous lookalikes
    rejected_phrases = (
        "سون",
        "سني",
        "ثواني",
        "استنى",
        "sunny",
        "so knee",
        "su ni",
        "the weather is sunny",
    )
    for bad in rejected_phrases:
        assert matches_wake_phrase(bad, cfg.wake_variants) is False, f"Should reject ambiguous wake: {bad!r}"

    # 2. Accept ONLY full name forms
    accepted_phrases = ("سوني", "يا سوني", "Soony", "Hey Soony")
    for good in accepted_phrases:
        assert matches_wake_phrase(good, cfg.wake_variants) is True, f"Should accept full wake: {good!r}"

    # 3. No duplicate _grammar_recognizer, and single unstable partial must NOT trigger wake
    hub = EventHub(log_dir=tmp_path / "logs")
    det = LocalWakeWordDetector(models_dir=tmp_path / "models", hub=hub)
    assert det._grammar_recognizer is None

    class _FakeKaldiRecognizer:
        def __init__(self, partials: list[str]) -> None:
            self._partials = list(partials)
            self._idx = 0

        def AcceptWaveform(self, _data: bytes) -> bool:
            return False

        def PartialResult(self) -> str:
            val = self._partials[min(self._idx, len(self._partials) - 1)]
            self._idx += 1
            return json.dumps({"partial": val})

        def Result(self) -> str:
            return json.dumps({"text": ""})

        def FinalResult(self) -> str:
            return json.dumps({"text": ""})

        def Reset(self) -> None:
            pass

    # Single unstable partial followed by empty/different text must NOT wake
    det._recognizer = _FakeKaldiRecognizer(["سوني", "كلام تاني", ""])  # type: ignore[assignment]
    pcm_chunk = (np.ones(960, dtype=np.int16) * 500).tobytes()
    triggered = False
    for _ in range(12):
        if det.feed_int16(pcm_chunk, cfg.wake_variants):
            triggered = True
    assert triggered is False
    assert det._grammar_recognizer is None

    # 4. Silent rejection of desk knocks (<300 Hz thump), ambient noise/silence, and fillers without hitting router.generate
    mgr = SettingsManager(data_dir=tmp_path)
    mgr.update({"gemini_api_key": "fake-key", "voice_reply_enabled": True})
    db = SoonyDB(tmp_path / "anti_halluc.db")
    router = LLMRouter(hub)
    vm = VoiceManager(mgr, hub, db, router)

    async def _fail_router(*_a, **_kw):
        raise AssertionError("router.generate / generate_from_voice_clip must NOT be called for knocks, noise, or fillers")

    monkeypatch.setattr(router, "generate", _fail_router)
    monkeypatch.setattr(router, "generate_from_voice_clip", _fail_router)
    monkeypatch.setattr(
        "audio.manager.check_screen_privacy",
        lambda *_a, **_kw: SimpleNamespace(allowed=False, reason="ok", active_process="", window_title=""),
    )

    # 4a. Low-frequency desk knock (90 Hz thump, outside 300-3400 Hz speech band)
    t_knock = np.linspace(0, 0.5, int(16000 * 0.5), endpoint=False)
    knock_clip = (0.05 * np.sin(2 * np.pi * 90 * t_knock)).astype(np.float32)
    assert await vm._process_voice_turn_async(knock_clip, is_retry_hint=False) is False

    # 4b. Very quiet room noise / silence
    noise_clip = (0.0004 * np.sin(2 * np.pi * 600 * t_knock)).astype(np.float32)
    assert await vm._process_voice_turn_async(noise_clip, is_retry_hint=False) is False

    # 4c. Filler utterance ("اه" / "امم" / "uh") after speech band check -> silently rejected by STT filler filter without calling router.generate
    from audio.stt import _is_garbage_transcript

    t_speech = np.linspace(0, 0.6, int(16000 * 0.6), endpoint=False)
    speech_clip = (0.03 * np.sin(2 * np.pi * 650 * t_speech)).astype(np.float32)
    mgr.update({"gemini_api_key": ""})
    monkeypatch.setattr(vm.stt, "transcribe", lambda *_a, **_kw: asyncio.sleep(0, result=""))
    # Directly verify STT's own filler filter rejects "اه", "امم", "uh", "um", etc.
    for filler in ("اه", "آه", "امم", "هم", "يعني", "بس", "uh", "um", "hmm", "a"):
        assert _is_garbage_transcript(filler) is True, f"STT must reject filler {filler!r}"
    assert _is_garbage_transcript("افتح كروم") is False
    assert await vm._process_voice_turn_async(speech_clip, is_retry_hint=False) is False

    db.close()
    hub.close()


@pytest.mark.asyncio
async def test_v1421_local_mic_control_commands_handled_without_cua(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audio.manager import match_mic_control_command

    assert match_mic_control_command("افتحي المايك") == "unmute"
    assert match_mic_control_command("اقفلي المايك") == "mute"
    assert match_mic_control_command("unmute mic") == "unmute"
    assert match_mic_control_command("mute the microphone") == "mute"
    assert should_trigger_voice_agent("افتحي المايك") is False
    assert should_trigger_voice_agent("اقفلي المايك") is False

    hub = EventHub(log_dir=tmp_path / "logs")
    mgr = SettingsManager(data_dir=tmp_path)
    mgr.update({"mic_muted": True})
    db = SoonyDB(tmp_path / "mic_control.db")
    router = LLMRouter(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=SafetyGate(hub))
    vm = VoiceManager(mgr, hub, db, router, agent=agent)

    async def _fail_agent(*_a, **_kw):
        raise AssertionError("CUA screen agent must NOT be launched for local mic control commands")

    monkeypatch.setattr(agent, "execute_goal", _fail_agent)

    # Unmute mic locally
    res_unmute = await vm.dispatch_direct_intent("افتحي المايك", mgr.current)
    assert res_unmute is not None
    assert res_unmute[1] == "soony-system" and res_unmute[2] == "mic-unmute"
    assert mgr.current.mic_muted is False

    # Mute mic locally
    res_mute = await vm.dispatch_direct_intent("اقفلي المايك", mgr.current)
    assert res_mute is not None
    assert res_mute[1] == "soony-system" and res_mute[2] == "mic-mute"
    assert mgr.current.mic_muted is True

    db.close()
    hub.close()








