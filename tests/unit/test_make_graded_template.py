"""Kiểm tra script tạo file mẫu chấm điểm: các biến thể câu trả lời và việc bỏ qua dòng chưa chấm."""

from types import SimpleNamespace as NS

from scripts.make_graded_template import _truncate, _wrong_number, build_rows


def _q(i, qtype, answer, rubric=None):
    return NS(id=i, qtype=qtype, question=f"câu {i}", answer=answer, rubric=rubric)


def test_truncate_keeps_first_half_and_none_for_single_clause():
    assert _truncate("nhập tên, nhập mật khẩu, nhấn đăng nhập, xác nhận") == "nhập tên, nhập mật khẩu"
    assert _truncate("8 máy tính") is None
    assert _truncate("phạt 2.000 đồng cho mỗi cuốn, mỗi ngày") == "phạt 2.000 đồng cho mỗi cuốn"


def test_wrong_number_changes_every_number_and_keeps_format():
    assert _wrong_number("75.000đ") == "150.000đ"
    assert _wrong_number("tối đa 5 tài liệu trong 21 ngày") == "tối đa 6 tài liệu trong 42 ngày"
    assert _wrong_number("không có số") is None


def test_build_rows_makes_variants_and_key_aligned():
    qs = [_q(1, "short_answer", "mượn 5 tài liệu, trong 21 ngày"), _q(2, "short_answer", "nhấn Gia hạn, chọn tài liệu")]
    rows, key = build_rows(qs, seed=0)
    assert len(rows) == len(key)
    assert all(r["human_score"] == "" for r in rows)
    kinds = {(k["question_id"], k["kind"]) for k in key}
    assert (1, "đủ ý") in kinds and (1, "sai số") in kinds and (1, "lạc đề") in kinds and (2, "thiếu ý") in kinds
    assert [r["answer"] for r in rows] == [k["answer"] for k in key]
