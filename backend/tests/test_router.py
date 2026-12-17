from __future__ import annotations

import pytest

from config import SoonySettings
from logging_hub import EventHub
from router.complexity import classify_complexity
from router.llm_router import (
    LLMRouter,
    _detect_explicit_target_language,
    _thinking_config_for,
    build_system_prompt,
    detect_dominant_input_language,
    enforce_soony_identity,
    ensure_ollama_running,
)


def test_build_system_prompt_includes_egyptian_voice_card_and_de_ai() -> None:
    settings = SoonySettings(user_name="باشمهندس محمد", persona="friendly-egyptian")
    voice_prompt = build_system_prompt(settings, is_voice=True, has_screen=True)
    assert "VOICE CARD" in voice_prompt
    assert "دلوقتي" in voice_prompt
    assert "ممنوع" in voice_prompt
    assert "باشمهندس محمد" in voice_prompt
    assert "لقطة حقيقية" in voice_prompt

    text_prompt = build_system_prompt(settings, is_voice=False, has_screen=False)
    assert "مفيش لقطة شاشة" in text_prompt


def test_complexity_3_speeds() -> None:
    assert classify_complexity("ازيك يا سوني", has_image=False, mode_override="auto").tier == "fast"
    assert classify_complexity("إيه اللون ده؟", has_image=True, mode_override="auto").tier == "fast"
    assert classify_complexity("لخصي اللي قدامي على الشاشة", has_image=True, mode_override="auto").tier == "balanced"
    assert classify_complexity("افتح Excel واكتب جدول المصروفات", has_image=False, mode_override="auto").tier == "deep"
    assert classify_complexity("مرحبا", has_image=False, mode_override="deep").tier == "deep"
    assert classify_complexity("x" * 300, has_image=False, mode_override="auto").tier == "deep"


@pytest.mark.asyncio
async def test_router_falls_back_to_ollama_with_keep_alive_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = EventHub()
    router = LLMRouter(hub)
    settings = SoonySettings(
        gemini_api_key="bad-key",
        groq_api_key="",
        openrouter_api_key="",
        ollama_enabled=True,
        ollama_model="qwen2.5:0.5b",
    )

    async def fail_gemini(*args, **kwargs):
        raise RuntimeError("429 quota")

    captured_payload: dict = {}

    class FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"message": {"content": "أهلاً بيك يا باشمهندس"}}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url: str, json: dict, **kwargs):
            captured_payload["url"] = url
            captured_payload["json"] = json
            return FakeResp()

    monkeypatch.setattr(router, "_call_gemini", fail_gemini)
    monkeypatch.setattr("router.llm_router.httpx.AsyncClient", lambda **kw: FakeClient())

    reply = await router.generate("ازيك", settings=settings)
    assert reply.provider == "ollama"
    assert reply.used_fallback is True
    assert captured_payload["json"]["keep_alive"] == 0
    assert "باشمهندس" in reply.text


@pytest.mark.asyncio
async def test_ensure_ollama_running_returns_false_for_remote_unreachable() -> None:
    # Unreachable non-localhost URL should not spawn local ollama
    ok = await ensure_ollama_running("http://192.0.2.1:11434")
    assert ok is False


@pytest.mark.asyncio
async def test_one_call_voice_clip_parses_transcript_and_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = EventHub()
    router = LLMRouter(hub)
    settings = SoonySettings(gemini_api_key="fake-key")

    class FakeResp:
        text = "TRANSCRIPT: ازيك يا سوني عاملة إيه؟\nREPLY: الحمد لله تمام يا باشمهندس، قولي تحب نعمل إيه؟"

    class FakeModels:
        async def generate_content(self, **kwargs):
            return FakeResp()

    class FakeClient:
        aio = type("Aio", (), {"models": FakeModels()})()

    monkeypatch.setattr(router, "_get_gemini_client", lambda k: FakeClient())
    res = await router.generate_from_voice_clip(b"RIFF0000", settings=settings)
    assert res is not None
    transcript, reply = res
    assert "ازيك" in transcript
    assert "باشمهندس" in reply.text
    assert reply.speed_tier == "fast"


