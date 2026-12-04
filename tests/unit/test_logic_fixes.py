"""Hồi quy cho các lỗi logic tìm thấy khi soát lại mã nguồn (chấm số, mã hoá .txt, parse đầu ra LLM, so số thập phân)."""

from types import SimpleNamespace

import pytest

from app.modules.generation.rules import _numbers
from app.modules.generation.schemas import RawQuestion
from app.modules.grading.rule_based import match_fill_blank
from app.modules.ingestion.loaders import load_text


def _q(answer: str) -> SimpleNamespace:
    return SimpleNamespace(answer=answer, meta={})


@pytest.mark.parametrize(
    ("reference", "typed"),
    [("3 ngày", "30 ngày"), ("30 ngày", "3 ngày"), ("2000", "20000"), ("5 cuốn", "15 cuốn")],
)
def test_fill_blank_does_not_fuzzy_accept_different_numbers(reference, typed):
    ok, _ = match_fill_blank(_q(reference), typed, 0.85)
    assert ok is False


def test_fill_blank_still_accepts_typo_and_missing_accents():
    assert match_fill_blank(_q("14 ngày"), "14 ngay", 0.85)[0] is True
    assert match_fill_blank(_q("thẻ sinh viên"), "the sinh vien", 0.85)[0] is True
    assert match_fill_blank(_q("gia hạn trực tuyến"), "gia han truc tuyen ", 0.85)[0] is True


def test_txt_without_bom_is_not_decoded_as_utf16():
    # byte cp1258 hợp lệ, không phải utf-8, độ dài chẵn: trước đây bị giải mã thành chữ Hán
    raw = b"Mo cua luc 8 gio: ph\xe0ng doc."
    assert len(raw) % 2 == 0
    assert load_text("a.txt", raw) == "Mo cua luc 8 gio: phàng doc."


def test_txt_with_utf16_bom_still_works():
    assert load_text("a.txt", "Thư viện".encode("utf-16")) == "Thư viện"


def test_correct_index_empty_string_is_not_an_index_error():
    q = RawQuestion.model_validate({"qtype": "mcq", "question": "x" * 20, "correct_index": ""})
    assert q.correct_index is None


def test_rubric_given_as_single_string_is_one_point():
    q = RawQuestion.model_validate({"qtype": "short_answer", "question": "x" * 20, "rubric": "Trả sách đúng hạn"})
    assert [r.point for r in q.rubric] == ["Trả sách đúng hạn"]


def test_decimal_and_thousands_separators_are_told_apart():
    assert _numbers("2.000 đồng") == {"2000"}
    assert _numbers("1,5 ngày") == {"1.5"}
    assert _numbers("1,5 ngày") != _numbers("15 ngày")
