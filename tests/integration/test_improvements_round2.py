"""Kiểm thử các cải tiến: lọc fallback khi đo bộ chấm, thống kê loại theo lớp, model kiểm định riêng, cache embedding, cảnh báo khoá."""

import csv
import logging

from app.config import Settings
from app.container import build_container
from app.db.base import session_scope
from app.main import create_app
from app.modules.evaluation import runner
from app.modules.generation.service import DUPLICATE_REASON
from app.modules.grading.schemas import GradeResult
from app.modules.llm.mock import MockLLM


class _FakeGrader:
    """Bộ chấm giả: câu có answer == 'fb' trả về graded_by='fallback', còn lại chấm đúng."""

    def grade(self, q, answer):
        if answer == "fb":
            return GradeResult(1.0, True, "", [], "fallback")
        return GradeResult(1.0, True, "", [], "llm")


def test_grader_agreement_excludes_fallback(loaded, tmp_path):
    client, ids = loaded
    for i in ids:
        client.post("/questions/generate", json={"document_id": i})
    qs = client.get("/questions", params={"limit": 3}).json()
    path = tmp_path / "g.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["question_id", "answer", "human_score"])
        w.writerow([qs[0]["id"], "ok", 1.0])
        w.writerow([qs[1]["id"], "fb", 0.0])  # bị loại khỏi chỉ số vì fallback
    with session_scope() as db:
        res = runner.grader_agreement(db, _FakeGrader(), str(path), 0.6)
        assert res["n"] == 1 and res["excluded_fallback"] == 1
        assert res["pass_fail_accuracy"] == 1.0
        # toàn bộ là fallback -> n = 0 nhưng vẫn báo số bị loại
        only_fb = tmp_path / "fb.csv"
        only_fb.write_text(f"question_id,answer,human_score\n{qs[0]['id']},fb,1\n", encoding="utf-8")
        assert runner.grader_agreement(db, _FakeGrader(), str(only_fb), 0.6) == {"n": 0, "excluded_fallback": 1}
        # --details: liệt kê dòng người chấm cho không đạt trong khi hệ thống cho 1.0 (đạt)
        diff = tmp_path / "diff.csv"
        diff.write_text(f"question_id,answer,human_score\n{qs[0]['id']},ok,1\n{qs[1]['id']},thieu y,0.25\n", encoding="utf-8")
        res = runner.grader_agreement(db, _FakeGrader(), str(diff), 0.6, details=True)
        assert res["disagreements"] == [{"question_id": qs[1]["id"], "system": 1.0, "human": 0.25, "answer": "thieu y"}]
        assert "disagreements" not in runner.grader_agreement(db, _FakeGrader(), str(diff), 0.6)
        # --baseline: chấm từ khoá, không gọi bộ chấm LLM (dùng _Boom để chắc chắn không bị gọi)
        class _Boom:
            def grade(self, q, answer):
                raise AssertionError("baseline không được gọi bộ chấm LLM")

        base = runner.grader_agreement(db, _Boom(), str(diff), 0.6, baseline=True)
        assert base["n"] == 2 and base["baseline"] == "keywords" and 0.0 <= base["mae"] <= 1.0


def test_reject_layer_classification():
    assert runner.reject_layer(DUPLICATE_REASON) == "duplicate"
    assert runner.reject_layer("validator loại: [answer_correct] sai") == "llm_validator"
    assert runner.reject_layer("validator lỗi: timeout") == "llm_validator"
    assert runner.reject_layer("số trong đáp án (3) không có trong tài liệu") == "rules"
    assert runner.reject_layer(None) == "rules"


def test_quality_report_has_layer_breakdown(loaded):
    client, ids = loaded
    for i in ids:
        client.post("/questions/generate", json={"document_id": i})
    with session_scope() as db:
        rep = runner.question_quality_report(db)
    assert "reject_by_layer" in rep
    assert sum(rep["reject_by_layer"].values()) == rep["rejected"]


def test_separate_validator_model_is_built_only_when_configured():
    base = dict(database_url="sqlite:///:memory:", vector_store_path=":memory:", llm_provider="mock")
    c1 = build_container(Settings(**base))
    assert c1.generation.validator_llm is c1.generation.llm  # mặc định dùng chung
    c2 = build_container(Settings(**base, llm_validator_model="m2"))
    assert c2.generation.validator_llm is not c2.generation.llm
    given = MockLLM()  # truyền llm thủ công -> không dựng thêm
    c3 = build_container(Settings(**base, llm_validator_model="m2"), llm=given)
    assert c3.generation.validator_llm is given


def test_is_duplicate_uses_cache_and_embeds_each_text_once():
    c = build_container(Settings(database_url="sqlite:///:memory:", vector_store_path=":memory:", llm_provider="mock"))
    gen = c.generation
    calls: list[int] = []
    real = gen.embedder.embed

    def counting(texts):
        calls.append(len(texts))
        return real(texts)

    gen.embedder.embed = counting  # type: ignore[method-assign]
    cache: dict = {}
    existing = ["Câu hỏi một về mạng máy tính", "Câu hỏi hai về cơ sở dữ liệu"]
    assert gen._is_duplicate("Câu hỏi một về mạng máy tính", existing, cache) is True
    assert calls == [2]  # 1 văn bản mới (trùng với existing[0]) + 1 câu còn lại
    assert gen._is_duplicate("Một chủ đề hoàn toàn khác", existing, cache) in (True, False)
    assert calls == [2, 1]  # chỉ embed văn bản mới, không embed lại các câu đã có
    assert gen._is_duplicate("x", [], cache) is False
    # không truyền cache vẫn hoạt động như cũ
    assert isinstance(gen._is_duplicate("a", ["a"]), bool)


def test_warns_when_admin_key_empty(caplog):
    from fastapi.testclient import TestClient

    s = Settings(database_url="sqlite:///:memory:", vector_store_path=":memory:", llm_provider="mock", admin_api_key="")
    with caplog.at_level(logging.WARNING), TestClient(create_app(s)):
        pass
    assert any("ADMIN_API_KEY" in r.message for r in caplog.records)
    caplog.clear()
    s2 = Settings(database_url="sqlite:///:memory:", vector_store_path=":memory:", llm_provider="mock", admin_api_key="k")
    with caplog.at_level(logging.WARNING), TestClient(create_app(s2)):
        pass
    assert not any("ADMIN_API_KEY" in r.message for r in caplog.records)
