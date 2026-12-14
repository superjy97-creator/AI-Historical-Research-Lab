"""화면 시각 표시: DB·API 는 UTC, 화면은 KST."""

from frontend.streamlit_app import dev_time_label, to_kst


def test_적은_시각은_일지_날짜와_나눠_보인다():
    row = {"time": "2026-12-13T15:00:00", "date_only": True, "recorded_at": "2026-12-14T00:59:23"}
    assert dev_time_label(row) == "2026-12-14 (일지 날짜) · 2026-12-14 09:59 KST Orca에서 확인한 쓰기"
    assert dev_time_label(row | {"recorded_at": None}) == "2026-12-14 (일지 날짜, 시각 미확인)"


def test_UTC_를_KST_로_표시한다():
    assert to_kst("2026-12-14T00:59:23.123000") == "2026-12-14 09:59 KST"
    assert to_kst("2026-12-14T00:59:23+00:00") == "2026-12-14 09:59 KST"


def test_일지_대표값은_시각_없이_날짜만_보인다():
    # 일지 행은 KST 자정(UTC 전날 15:00)으로 저장되어 있다
    assert to_kst("2026-12-13T15:00:00", date_only=True) == "2026-12-14 (일지 날짜, 시각 미확인)"


def test_시각이_없거나_깨졌으면_지어내지_않는다():
    assert to_kst(None) == "-"
    assert to_kst("") == "-"
    assert to_kst("어제") == "-"