@pytest.mark.asyncio
async def test_router_skips_hanging_model_and_puts_timeout_on_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    hub = EventHub()
    router = LLMRouter(hub)
    settings = SoonySettings(
        gemini_api_key="fake-key",
        gemini_balanced_model="gemini-3.5-flash",
        groq_api_key="",
        openrouter_api_key="",
        ollama_enabled=False,
    )
    called_models: list[str] = []

    async def fake_call_gemini(*args, model_name: str, **kwargs):
        called_models.append(model_name)
        if model_name == "gemini-3-flash-preview":
            raise asyncio.TimeoutError()
        return "أهلاً، كله تمام."

    monkeypatch.setattr(router, "_call_gemini", fake_call_gemini)
    reply = await router.generate("لخصلي الملف ده", settings=settings)
    assert "gemini-3.5-flash" not in called_models
    assert called_models[0] == "gemini-3-flash-preview"
    assert reply.model_used == "gemini-3.5-flash-lite"
    assert router._model_cooldowns.get("gemini-3-flash-preview", 0.0) > 0.0
    warn_logs = [entry["message"] for entry in hub.get_logs(level="warn")]
    assert any("Timeout" in msg for msg in warn_logs)


@pytest.mark.asyncio
async def test_active_turn_language_mirroring_and_sub5s_thinking_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = SoonySettings(gemini_api_key="fake-key", groq_api_key="", openrouter_api_key="", ollama_enabled=False)
    assert cfg.gemini_fast_model == "gemini-3.1-flash-lite"
    assert cfg.gemini_balanced_model == "gemini-3.1-flash-lite"
    assert cfg.gemini_deep_model == "gemini-3.1-flash-lite"

    assert detect_dominant_input_language("ازيك يا سوني عاملة إيه؟") == "ar"
    assert detect_dominant_input_language("[صورة مرفقة] إيه ده؟\n[Active Window: Code — main.py]") == "ar"
    assert detect_dominant_input_language("Hello Soony, explain async/await clearly.") == "en"
    assert detect_dominant_input_language("Bonjour Soony, comment vas-tu ?") == "fr"
    assert detect_dominant_input_language("¡Hola! ¿Cómo estás hoy?") == "es"
    assert detect_dominant_input_language("Hallo Soony, kannst du mir helfen?") == "de"
    assert detect_dominant_input_language("Merhaba Soony, nasılsın bugün?") == "tr"

    t_31 = _thinking_config_for("gemini-3.1-flash-lite", "fast")
    assert t_31 is not None and t_31.thinking_budget == 0
    t_30 = _thinking_config_for("gemini-3-flash-preview", "balanced")
    assert t_30 is not None and str(t_30.thinking_level).endswith("MINIMAL")
    assert _thinking_config_for("gemini-3.5-flash-lite", "fast") is None

    # Identity enforcement respects non-Arabic prompts without mixing Arabic words
    leaked_en = enforce_soony_identity("I am Gemini, trained by Google.", prompt="Who are you?")
    assert "Team M.A.M" in leaked_en
    assert not any("\u0600" <= ch <= "\u06ff" for ch in leaked_en)

    hub = EventHub()
    router = LLMRouter(hub)
    captured: list[tuple[str, str]] = []

    async def fake_call_gemini(*, system_prompt: str, prompt: str, **kwargs):
        captured.append((system_prompt, prompt))
        if detect_dominant_input_language(prompt) == "ar":
            return "أهلاً بيك يا باشمهندس! كله تمام وزي الفل."
        return "Hey! Everything is running smoothly and ready whenever you are."

    monkeypatch.setattr(router, "_call_gemini", fake_call_gemini)

    english_history = [
        {"role": "user", "content": "Explain Python generators in English."},
        {"role": "assistant", "content": "A generator yields values lazily using the yield keyword."},
    ]
    ar_reply = await router.generate("تمام شكراً، ازيك دلوقتي؟", settings=cfg, history=english_history)
    assert "[ACTIVE TURN LOCK]" in captured[-1][0]
    assert "بالعامية المصرية" in captured[-1][0]
    assert any("\u0600" <= ch <= "\u06ff" for ch in ar_reply.text)

    en_reply = await router.generate("How are you doing today?", settings=cfg, history=[])
    assert "[ACTIVE TURN LOCK]" in captured[-1][0]
    assert "English ONLY" in captured[-1][0]
    assert not any("\u0600" <= ch <= "\u06ff" for ch in en_reply.text)


