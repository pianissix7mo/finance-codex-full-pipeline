import importlib.util
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "scripts" / "tts_normalization.py"
spec = importlib.util.spec_from_file_location("tts_normalization", MODULE)
tts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tts)


def test_power_energy_and_technical_units():
    assert tts.normalize_mixed_tts_text("433MW") == "四百三十三兆瓦"
    assert tts.normalize_mixed_tts_text("3.59GW") == "三点五九吉瓦"
    assert tts.normalize_mixed_tts_text("2.7GWh") == "二点七吉瓦时"
    assert tts.normalize_mixed_tts_text("32GB 5nm 100Mbps") == "三十二吉字节 五纳米 一百兆比特每秒"


def test_finance_percent_currency_and_ranges():
    assert tts.normalize_mixed_tts_text("25bps") == "二十五个基点"
    assert tts.normalize_mixed_tts_text("0.25%") == "百分之零点二五"
    assert tts.normalize_mixed_tts_text("8-10%") == "百分之八到百分之十"
    assert tts.normalize_mixed_tts_text("$4B") == "四十亿美元"
    assert tts.normalize_mixed_tts_text("$500M") == "五亿美元"
    assert tts.normalize_mixed_tts_text("$1.2T") == "一点二万亿美元"
    assert tts.normalize_mixed_tts_text("CAD 1,300") == "一千三百加元"


def test_chinese_financial_scale_amounts_are_spoken_as_full_cardinals():
    assert tts.normalize_mixed_tts_text("846万亿美元") == "八百四十六万亿美元"
    assert tts.normalize_mixed_tts_text("846 万亿美元") == "八百四十六万亿美元"
    assert tts.normalize_mixed_tts_text("1,234.5亿美元") == "一千二百三十四点五亿美元"
    assert tts.normalize_mixed_tts_text("2000万美元") == "二千万美元"
    assert tts.normalize_mixed_tts_text("2026年、846万亿美元、RTX5090") == "二零二六年、八百四十六万亿美元、RTX 五零九零"
    assert tts.normalize_mixed_tts_text("八百四十六万亿美元") == "八百四十六万亿美元"
    assert tts.normalize_mixed_tts_text("3-5万") == "3-5万"


def test_chinese_financial_scale_reaches_fish_request_without_changing_display():
    import sys
    sys.path.insert(0, str(MODULE.parent))
    from fish_tts import request_body, identity_for

    narration = "[emphasis]846万亿美元。"
    spoken = "[emphasis]八百四十六万亿美元。"
    payload = request_body(narration, "dummy-reference", display_text="846万亿美元。")
    assert payload["text"] == spoken
    assert identity_for(narration, "dummy-reference", display_text="846万亿美元。") == identity_for(
        spoken, "dummy-reference", display_text="846万亿美元。"
    )


def test_dates_fiscal_codes_and_models():
    assert tts.normalize_mixed_tts_text("FY2027") == "二零二七财年"
    assert tts.normalize_mixed_tts_text("Q3") == "第三季度"
    assert tts.normalize_mixed_tts_text("1H26") == "二零二六年上半年"
    assert tts.normalize_mixed_tts_text("2Q2026") == "二零二六年第二季度"
    assert tts.normalize_mixed_tts_text("2026/10/07") == "二零二六年十月七日"
    assert tts.normalize_mixed_tts_text("HTTP503") == "HTTP 五零三"
    assert tts.normalize_mixed_tts_text("RTX5090") == "RTX 五零九零"
    assert tts.normalize_mixed_tts_text("H100") == "H 一百"
    assert tts.normalize_mixed_tts_text("13F") == "十三 F"
    assert tts.normalize_mixed_tts_text("10-K") == "十 K"


