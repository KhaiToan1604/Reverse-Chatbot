"""Tạo file mẫu để người chấm điền điểm cho phép đo RQ2 (độ đồng thuận bộ chấm - người chấm).  Ví dụ:
    python -m scripts.make_graded_template graded.csv --questions 14
Kết quả:
    graded.csv      cột question_id, question, dap_an_chuan, rubric, answer, human_score  -> NGƯỜI CHẤM điền cột human_score (0..1)
    graded.key.csv  loại của từng câu trả lời mẫu (đủ ý / thiếu ý / sai số / lạc đề), chỉ để phân tích sau, đừng mở khi chấm
Sau khi điền:  python -m scripts.evaluate grader graded.csv --details   (và thêm --baseline để so với chấm từ khoá)

Câu trả lời trong file là câu trả lời MẪU do chương trình tạo từ đáp án chuẩn, không phải của người học thật: phải nêu điều này
trong báo cáo. Nên tự viết thêm vài dòng bằng lời của mình (diễn đạt khác đáp án chuẩn) để phép đo bớt dễ.
"""

import argparse
import csv
import json
import random
import re
import sys

from sqlalchemy import select

from app.config import get_settings
from app.db.base import create_all, init_engine, session_scope
from app.db.models import Question

_OPEN = ("short_answer", "scenario", "fill_blank")


def _truncate(answer: str) -> str | None:
    """Giữ nửa đầu các ý của đáp án (tách theo , ; . và chữ 'và'; dấu chấm trong số như 2.000 không tách); None nếu chỉ có một ý."""
    parts = [p.strip() for p in re.split(r"[;,]|\.(?!\d)|\svà\s", answer) if p.strip()]
    if len(parts) < 2:
        return None
    return ", ".join(parts[: max(1, len(parts) // 2)])


def _wrong_number(answer: str) -> str | None:
    """Đổi mọi con số trong đáp án thành số khác (nhân đôi, hoặc +1 với số nhỏ); None nếu không có số."""
    if not re.search(r"\d", answer):
        return None

    def bump(m: re.Match) -> str:
        raw = m.group(0)
        digits = raw.replace(".", "")
        v = int(digits)
        new = v + 1 if v < 10 else v * 2
        return f"{new:,}".replace(",", ".") if "." in raw else str(new)

    return re.sub(r"\d[\d.]*\d|\d", bump, answer)


def build_rows(qs: list[Question], seed: int) -> tuple[list[dict], list[dict]]:
    """Với mỗi câu sinh tối đa 4 câu trả lời mẫu; trả về (các dòng cho người chấm, bảng khoá loại câu trả lời)."""
    rng = random.Random(seed)
    rows, key = [], []
    for q in qs:
        others = [o for o in qs if o.id != q.id and o.qtype == q.qtype]
        variants = [("đủ ý", q.answer), ("thiếu ý", _truncate(q.answer) if q.qtype != "fill_blank" else None),
                    ("sai số", _wrong_number(q.answer)), ("lạc đề", rng.choice(others).answer if others else None)]
        seen = set()
        for kind, ans in variants:
            if not ans or ans in seen:
                continue
            seen.add(ans)
            rows.append({"question_id": q.id, "question": q.question, "dap_an_chuan": q.answer,
                         "rubric": json.dumps(q.rubric, ensure_ascii=False) if q.rubric else "", "answer": ans, "human_score": ""})
            key.append({"question_id": q.id, "answer": ans, "kind": kind})
    order = list(range(len(rows)))
    rng.shuffle(order)  # xáo trộn để thứ tự dòng không lộ loại câu trả lời
    return [rows[i] for i in order], [key[i] for i in order]


def main() -> None:
    """Lấy mẫu câu hỏi tự luận/điền khuyết hợp lệ, sinh câu trả lời mẫu và ghi hai file CSV (UTF-8 có BOM để Excel mở đúng)."""
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--questions", type=int, default=14, help="số câu hỏi lấy mẫu (mỗi câu cho tối đa 4 câu trả lời)")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    s = get_settings()
    init_engine(s.database_url)
    create_all()
    with session_scope() as db:
        qs = list(db.scalars(select(Question).where(Question.status == "valid", Question.qtype.in_(_OPEN))))
        random.Random(args.seed).shuffle(qs)
        # lấy đều các loại: ưu tiên tự luận/tình huống (chấm bằng rubric + LLM), thêm một ít điền khuyết
        open_qs = [q for q in qs if q.qtype != "fill_blank"][: max(1, args.questions * 3 // 4)]
        fill_qs = [q for q in qs if q.qtype == "fill_blank"][: args.questions - len(open_qs)]
        rows, key = build_rows(open_qs + fill_qs, args.seed)
    cols = ["question_id", "question", "dap_an_chuan", "rubric", "answer", "human_score"]
    key_path = re.sub(r"\.csv$", "", args.path) + ".key.csv"
    for path, data, fields in ((args.path, rows, cols), (key_path, key, ["question_id", "answer", "kind"])):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(data)
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"Đã ghi {len(rows)} câu trả lời mẫu cho {len(open_qs) + len(fill_qs)} câu hỏi -> {args.path} (khoá: {key_path})")


if __name__ == "__main__":
    main()
