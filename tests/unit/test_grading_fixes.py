"""Ba lỗi chấm điểm gặp khi dùng thật (xem báo cáo, mục 4.10): câu có/không bị chấm thiếu ý, rubric có ý ngoài đáp án chuẩn,
và phản hồi của LLM mâu thuẫn với danh sách ý còn thiếu."""

from app.config import Settings
from app.modules.generation.rules import check_question, rubric_outside_answer
from app.modules.generation.schemas import RawQuestion
from app.modules.grading.llm_grader import LLMGrader, compose_feedback
from app.modules.grading.rule_based import is_yes_no
from app.modules.grading.service import GradingService


class _Q:
    def __init__(self, question, answer, qtype="short_answer", rubric=None):
        self.question, self.answer, self.qtype, self.rubric, self.options, self.meta = question, answer, qtype, rubric, None, {}


class _FakeLLM:
    """LLM giả: trả cờ covered cố định và một đoạn phản hồi cố tình mâu thuẫn, để thử xem hệ thống có dùng nó không."""

    name = "fake"

    def __init__(self, covered):
        self.covered, self.calls = covered, 0

    def complete_json(self, system, user, temperature=0.0):
        self.calls += 1
        return {"covered": self.covered, "feedback": "Bạn còn thiếu mật khẩu và mã PIN mới (nói sai)."}


FINE_Q = "Nếu một độc giả bị phạt quá hạn 150.000đ, liệu tài khoản mượn của họ có bị khóa không?"
FINE_A = "Có, tài khoản mượn sẽ bị khóa."


def _svc(llm):
    return GradingService(Settings(_env_file=None), llm)


def test_yes_no_short_answer_is_graded_by_rule():
    q = _Q(FINE_Q, FINE_A, rubric=[{"point": "mức phạt từ 100.000đ", "weight": 0.5}, {"point": "tài khoản bị khóa", "weight": 0.5}])
    llm = _FakeLLM([False, False])
    r = _svc(llm).grade(q, "có")
    assert (r.score, r.is_correct, r.graded_by) == (1.0, True, "rule")
    assert llm.calls == 0  # không tốn lượt gọi LLM


def test_yes_no_wrong_direction_scores_zero_and_shows_reference():
    r = _svc(_FakeLLM([True])).grade(_Q(FINE_Q, FINE_A), "Không bị khóa")
    assert (r.score, r.is_correct, r.graded_by) == (0.0, False, "rule")
    assert r.missing_points == [FINE_A]


def test_yes_no_with_unrecognised_polarity_falls_back_to_rubric():
    q = _Q(FINE_Q, FINE_A, rubric=[{"point": "tài khoản bị khóa", "weight": 1.0}])
    r = _svc(_FakeLLM([True])).grade(q, "tài khoản bị khóa cho đến khi nộp phạt")
    assert (r.score, r.graded_by) == (1.0, "llm")


def test_is_yes_no_only_for_polar_questions():
    assert is_yes_no(_Q(FINE_Q, FINE_A))
    assert not is_yes_no(_Q("Giảng viên được mượn tối đa bao nhiêu tài liệu?", "Có tối đa 5 tài liệu."))  # không phải câu hỏi có/không
    assert not is_yes_no(_Q(FINE_Q, "Tài khoản bị khóa."))  # đáp án không bắt đầu bằng có/không


def test_feedback_is_composed_from_covered_flags_not_from_llm_text():
    rubric = [{"point": "đăng nhập", "weight": 0.5}, {"point": "chọn đổi mã PIN", "weight": 0.5}]
    r = LLMGrader(_FakeLLM([False, True]), 0.6).grade(_Q("?", "x", rubric=rubric), "chọn đổi mã pin")
    assert r.missing_points == ["đăng nhập"]
    assert "mật khẩu" not in r.feedback  # chuỗi mâu thuẫn của LLM bị bỏ
    assert r.feedback == "Bạn đã nêu được 1/2 ý chính."  # chỉ nêu số ý, không lặp lại câu chữ của đáp án chuẩn


