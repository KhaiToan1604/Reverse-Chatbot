"""Xem câu hỏi đã sinh (mặc định: câu bị loại) để biết LLM sai ở đâu.  Ví dụ:
    python -m scripts.inspect_questions                       # 5 câu bị loại đầu tiên
    python -m scripts.inspect_questions --qtype mcq --limit 3
    python -m scripts.inspect_questions --status valid --qtype fill_blank
    python -m scripts.inspect_questions --reason "rubric" --limit 30   # chỉ câu bị loại có lý do chứa chữ "rubric"
Ghi ra file UTF-8 (nên dùng cách này trên Windows, vì PowerShell chuyển luồng bằng cp1252 và lỗi với chữ có dấu):
    python -m scripts.inspect_questions --reason "rubric" --limit 30 --out rubric.txt
"""

import argparse
import json
import sys

from sqlalchemy import select

from app.config import get_settings
from app.db.base import create_all, init_engine, session_scope
from app.db.models import Question


def main() -> None:
    """In các câu hỏi gần nhất theo bộ lọc (--status, --qtype, --limit); chỉ đọc, không sửa dữ liệu."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", default="rejected", choices=["rejected", "valid"])
    ap.add_argument("--qtype", choices=["mcq", "fill_blank", "short_answer", "scenario"])
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--out", help="ghi kết quả ra file UTF-8 thay vì in ra màn hình")
    ap.add_argument("--reason", help="chỉ lấy câu có reject_reason chứa chuỗi này (không phân biệt hoa thường)")
    args = ap.parse_args()
    lines: list[str] = []

    s = get_settings()
    init_engine(s.database_url)
    create_all()
    with session_scope() as db:
        stmt = select(Question).where(Question.status == args.status).order_by(Question.id.desc()).limit(args.limit)
        if args.qtype:
            stmt = stmt.where(Question.qtype == args.qtype)
        if args.reason:
            stmt = stmt.where(Question.reject_reason.ilike(f"%{args.reason}%"))
        rows = db.scalars(stmt).all()
        if not rows:
            lines.append("Không có câu nào khớp.")
        for q in rows:
            lines.append(f"--- câu #{q.id} | {q.qtype}/{q.level} | trạng thái: {q.status} | model: {q.model}")
            if q.reject_reason:
                lines.append(f"lý do loại : {q.reject_reason}")
            lines.append(f"câu hỏi    : {q.question}")
            lines.append(f"options    : {json.dumps(q.options, ensure_ascii=False)}")  # None = LLM không trả lựa chọn
            lines.append(f"đáp án     : {q.answer}")
            lines.append(f"trích dẫn  : {q.source_quote}")

    text = "\n".join(lines)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"Đã ghi {len(rows)} câu vào {args.out}")
    else:
        sys.stdout.reconfigure(encoding="utf-8")  # tránh lỗi cp1252 khi in chữ có dấu trên Windows
        print(text)

if __name__ == "__main__":
    main()