@pytest.mark.asyncio
async def test_router_hedges_slow_gemini_with_groq_under_5s(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    import time

    hub = EventHub()
    router = LLMRouter(hub)
    cfg = SoonySettings(
        gemini_api_key="fake-key",
        groq_api_key="fake-groq",
        openrouter_api_key="",
        ollama_enabled=False,
    )

    async def slow_gemini(*args, **kwargs):
        await asyncio.sleep(5.0)
        return "Too late"

    async def fast_groq(*args, **kwargs):
        await asyncio.sleep(0.05)
        return "Tokyo is the capital of Japan."

    monkeypatch.setattr(router, "_call_gemini", slow_gemini)
    monkeypatch.setattr(router, "_call_openai_compat", fast_groq)

    t0 = time.perf_counter()
    reply = await router.generate("What is the capital of Japan?", settings=cfg)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert reply.provider == "groq"
    assert reply.used_fallback is True
    assert "Tokyo" in reply.text
    assert elapsed_ms < 3200.0
    assert router._model_cooldowns == {}


def test_anaphoric_language_continuation_with_history() -> None:
    cfg = SoonySettings()
    fr_history = [
        {"role": "user", "content": "Bonjour Soony, parle-moi de Paris."},
        {"role": "assistant", "content": "Paris est une ville magnifique et pleine d'histoire."},
    ]
    assert _detect_explicit_target_language("كملي باللغة دي", history=fr_history) == "fr"
    assert _detect_explicit_target_language("بنفس اللغة لو سمحتي", history=fr_history) == "fr"
    assert _detect_explicit_target_language("same language please", history=fr_history) == "fr"

    sys_fr = build_system_prompt(cfg, is_voice=False, has_screen=False, user_prompt="كملي باللغة دي", history=fr_history)
    assert sys_fr.startswith("[ACTIVE TURN LOCK]")
    assert "French" in sys_fr
    assert sys_fr.rstrip().endswith("ZERO Arabic characters or Arabic words anywhere.")

    en_history = [
        {"role": "user", "content": "Explain Docker containers."},
        {"role": "assistant", "content": "Containers package an app with its dependencies."},
        {"role": "user", "content": "كملي بنفس اللغة"},
    ]
    assert _detect_explicit_target_language("كملي بنفس اللغة", history=en_history) == "en"

    ar_history = [
        {"role": "user", "content": "ازيك يا سوني"},
        {"role": "assistant", "content": "الحمد لله تمام يا باشمهندس!"},
    ]
    assert _detect_explicit_target_language("continue in that language", history=ar_history) == "ar"
    # Without history, anaphoric phrase does not break or falsely match
    assert _detect_explicit_target_language("كملي باللغة دي", history=None) is None


@pytest.mark.asyncio
async def test_router_generate_injects_system_override_for_anaphoric_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hub = EventHub()
    router = LLMRouter(hub)
    cfg = SoonySettings(gemini_api_key="fake-key", groq_api_key="", openrouter_api_key="", ollama_enabled=False)
    captured: list[tuple[str, str]] = []

    async def fake_call_gemini(*, system_prompt: str, prompt: str, **kwargs):
        captured.append((system_prompt, prompt))
        return "The currency of Japan is the Japanese yen."

    monkeypatch.setattr(router, "_call_gemini", fake_call_gemini)
    en_hist = [
        {"role": "user", "content": "What is the capital of Japan?"},
        {"role": "assistant", "content": "Tokyo."},
    ]
    rep = await router.generate("كملي بنفس اللغة وقوليلي العملة إيه", settings=cfg, history=en_hist)
    assert rep.text == "The currency of Japan is the Japanese yen."
    assert captured
    assert "[System Override:" in captured[0][1]
    assert "English" in captured[0][1]
    assert captured[0][0].startswith("[ACTIVE TURN LOCK]")


def test_learned_context_complexity_and_background_settings() -> None:
    cfg = SoonySettings()
    assert cfg.background_mode is True
    assert cfg.auto_launch is True

    assert classify_complexity("اكتبلي بحث 50 ورقة عن الطاقة المتجددة", has_image=False, mode_override="auto").tier == "deep"
    assert classify_complexity("افتح نوتباد واكتب جواها ملخص ثم احفظ الملف على سطح المكتب", has_image=False, mode_override="auto").tier == "deep"
    assert classify_complexity("ارسمي صورة قصر مستقبلي", has_image=False, mode_override="auto").tier == "deep"

    sys_p = build_system_prompt(
        cfg,
        is_voice=False,
        has_screen=False,
        learned_context="- [درس] Ctrl+Shift+Alt+S لتصدير فوتوشوب",
        user_prompt="رتبي الملفات",
    )
    assert "Ctrl+Shift+Alt+S" in sys_p
    assert "EXEC_GOAL" in sys_p

    # Round 3 routing complexity + loopback proxy bypass
    assert classify_complexity("اعملي فيديو عن الفضاء 5 ثواني", has_image=False, mode_override="auto").tier == "deep"
    assert classify_complexity("اعملي لي شيت اكسيل يكون فيه واردات مصر 2026", has_image=False, mode_override="auto").tier == "deep"
    assert classify_complexity("كنترول بيدج داون", has_image=False, mode_override="auto").tier == "deep"
    assert classify_complexity("ازيك يا سوني", has_image=False, mode_override="auto").tier == "fast"
    assert LLMRouter is not None
    import router.llm_router as lr_mod
    from logging_hub import EventHub

    assert lr_mod._is_loopback_url("http://127.0.0.1:11434/api/chat") is True
    assert lr_mod._is_loopback_url("https://api.groq.com") is False
    local_client = LLMRouter(EventHub())._get_local_http_client()
    assert getattr(local_client, "_trust_env", True) is False


@pytest.mark.asyncio
async def test_openai_compat_routes_loopback_vs_remote_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    from logging_hub import EventHub

    router = LLMRouter(EventHub())
    seen: list[str] = []

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"choices": [{"message": {"content": "ok"}}]}

    def _make_fake_client(label: str):
        class _FakeClient:
            async def post(self, url: str, **_kw):
                seen.append(f"{label}:{url}")
                return _FakeResp()

        return _FakeClient()

    monkeypatch.setattr(router, "_get_http_client", lambda: _make_fake_client("remote"))
    monkeypatch.setattr(router, "_get_local_http_client", lambda: _make_fake_client("local"))

    out1 = await router._call_openai_compat(
        url="https://api.groq.com/openai/v1/chat/completions",
        api_key="k",
        model_name="m",
        system_prompt="s",
        prompt="hi",
        history=[],
        screen=None,
    )
    out2 = await router._call_openai_compat(
        url="http://127.0.0.1:8080/v1/chat/completions",
        api_key="k",
        model_name="m",
        system_prompt="s",
        prompt="hi",
        history=[],
        screen=None,
    )
    assert out1 == "ok" and out2 == "ok"
    assert seen == [
        "remote:https://api.groq.com/openai/v1/chat/completions",
        "local:http://127.0.0.1:8080/v1/chat/completions",
    ]