def test_compose_feedback_all_none_and_partial():
    rb = [{"point": "a", "weight": 0.5}, {"point": "b", "weight": 0.5}]
    assert compose_feedback(rb, [True, True]) == "Bạn đã nêu đủ 2/2 ý chính."
    assert compose_feedback(rb, [False, False]) == "Bạn chưa nêu được ý nào trong 2 ý chính."


CTX = "Giảng viên ĐHQG-HCM được mượn tối đa 5 tài liệu, mỗi lần mượn 21 ngày."


def _borrow(rubric):
    return RawQuestion(qtype="short_answer", level="apply", question="Giảng viên muốn mượn 3 cuốn trong 21 ngày thì được không?",
                       answer="Giảng viên mượn được 3 cuốn, mỗi cuốn 21 ngày.", explanation="e", rubric=rubric,
                       source_quote="Giảng viên ĐHQG-HCM được mượn tối đa 5 tài liệu, mỗi lần mượn 21 ngày.")


def test_rubric_point_with_number_outside_the_answer_is_rejected():
    q = _borrow([{"point": "được mượn tối đa 5 tài liệu mỗi lần", "weight": 0.5}, {"point": "mỗi cuốn 21 ngày", "weight": 0.5}])
    assert rubric_outside_answer(q) == "được mượn tối đa 5 tài liệu mỗi lần"
    assert "rubric" in (check_question(q, CTX, reject_unverified_numbers=False) or "")


def test_rubric_that_splits_the_answer_passes():
    q = _borrow([{"point": "mượn được 3 cuốn", "weight": 0.5}, {"point": "mỗi cuốn 21 ngày", "weight": 0.5}])
    assert rubric_outside_answer(q) is None
    assert check_question(q, CTX, reject_unverified_numbers=False) is None


# --- Các lỗi ở khâu sinh câu hỏi, gặp khi dùng thật (lần thử thứ ba) ------------------------------------------------------------
from app.modules.generation.rules import finalize, mcq_has_extra_correct, rubric_not_in_answer  # noqa: E402

MAIL_QUOTE = "Trường hợp gia hạn không thành công, vui lòng liên hệ email, hotline, facebook để được cán bộ thư viện hỗ trợ giải quyết."


def _mail(rubric):
    return RawQuestion(qtype="short_answer", level="apply", source_quote=MAIL_QUOTE, explanation="e", rubric=rubric,
                       question="Học viên B cần gia hạn một cuốn sách nhưng không biết cách. B sẽ được hướng dẫn như thế nào?",
                       answer="Học viên B sẽ được hướng dẫn liên hệ qua email để được hỗ trợ giải quyết.")


def test_rubric_point_invented_by_the_llm_is_rejected():
    invented = "nhận ra trường hợp gia hạn không thành công"
    q = _mail([{"point": "được hướng dẫn liên hệ qua email", "weight": 0.5}, {"point": invented, "weight": 0.5}])
    assert rubric_not_in_answer(q) == invented
    assert "rubric" in (check_question(q, MAIL_QUOTE, reject_unverified_numbers=False) or "")


def test_vague_rubric_point_is_rejected():
    q = _mail([{"point": "nêu rõ phương thức liên hệ", "weight": 0.5}, {"point": "cung cấp đầy đủ thông tin liên hệ", "weight": 0.5}])
    q.answer = "A nên liên hệ qua email phucvu@vnuhcm.edu.vn hoặc điện thoại 0396.831.160 để được hỗ trợ đổi mã PIN."
    assert rubric_not_in_answer(q) == "cung cấp đầy đủ thông tin liên hệ"


def test_rubric_that_paraphrases_the_answer_passes():
    q = _mail([{"point": "được hướng dẫn liên hệ qua email", "weight": 0.5}, {"point": "để được hỗ trợ giải quyết", "weight": 0.5}])
    assert rubric_not_in_answer(q) is None


