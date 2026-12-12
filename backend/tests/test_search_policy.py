import pytest

from agent.search_policy import SearchDecision, decide_search


@pytest.mark.parametrize(
    "text",
    [
        "ابحث عن الربح",
        "ابحثي عن سعر الدولار",
        "دور في النت",
        "دوّر على الموضوع",
        "قوليلي الحقيقة",
        "search the web for latest news",
        "look it up",
        "هل ده صح",
        "اتأكد إن ده صح",
        "سعر الدولار النهاردة",
        "حالة الطقس بكرة",
        "آخر الأخبار",
        "نتيجة المباراة اليوم",
        "current bitcoin price",
        "right now",
    ],
)
def test_allowed_true_cases(text):
    decision = decide_search(text)
    assert isinstance(decision, SearchDecision)
    assert decision.allowed is True


@pytest.mark.parametrize(
    "text",
    [
        "السلام عليكم",
        "ازيك",
        "انتي مين",
        "مين عملك",
        "افتح الملف",
        "اقفل التطبيق",
        "فين الفولدر",
        "اكتب لي كود بايثون",
        "٢ + ٢ كام",
        "ترجم الجملة دي",
        "رأيك إيه",
        "اكتب لي قصة",
    ],
)
def test_allowed_false_cases(text):
    decision = decide_search(text)
    assert decision.allowed is False


def test_bare_interrogative_denied_alone():
    assert decide_search("كام").allowed is False
    assert decide_search("مين").allowed is False
    assert decide_search("فين").allowed is False


def test_bare_interrogative_with_live_word_allowed():
    assert decide_search("سعر الدولار كام النهاردة").allowed is True


def test_fact_check_on_checkable_assertion():
    decision = decide_search("هل ده صح")
    assert decision.allowed is True
    assert decision.fact_check is True


def test_fact_check_false_for_plain_live_query():
    decision = decide_search("سعر الدولار النهاردة")
    assert decision.allowed is True
    assert decision.fact_check is False


def test_no_search_for_chit_chat():
    decision = decide_search("السلام عليكم")
    assert decision.allowed is False
    assert decision.fact_check is False


def test_normalization_variants_do_not_crash():
    # ى/ي and ة/ه normalisation paths are exercised via decide_search smoke.
    for text in ["أهلاً بك", "مرحبا", "إيه الأخبار الآن"]:
        decision = decide_search(text)
        assert isinstance(decision, SearchDecision)