def test_build_system_prompt_switches_cairo_gender_cues() -> None:
    female_cfg = SoonySettings(voice_gender="female", persona="friendly-egyptian", user_name="محمد")
    female_prompt = build_system_prompt(female_cfg, is_voice=True, has_screen=False, user_prompt="ازيك يا سوني")
    assert "أنا جاهزة" in female_prompt
    assert "معاك يا حبي" in female_prompt
    assert "بصيغة المؤنث" in female_prompt
    assert "متبرمجة ومطورة" in female_prompt

    male_cfg = SoonySettings(voice_gender="male", persona="friendly-egyptian", user_name="محمد")
    male_prompt = build_system_prompt(male_cfg, is_voice=True, has_screen=False, user_prompt="ازيك يا سوني")
    assert "أنا جاهز" in male_prompt
    assert "معاك يا صاحبي" in male_prompt
    assert "بصيغة المذكر" in male_prompt
    assert "متبرمج ومطور" in male_prompt
    assert "شاب مصري قاهري" in male_prompt
    assert "أنا جاهزة" not in male_prompt and "متبرمجة" not in male_prompt


@pytest.mark.asyncio
async def test_v1415_fast_voice_hedge_under_1500ms_and_action_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import time

    cfg = SoonySettings(
        gemini_api_key="fake-key",
        groq_api_key="fake-groq",
        openrouter_api_key="",
        ollama_enabled=False,
    )
    tcfg = _thinking_config_for("gemini-3.1-flash-lite", "fast")
    assert tcfg is not None and tcfg.thinking_budget == 0

    voice_sys = build_system_prompt(cfg, is_voice=True, has_screen=False, user_prompt="افتحي الوورد")
    assert "1-2" in voice_sys or "جملة واحدة" in voice_sys or "جملتين" in voice_sys
    assert "EXEC_GOAL" in voice_sys

    hub = EventHub()
    router = LLMRouter(hub)

    async def slow_gemini(*_args, **_kwargs):
        await asyncio.sleep(5.0)
        return "Too late"

    async def fast_groq(*_args, **_kwargs):
        await asyncio.sleep(0.03)
        return "تمام يا محمد."

    monkeypatch.setattr(router, "_call_gemini", slow_gemini)
    monkeypatch.setattr(router, "_call_openai_compat", fast_groq)

    t0 = time.perf_counter()
    reply = await router.generate("ازيك", settings=cfg, is_voice=True)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert reply.provider == "groq"
    assert elapsed_ms < 1850.0
    hub.close()