def test_english_exceptions_and_final_safety_net():
    assert tts.normalize_mixed_tts_text("GLP-1") == "GLP-one"
    assert tts.normalize_mixed_tts_text("GPT-5.6") == "GPT-five point six"
    assert tts.normalize_mixed_tts_text("COVID-19") == "COVID-nineteen"
    assert tts.normalize_mixed_tts_text("TakeMe2Space B2B") == "TakeMetoSpace BtoB"
    assert tts.normalize_mixed_tts_text("S&P500 NASDAQ100") == "S&P 五百 NASDAQ 一百"
    assert tts.normalize_mixed_tts_text("v2.1.3") == "版本二点一点三"


def test_misc_edge_cases():
    assert tts.normalize_mixed_tts_text("24h 7d 3Y") == "二十四小时 七天 三年"
    assert tts.normalize_mixed_tts_text("1.08-1.11x") == "一点零八到一点一一倍"
    assert tts.normalize_mixed_tts_text(">20% <=5% ~10% ±2%") == "大于百分之二十 小于等于百分之五 大约百分之十 正负百分之二"


def test_four_digit_calendar_year_speech():
    assert tts.normalize_mixed_tts_text("2009年、2019年、2026年") == "二零零九年、二零一九年、二零二六年"
    assert tts.normalize_mixed_tts_text("2009 年、2026年度、2027 财年") == "二零零九年、二零二六年度、二零二七财年"
    assert tts.normalize_mixed_tts_text("2009-2019年") == "二零零九-二零一九年"
    assert tts.normalize_mixed_tts_text("2026Q3") == "二零二六年第三季度"
    assert tts.normalize_mixed_tts_text("2009个 2019美元") == "2009个 2019美元"


def test_year_pronunciation_repaired_from_authoritative_display():
    assert tts.normalize_calendar_years("两千零九年", "2009年") == "二零零九年"
    assert tts.normalize_calendar_years("两千零一十九年", "2019年") == "二零一九年"
    assert tts.normalize_calendar_years("两千零一十九年", "2009年") == "二零零九年"
    assert tts.normalize_calendar_years("二零二六年十月七日", "2026/10/07") == "二零二六年十月七日"
    assert tts.normalize_calendar_years("二千零二十六财年", "FY2026") == "二零二六财年"
    assert tts.normalize_calendar_years("二千零九年、二千零一十九年", "2009年、2019年") == "二零零九年、二零一九年"
    # Spoken duration is not silently treated as a calendar year.
    assert tts.normalize_calendar_years("跨越两千年", "跨越两千年") == "跨越两千年"


def test_final_fish_request_uses_authoritative_years():
    import sys
    sys.path.insert(0, str(MODULE.parent))
    from fish_tts import final_fish_text, request_body, identity_for

    assert final_fish_text("两千零九年股市下跌。", "2009年股市下跌。") == "二零零九年股市下跌。"
    assert final_fish_text("[emphasis]两千零一十九年", "2019年") == "[emphasis]二零一九年"
    assert request_body("两千零九年", "dummy-reference", display_text="2009年")["text"] == "二零零九年"
    assert identity_for("两千零九年", "dummy-reference", display_text="2009年") == identity_for(
        "二零零九年", "dummy-reference", display_text="2009年"
    )


def test_mathematical_complexity_spoken_notation():
    assert tts.normalize_mixed_tts_text("O(n²)") == "N 的平方量级"
    assert tts.normalize_mixed_tts_text("O(n^2)") == "N 的平方量级"
    assert tts.normalize_mixed_tts_text("O(n^3)") == "N 的立方量级"
    assert tts.normalize_mixed_tts_text("O(n^1.585)") == "N 的一点五八五次方量级"
    assert tts.normalize_mixed_tts_text("O(n log n)") == "N 乘以 N 的对数量级"
    assert tts.normalize_mixed_tts_text("O(n log n log log n)") == "N 乘以 N 的对数，再乘以 N 的双重对数这个量级"
    assert tts.normalize_mixed_tts_text("O(n (log n)^(1-κ))") == "N 乘以 N 的对数的“一减 K”次方量级"
    assert tts.normalize_mixed_tts_text(r"O(n (\log n)^{1-\kappa})") == "N 乘以 N 的对数的“一减 K”次方量级"
    assert tts.normalize_mixed_tts_text("[emphasis]复杂度为O(n log n)。") == "[emphasis]复杂度为N 乘以 N 的对数量级。"
    assert tts.normalize_mixed_tts_text("O(m log m)") == "O(m log m)"
    assert tts.normalize_mixed_tts_text("OpenAI RTX5090") == "OpenAI RTX 五零九零"


