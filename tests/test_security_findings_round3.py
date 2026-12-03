"""Rà soát lần 3 (20/11/2026): R2 bộ giới hạn không quét toàn bộ, L2 nhắc cả ca "Chờ bác sĩ" + không tắt được nhắc,
B13 production chỉ cho Ollama nội bộ, A1 che số điện thoại đọc bằng chữ / email viết tránh "@"."""

from __future__ import annotations

import time

import pytest

from core.ai.masking import mask_text


# ---------------------------------------------------------------- R2
def test_rate_limiter_new_ip_is_cheap_when_full() -> None:
    from api.throttle import RateLimiter

    lim = RateLimiter(max_requests=60, window=600, max_keys=50_000)
    for i in range(50_000):
        lim.hit(f"10.{i // 65536}.{i // 256 % 256}.{i % 256}", t=1.0)
    t0 = time.perf_counter()
    for i in range(2_000):  # botnet: mỗi yêu cầu một IP mới khi đã đầy
        lim.hit(f"172.16.{i // 256}.{i % 256}", t=2.0)
    per_req_ms = (time.perf_counter() - t0) / 2_000 * 1000
    assert len(lim) <= 50_000 and per_req_ms < 1.0, per_req_ms  # trước đây ~16 ms / yêu cầu


def test_rate_limiter_still_limits_and_forgets_stale() -> None:
    from api.throttle import RateLimiter

    lim = RateLimiter(max_requests=2, window=600, max_keys=100)
    assert [lim.hit("1.1.1.1", t=1.0) for _ in range(3)][-1] > 0
    for i in range(50):
        lim.hit(f"2.2.2.{i}", t=5.0)
    lim.hit("3.3.3.3", t=1000.0)  # quá cửa sổ → mọi khóa cũ bị bỏ
    assert len(lim) == 1


# ---------------------------------------------------------------- L2
def test_reminder_list_cannot_be_disabled_or_extreme(db, tmp_rules) -> None:  # noqa: ANN001
    from core.config import load_rules
    from core.rule_config import RuleChangeError, propose

    rules = load_rules(tmp_rules)
    with db.session_scope() as s:
        for bad in ([], [1], [30, 600]):
            with pytest.raises(RuleChangeError):
                propose(s, "channels.red_reminder_minutes", bad, "thử", role="nurse", user_id=1, rules=rules)
        assert propose(s, "channels.red_reminder_minutes", [20, 90], "thử", role="nurse", user_id=1,
                       rules=rules).status == "pending"  # cần bác sĩ duyệt


# ---------------------------------------------------------------- B13
@pytest.mark.parametrize(("url", "ok"), [
    ("http://localhost:11434", True), ("http://127.0.0.1:11434", True), ("http://192.168.1.20:11434", True),
    ("http://10.0.0.5:11434", True), ("https://ollama.example.com", False), ("http://8.8.8.8:11434", False),
    ("http://169.254.1.1:11434", False),
])
def test_production_ollama_must_be_internal(url: str, ok: bool, monkeypatch) -> None:  # noqa: ANN001
    from api.main import ollama_url_problem

    monkeypatch.delenv("OLLAMA_ALLOWED_HOSTS", raising=False)
    assert (ollama_url_problem(url) is None) is ok


def test_allowed_internal_hostname(monkeypatch) -> None:  # noqa: ANN001
    from api.main import ollama_url_problem

    monkeypatch.setenv("OLLAMA_ALLOWED_HOSTS", "ai-server.benhvien.local")
    assert ollama_url_problem("http://ai-server.benhvien.local:11434") is None
    assert ollama_url_problem("http://other.example.com") is not None


# ---------------------------------------------------------------- A1
@pytest.mark.parametrize("text", [
    "số em không chín một hai ba bốn năm sáu bảy tám", "so em khong chin mot hai ba bon nam sau bay tam",
    "gọi 09 một hai 345 sáu bảy tám nhé",
])
def test_spoken_phone_numbers_are_masked(text: str) -> None:
    r = mask_text(text, ner=False)
    assert "[SĐT]" in r.text and "chín" not in r.text and "chin" not in r.text


@pytest.mark.parametrize("text", ["mail em lan at gmail dot com", "lan.nguyen a còng yahoo chấm com chấm vn"])
def test_spoken_emails_are_masked(text: str) -> None:
    r = mask_text(text, ner=False)
    assert "[EMAIL]" in r.text and "gmail" not in r.text and "yahoo" not in r.text and " vn" not in r.text


@pytest.mark.parametrize("text", [
    "đau bụng hai ba ngày nay, năm sáu lần", "thai 32 tuần, sau ăn hai giờ đường huyết 7 8",
    "em ở tầng ba nhà số năm", "đi khám lúc bảy giờ ba mươi", "em ăn com nhà at noon",
])
def test_everyday_numbers_are_kept(text: str) -> None:
    assert mask_text(text, ner=False).text == text