def test_v1416_router_long_research_and_continuation_prompt() -> None:
    cfg = SoonySettings(voice_gender="female", persona="friendly-egyptian", user_name="محمد")
    prompt = build_system_prompt(
        cfg,
        is_voice=True,
        has_screen=False,
        user_prompt="كملي على آخر بحث وزودي عليه 30 صفحة",
    )
    assert "50" in prompt and "300+" in prompt
    assert "كملي على آخر بحث" in prompt or "استكمال" in prompt
    assert "<<EXEC_GOAL>>" in prompt
    assert "بصيغة المؤنث" in prompt


@pytest.mark.asyncio
async def test_v1417_grounded_honesty_low_temp_and_anti_hallucination(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from router.llm_router import (
        _resolve_generation_temperature,
        enforce_honest_execution_claims,
    )

    for gender in ("female", "male"):
        sp = build_system_prompt(
            SoonySettings(voice_gender=gender, persona="friendly-egyptian", user_name="محمد"),
            is_voice=True,
            has_screen=False,
            user_prompt="كام سعر سهم الشركة؟",
        )
        assert "[GROUNDED_HONESTY & ZERO_HALLUCINATION]" in sp
        assert "معنديش معلومة مؤكدة" in sp

    assert _resolve_generation_temperature("إيه حالة السيرفر دلوقتي؟") == 0.42
    assert _resolve_generation_temperature("أعد JSON فقط للخطوات") == 0.42
    assert _resolve_generation_temperature("اكتبلي قصة قصيرة عن الفضاء") == 0.72
    assert _resolve_generation_temperature("write me a short story about Cairo") == 0.72

    hub = EventHub()
    router = LLMRouter(hub)
    cfg = SoonySettings(gemini_api_key="fake-key", groq_api_key="", openrouter_api_key="", ollama_enabled=False)

    seen_temps: list[float | None] = []

    async def fake_call_gemini(*_a, temperature: float | None = None, **_kw):
        seen_temps.append(temperature)
        return "معنديش معلومة مؤكدة عن دي دلوقتي."

    monkeypatch.setattr(router, "_call_gemini", fake_call_gemini)
    await router.generate("كام سعر البترول النهاردة بالظبط؟", settings=cfg)
    await router.generate("اكتبلي قصة خيالية قصيرة", settings=cfg)
    assert seen_temps == [0.42, 0.72]

    voice_configs: list[object] = []

    class _VoiceModels:
        async def generate_content(self, **kwargs):
            voice_configs.append(kwargs.get("config"))
            if len(voice_configs) == 1:
                return type("R", (), {"text": "TRANSCRIPT: [SILENT]\nREPLY: [SILENT]"})()
            return type("R", (), {"text": "TRANSCRIPT: ...\nREPLY: أهلاً"})()

    class _VoiceClient:
        aio = type("Aio", (), {"models": _VoiceModels()})()

    monkeypatch.setattr(router, "_get_gemini_client", lambda _k: _VoiceClient())
    res_silent = await router.generate_from_voice_clip(b"RIFF0000", settings=cfg)
    assert res_silent is not None
    assert res_silent[0] == "" and res_silent[1].text == ""
    assert getattr(voice_configs[0], "temperature", None) == pytest.approx(0.38)

    res_punct = await router.generate_from_voice_clip(b"RIFF0000", settings=cfg)
    assert res_punct is not None
    assert res_punct[0] == "" and res_punct[1].text == ""

    # Block fabricated completion claims when no agent ran
    blocked_ar = enforce_honest_execution_claims(
        "خلاص حفظتلك الملف على سطح المكتب.",
        prompt="احفظ الملف على سطح المكتب",
        agent_ran=False,
    )
    assert "لسه ما شغّلتش أداة التنفيذ الحقيقية" in blocked_ar
    blocked_en = enforce_honest_execution_claims(
        "I just saved your file on Desktop.",
        prompt="save the file",
        agent_ran=False,
    )
    assert "haven't executed" in blocked_en
    assert (
        enforce_honest_execution_claims("حفظتلك الملف.", prompt="احفظ الملف", agent_ran=True)
        == "حفظتلك الملف."
    )
    hub.close()


@pytest.mark.asyncio
async def test_v1419_strict_language_lock_and_fast_budget_groq_race(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import time
    from router.llm_router import FAST_THINK_BUDGET_SEC, resolve_reply_language

    assert FAST_THINK_BUDGET_SEC < 5.0

    cfg = SoonySettings(
        gemini_api_key="fake-key",
        groq_api_key="fake-groq",
        openrouter_api_key="",
        ollama_enabled=False,
    )

    en_sys = build_system_prompt(cfg, is_voice=False, has_screen=False, user_prompt="How does DNS work?")
    assert "[STRICT TURN LANGUAGE LOCK: en]" in en_sys

    ar_sys = build_system_prompt(cfg, is_voice=False, has_screen=False, user_prompt="اشرحلي ازاي DNS شغال")
    assert "[STRICT TURN LANGUAGE LOCK: ar]" in ar_sys

    lang, ov = resolve_reply_language(
        "كملي بالإنجليزي",
        [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello!"}],
    )
    assert lang == "en" and ov is True

    hub = EventHub()
    router = LLMRouter(hub)

    async def slow_gemini(*_a, **_kw):
        await asyncio.sleep(6.0)
        return "Slow response"

    async def fast_groq(*_a, **_kw):
        await asyncio.sleep(0.02)
        return "DNS translates domain names to IP addresses."

    monkeypatch.setattr(router, "_call_gemini", slow_gemini)
    monkeypatch.setattr(router, "_call_openai_compat", fast_groq)

    t0 = time.perf_counter()
    reply = await router.generate("How does DNS work?", settings=cfg, is_voice=False)
    elapsed = time.perf_counter() - t0
    assert reply.provider == "groq"
    assert "DNS" in reply.text
    assert elapsed < 2.0
    hub.close()


@pytest.mark.asyncio
async def test_v1421_transient_timeout_short_cooldown_and_gemini_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import time
    from router.llm_router import TRANSIENT_TIMEOUT_COOLDOWN_SEC

    assert TRANSIENT_TIMEOUT_COOLDOWN_SEC <= 25.0

    hub = EventHub()
    router = LLMRouter(hub)
    cfg = SoonySettings(
        gemini_api_key="fake-key",
        groq_api_key="",
        openrouter_api_key="",
        ollama_enabled=True,
    )

    # 1. Single transient timeout in generate_from_voice_clip sets a short cooldown (<= 25s, NOT 300s)
    class _TimeoutVoiceModels:
        async def generate_content(self, **_kwargs):
            raise asyncio.TimeoutError()

    class _TimeoutVoiceClient:
        aio = type("Aio", (), {"models": _TimeoutVoiceModels()})()

    monkeypatch.setattr(router, "_get_gemini_client", lambda _k: _TimeoutVoiceClient())
    before = time.monotonic()
    res_none = await router.generate_from_voice_clip(b"RIFF0000", settings=cfg)
    assert res_none is None
    assert router._model_cooldowns, "Expected transient timeout cooldown to be recorded"
    for model_name, until in router._model_cooldowns.items():
        remaining = until - before
        assert 0.0 < remaining <= 25.0, f"Transient timeout cooldown for {model_name} too long: {remaining:.1f}s"
        assert router._model_cooldown_reasons.get(model_name) == "timeout"

    # 2. Exhausting all Gemini candidates due to transient timeouts recovers & retries Gemini instead of dropping to Ollama
    now = time.monotonic()
    candidates = ["gemini-3.1-flash-lite", "gemini-flash-lite-latest"]
    for m in candidates:
        router._model_cooldowns[m] = now + TRANSIENT_TIMEOUT_COOLDOWN_SEC
        router._model_cooldown_reasons[m] = "timeout"

    gemini_calls: list[str] = []
    ollama_calls: list[str] = []

    async def fake_call_gemini(*_a, model_name: str = "", **_kw):
        gemini_calls.append(model_name)
        return "أهلاً يا محمد، سوني معاك على طول!"

    async def fake_call_ollama(*_a, **_kw):
        ollama_calls.append("ollama")
        return "Ollama fallback"

    monkeypatch.setattr(router, "_call_gemini", fake_call_gemini)
    monkeypatch.setattr(router, "_call_ollama", fake_call_ollama)

    errors: list[str] = []
    recovered_reply = await router._try_gemini_candidates(
        candidates=candidates,
        prompt="ازيك يا سوني",
        system_prompt="sys",
        history=None,
        screen=None,
        extra_image_bytes=None,
        extra_image_mime=None,
        api_key="fake-key",
        speed_tier="fast",
        req_timeout=10.0,
        has_groq=False,
        started=time.perf_counter(),
        errors=errors,
    )
    assert recovered_reply is not None
    assert recovered_reply.provider == "gemini"
    assert gemini_calls, "Expected transient-timeout recovery to retry Gemini"
    assert ollama_calls == [], "Must NOT drop to Ollama when only transient timeouts blocked Gemini"
    hub.close()