def test_mathematical_exponent_and_existing_year_rules():
    assert tts.normalize_mixed_tts_text("2^-182") == "二的负一百八十二次方"
    assert tts.normalize_mixed_tts_text("2^(-108)") == "二的负一百零八次方"
    assert tts.normalize_mixed_tts_text("2^{−15}") == "二的负十五次方"
    assert tts.normalize_mixed_tts_text("2009年 O(n²) $4B") == "二零零九年 N 的平方量级 四十亿美元"


def test_final_fish_boundary_spoken_math():
    from fish_tts import final_fish_text, request_body, identity_for

    spoken = "N 乘以 N 的对数量级"
    assert final_fish_text("O(n log n)", "O(n log n)") == spoken
    assert request_body("O(n log n)", "dummy-reference", display_text="O(n log n)")["text"] == spoken
    assert identity_for("O(n log n)", "dummy-reference", display_text="O(n log n)") == identity_for(
        spoken, "dummy-reference", display_text="O(n log n)"
    )



def test_hyphenated_scientific_id_digit_pronunciation():
    assert tts.normalize_mixed_tts_text("编号YLGB-1496。") == "编号YLGB 一四九六。"
    assert tts.normalize_mixed_tts_text("菌株AB-0031。") == "菌株AB 零零三一。"
    assert tts.normalize_mixed_tts_text("GLP-1 COVID-19 GPT-5.6") == (
        "GLP-one COVID-nineteen GPT-five point six"
    )


def test_source_repairs_english_expanded_scientific_code_without_guessing():
    original = "编号YLGB-1496。"
    for wrong in (
        "编号YLGB-one thousand four hundred ninety-six。",
        "编号YLGB-one four nine six。",
    ):
        assert tts.normalize_source_identifier_numbers(wrong, original) == "编号YLGB 一四九六。"
    assert tts.normalize_source_identifier_numbers(
        "编号YLGB-one thousand four hundred ninety-six。", "原稿没有这个编号。"
    ) == "编号YLGB-one thousand four hundred ninety-six。"
    assert tts.normalize_source_identifier_numbers(
        "YLGB-one hundred；YLGB-three hundred。", "YLGB-100；YLGB-300。"
    ) == "YLGB-one hundred；YLGB-three hundred。"


def test_fish_request_recovers_id_from_display_and_preserves_other_readings():
    import sys
    sys.path.insert(0, str(MODULE.parent))
    from fish_tts import request_body, identity_for

    display = "研究组使用的是菌株YLGB-1496。"
    bad = "研究组使用的是菌株YLGB-one thousand four hundred ninety-six。"
    spoken = "研究组使用的是菌株YLGB 一四九六。"
    assert request_body(bad, "voice", display_text=display)["text"] == spoken
    assert request_body(display, "voice", display_text=display)["text"] == spoken
    assert identity_for(bad, "voice", display_text=display) == identity_for(
        spoken, "voice", display_text=display
    )
    assert request_body("COVID-19和GLP-1", "voice")["text"] == "COVID-nineteen和GLP-one"


import unittest

class TTSNormalizationTests(unittest.TestCase):
    pass

for _name, _test in list(globals().items()):
    if _name.startswith("test_") and callable(_test):
        setattr(TTSNormalizationTests, _name, lambda self, test=_test: test())
