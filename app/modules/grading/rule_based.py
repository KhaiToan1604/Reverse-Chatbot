"""Chấm bằng luật cho câu đóng (trắc nghiệm, điền khuyết): nhanh, miễn phí, kết quả ổn định."""

import re
from difflib import SequenceMatcher

from app.common.text import norm_loose, norm_text
from app.db.models import Question
from app.modules.grading.schemas import GradeResult


def grade_mcq(q: Question, answer: str) -> GradeResult:
    """Chấp nhận đáp án là chữ cái ("B", "b)", "B. ...") hoặc gõ lại đúng nội dung lựa chọn."""
    a = answer.strip()
    letter = None
    m = norm_text(a)  # chữ thường, bỏ dấu câu: "B." và "b)" đều thành "b"
    # Gõ lại đúng nội dung một lựa chọn thì xét trước: tránh hiểu nhầm "a b c" (nội dung) thành đáp án A.
    for i, opt in enumerate(q.options or []):
        if m and norm_text(opt) == m:
            letter = "ABCD"[i]
            break
    # Ký tự đầu là a-d và theo sau không phải chữ/số (tránh nhầm từ như "bao" với đáp án B).
    if letter is None and m[:1] and m[0] in "abcd" and (len(m) == 1 or not m[1].isalnum()):
        letter = m[0].upper()
    correct = letter == q.answer  # với mcq, q.answer là chữ cái đáp án đúng ("A".."D") sau khi đã xáo lựa chọn
    # Đáp án đúng do API trả riêng ở reference_answer; feedback không lặp lại để giao diện khỏi hiển thị hai lần.
    return GradeResult(
        score=1.0 if correct else 0.0,
        is_correct=correct,
        feedback="Chính xác." if correct else "Chưa chính xác.",
        graded_by="rule",
    )


_DIGITS_RE = re.compile(r"\d+")


def _digit_groups(s: str) -> list[str]:
    """Các cụm chữ số trong chuỗi, theo thứ tự xuất hiện ("30 ngày" -> ["30"])."""
    return _DIGITS_RE.findall(s)


def match_fill_blank(q: Question, answer: str, fuzzy_threshold: float) -> tuple[bool, float]:
    """Trả về (khớp?, độ giống tốt nhất). So với đáp án chuẩn và các đáp án thay thế (alt_answers).

    Thứ tự: khớp tuyệt đối (có hoặc không dấu) -> khớp gần đúng theo độ giống ký tự để bỏ qua lỗi gõ nhỏ.
    Khớp gần đúng KHÔNG áp dụng khi hai bên có số khác nhau: quy định thư viện nhạy với con số, mà "30 ngày" và "3 ngày"
    giống nhau tới 92% về ký tự nên nếu không chặn sẽ bị chấm đúng nhầm.
    """
    cands = [q.answer, *((q.meta or {}).get("alt_answers") or [])]
    best = 0.0
    a_strict, a_loose = norm_text(answer), norm_loose(answer)
    for c in cands:
        if not a_strict:
            break
        if norm_text(c) == a_strict or norm_loose(c) == a_loose:  # khớp tuyệt đối / chấp nhận gõ không dấu
            return True, 1.0
        if _digit_groups(c) != _digit_groups(answer):
            continue  # số khác nhau thì không thể là "lỗi gõ nhỏ": bỏ qua ứng viên này
        # độ giống ký tự (0..1) để chấp nhận lỗi gõ nhỏ; đạt khi >= fuzzy_threshold
        best = max(best, SequenceMatcher(None, norm_loose(c), a_loose).ratio())
    return best >= fuzzy_threshold, best


def grade_fill_blank_rule(q: Question, answer: str, fuzzy_threshold: float) -> GradeResult | None:
    """None = chưa kết luận được bằng luật (để LLM xem xét đồng nghĩa)."""
    ok, _ = match_fill_blank(q, answer, fuzzy_threshold)
    if ok:
        return GradeResult(1.0, True, "Chính xác.", [], "rule")
    return None


# --- Câu hỏi có/không ----------------------------------------------------------------------------------------------------
# Câu hỏi "liệu ... có ... không?" có đáp án chuẩn bắt đầu bằng "Có"/"Không" là câu đóng về bản chất: người học chỉ cần trả đúng
# chiều có/không. Chấm bằng rubric sẽ bắt họ nhắc lại dữ kiện đã nằm trong câu hỏi, và câu trả lời ngắn "có" bị chấm thiếu ý.
_YES = {"có", "đúng", "phải", "được", "vâng", "dạ"}
_NO = {"không", "sai", "chưa", "chẳng"}


def _polarity(text: str) -> bool | None:
    """True = trả lời "có", False = trả lời "không", None = không nhận ra từ chữ đầu tiên của câu."""
    words = norm_text(text).split()
    if not words:
        return None
    first = words[0]
    if first in _NO:
        return False
    if first in _YES:
        return True
    return None


def is_yes_no(q: Question) -> bool:
    """Câu hỏi hai chiều có/không: đáp án chuẩn bắt đầu bằng có/không VÀ câu hỏi kết thúc bằng "không" (hoặc "phải không", "đúng không")."""
    if _polarity(q.answer) is None:
        return False
    words = norm_text(q.question).split()
    return bool(words) and words[-1] == "không"


def grade_yes_no(q: Question, answer: str) -> GradeResult | None:
    """Chấm câu có/không bằng luật: đúng chiều thì đủ điểm. None = không nhận ra chiều trong câu trả lời (để rubric + LLM xử lý)."""
    if not is_yes_no(q):
        return None
    given = _polarity(answer)
    if given is None:
        return None
    if given == _polarity(q.answer):
        return GradeResult(1.0, True, "Chính xác.", [], "rule")
    return GradeResult(0.0, False, "Chưa chính xác.", [q.answer], "rule")
