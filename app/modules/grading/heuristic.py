"""Chấm xấp xỉ bằng độ phủ từ khoá — dùng làm phương án dự phòng khi LLM lỗi, và cho MockLLM."""

from app.common.text import norm_loose

# Từ nối/hư từ tiếng Việt (đã bỏ dấu, vì so khớp dùng norm_loose) bị bỏ qua khi đếm độ phủ. Thêm từ vào đây nếu thấy từ vô nghĩa làm lệch điểm.
STOP = {"la", "va", "cua", "cho", "cac", "mot", "nhung", "duoc", "khi", "thi", "ma", "den", "trong", "voi", "o", "tai", "de", "co", "se", "phai", "nay", "do"}


def _content_tokens(s: str) -> set[str]:
    """Tập từ có nghĩa của `s`: bỏ dấu, bỏ từ trong STOP và từ một ký tự."""
    return {t for t in norm_loose(s).split() if t not in STOP and len(t) > 1}


def point_covered(point: str, answer: str, threshold: float = 0.5) -> bool:
    """True nếu câu trả lời `answer` chứa ít nhất `threshold` (mặc định 50%) số từ có nghĩa của ý rubric `point`.

    Xấp xỉ thô: không hiểu đồng nghĩa hay phủ định. Chỉ dùng khi LLM không chấm được (xem llm_grader.py) và trong MockLLM.
    """
    p = _content_tokens(point)
    if not p:
        return False
    return len(p & _content_tokens(answer)) / len(p) >= threshold


def keyword_score(rubric: list[dict], answer: str) -> float:
    """Điểm 0..1 theo đúng công thức của bộ chấm rubric (tổng trọng số các ý đạt / tổng trọng số), nhưng mỗi ý được xét bằng
    độ phủ từ khoá thay vì LLM. Dùng làm phương án đối chứng khi đo bộ chấm (evaluate grader --baseline)."""
    total = sum(r["weight"] for r in rubric) or 1.0
    return round(sum(r["weight"] for r in rubric if point_covered(r["point"], answer)) / total, 4)
