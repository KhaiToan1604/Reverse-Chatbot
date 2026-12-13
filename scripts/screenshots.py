"""Chụp ảnh giao diện cho báo cáo (Trang chủ, Làm bài, Kết quả, Tiến độ, Quản trị).

Chạy: python -m scripts.screenshots --out shots [--chrome /usr/bin/google-chrome]
Dùng mock LLM + hashing embedding + DB tạm, nên không cần khoá API. Cần: frontend đã build (frontend/dist) và Playwright.
Muốn ảnh có nội dung thật: đặt LLM_PROVIDER/EMBEDDING_PROVIDER trong môi trường trước khi chạy (biến môi trường được giữ nguyên).
"""

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
KEY = "shots-admin-key"


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="shots")
    ap.add_argument("--chrome", default="", help="đường dẫn Chrome/Chromium có sẵn (bỏ trống = Chromium của Playwright)")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    port = _port()
    env = {
        "LLM_PROVIDER": "mock", "EMBEDDING_PROVIDER": "hashing", **os.environ,
        "DATABASE_URL": f"sqlite:///{tmp / 's.db'}", "VECTOR_STORE_PATH": str(tmp / "vec"),
        "ADMIN_API_KEY": KEY, "FRONTEND_DIST": str(ROOT / "frontend" / "dist"),
    }
    cmd = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"]
    proc = subprocess.Popen(cmd, cwd=ROOT, env=env)  # noqa: S603 - lệnh cố định, không có đầu vào ngoài
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                if httpx.get(f"{base}/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        h = {"X-Admin-Key": KEY}
        for f in sorted((ROOT / "data" / "sample").glob("*.md")):
            r = httpx.post(f"{base}/documents", headers=h, files={"file": (f.name, f.read_bytes(), "text/markdown")}, timeout=120)
            httpx.post(f"{base}/questions/generate", headers=h, json={"document_id": r.json()["id"]}, timeout=300)
        with sync_playwright() as p:
            kw = {"executable_path": a.chrome} if a.chrome else {}
            b = p.chromium.launch(**kw)
            pg = b.new_page(viewport={"width": 1280, "height": 800})
            pg.set_default_timeout(15000)
            pg.goto(base)
            pg.screenshot(path=out / "01_trang_chu.png")
            pg.get_by_role("textbox").first.fill("Sinh viên minh hoạ")
            pg.get_by_role("button", name="Bắt đầu").click()
            pg.get_by_role("button", name="Bắt đầu học").click()
            pg.get_by_role("button", name="Gửi đáp án").wait_for(state="visible")
            pg.screenshot(path=out / "02_lam_bai.png")
            for i in range(10):
                pg.get_by_role("button", name="Gửi đáp án").wait_for(state="visible")
                radios = pg.locator("input[name=choice]")
                if radios.count():
                    radios.first.check()
                elif pg.get_by_label("Đáp án của bạn").count():
                    pg.get_by_label("Đáp án của bạn").fill("thẻ sinh viên")
                else:
                    pg.locator("textarea").first.fill("Cần mang thẻ sinh viên và làm thủ tục mượn sách")
                pg.get_by_role("button", name="Gửi đáp án").click()
                nxt = pg.get_by_role("button", name="Câu tiếp theo").or_(pg.get_by_role("button", name="Xem kết quả"))
                nxt.wait_for(state="visible")
                if i == 0:
                    pg.screenshot(path=out / "03_phan_hoi.png")
                done = nxt.inner_text() == "Xem kết quả"
                nxt.click()
                if done:
                    break
            pg.get_by_role("button", name="Học tiếp").wait_for(state="visible")
            pg.screenshot(path=out / "04_ket_qua.png")
            pg.goto(f"{base}/#/progress")
            pg.wait_for_timeout(800)
            pg.screenshot(path=out / "05_tien_do.png")
            pg.goto(f"{base}/#/admin")
            pg.locator("input[type=password]").fill(KEY)
            pg.get_by_role("button", name="Mở khoá").click()
            pg.get_by_role("tab").first.wait_for(state="visible")
            pg.screenshot(path=out / "06_quan_tri.png")
            b.close()
        print("Đã lưu ảnh vào", out.resolve())
    finally:
        proc.terminate()
        proc.wait(timeout=10)


if __name__ == "__main__":
    main()