PAY_QUOTE = ("Độc giả có thể thanh toán bằng tiền mặt trực tiếp tại TVTT chi nhánh chính hoặc TVTT chi nhánh KTX B, "
             "hoặc chuyển khoản qua ngân hàng BIDV.")


def _pay(options, correct):
    return RawQuestion(qtype="mcq", level="recall", question="Độc giả có thể thanh toán dịch vụ truy cập cơ sở dữ liệu bằng cách nào?",
                       options=options, correct_index=correct, answer=options[correct], source_quote=PAY_QUOTE, explanation="e")


def test_mcq_with_several_correct_options_is_rejected():
    q = _pay(["Chuyển khoản qua ngân hàng Vietcombank", "Tiền mặt tại TVTT chi nhánh KTX B", "Chuyển khoản qua ngân hàng BIDV",
              "Tiền mặt tại TVTT chi nhánh chính"], 2)
    assert mcq_has_extra_correct(q) == "Tiền mặt tại TVTT chi nhánh KTX B"
    assert "cũng đúng" in (check_question(q, PAY_QUOTE, reject_unverified_numbers=False) or "")


def test_mcq_with_a_genuinely_wrong_distractor_passes():
    q = _pay(["Chuyển khoản qua ngân hàng Vietcombank", "Thanh toán bằng ví điện tử MoMo", "Chuyển khoản qua ngân hàng BIDV",
              "Trả bằng thẻ tín dụng tại quầy"], 2)
    assert mcq_has_extra_correct(q) is None
    assert check_question(q, PAY_QUOTE, reject_unverified_numbers=False) is None


def test_internal_word_context_never_reaches_the_learner():
    q = _mail([{"point": "liên hệ qua email", "weight": 1.0}])
    q.explanation = "Theo thông tin trong CONTEXT, B liên hệ email."
    assert finalize(q)["explanation"] == "Theo thông tin trong tài liệu, B liên hệ email."


# --- Kiểm tra từ mẫu thật (lần thử thứ tư): luật mới không được loại oan, và phải bắt câu tra bảng sai ----------------------------
from app.modules.generation.rules import recall_number_not_in_quote  # noqa: E402


def test_all_of_the_above_is_not_ambiguity():
    for last in ("cả ba cách trên", "Tất cả các phương án trên"):
        q = _pay(["tiền mặt trực tiếp tại TVTT chi nhánh chính", "chuyển khoản qua ngân hàng BIDV",
                  "tiền mặt trực tiếp tại TVTT chi nhánh KTX B", last], 3)
        assert mcq_has_extra_correct(q) is None


def test_ambiguity_still_caught_when_correct_option_is_not_all_of_the_above():
    q = _pay(["tiền mặt trực tiếp tại TVTT chi nhánh chính", "chuyển khoản qua ngân hàng BIDV", "bằng ví điện tử", "cả ba cách trên"], 1)
    assert mcq_has_extra_correct(q) == "tiền mặt trực tiếp tại TVTT chi nhánh chính"


DEPOSIT_QUOTE = "Từ 200.000 đồng đến dưới 500.000 đồng: tiền thế chân 2.000.000 đồng."


def _fill(question):
    return RawQuestion(qtype="fill_blank", level="recall", question=question, answer="2.000.000",
                       source_quote=DEPOSIT_QUOTE, explanation="e")


def test_recall_question_with_number_missing_from_quote_is_rejected():
    q = _fill("Nếu một cuốn sách có giá bìa là 700.000 đồng, tiền cọc sẽ là ____ đồng.")
    assert recall_number_not_in_quote(q) == "700000"
    assert "source_quote" in (check_question(q, DEPOSIT_QUOTE, reject_unverified_numbers=False) or "")


def test_recall_question_whose_numbers_are_in_the_quote_passes():
    assert recall_number_not_in_quote(_fill("Sách giá từ 200.000 đồng đến dưới 500.000 đồng thì tiền cọc là ____ đồng.")) is None
