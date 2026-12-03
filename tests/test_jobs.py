"""Việc định kỳ (core/jobs.py): gom vàng theo giờ, gửi lại đỏ, xóa file quá hạn (#7, #8 rà soát 11/11/2026)."""

from __future__ import annotations

import os
import time
from datetime import date, datetime, timedelta

import pytest

from core import jobs
from core.ai.llm_client import MockClient


class FakeChannel:
    def __init__(self, fail: bool = False) -> None:
        self.sent, self.digests, self.fail = [], [], fail

    def send(self, payload):
        if self.fail:
            raise ConnectionError("down")
        self.sent.append(payload)

    def send_digest(self, payloads):
        self.digests.append(list(payloads))


def test_due_digest_slots_catch_up_and_no_duplicates():
    at = datetime(2026, 11, 11, 15, 0)
    assert jobs.due_digest_slots(["08:00", "14:00"], at, set()) == ["2026-11-11 08:00", "2026-11-11 14:00"]
    assert jobs.due_digest_slots(["08:00", "14:00"], at, {"2026-11-11 08:00"}) == ["2026-11-11 14:00"]
    assert jobs.due_digest_slots(["08:00", "14:00"], datetime(2026, 11, 11, 7, 59), set()) == []


@pytest.fixture()
def alerts_db(db, rules, monkeypatch):
    """Một cảnh báo vàng + một cảnh báo đỏ chưa gửi (kênh lỗi lúc tạo)."""
    from core.alerts import submit_response
    from core.config import load_forms
    from core.models import Alert, Patient
    from core.repo import upsert_patient

    forms = load_forms()
    with db.session_scope() as s:
        upsert_patient(s, "P0001", "Phạm Thị Thu", "0900000001", "Việt Nam")
        p = s.query(Patient).filter_by(code="R0001").one()
        p.edd, p.consent_status = date.today() + timedelta(days=60), "granted"
    base = {q: "Không" for q in forms.forms["F6"]["questions"] if forms.questions[q]["type"] == "yesno"}
    for extra in ({"C4": "Có"}, {"C1": "Có"}):  # sốt → vàng; ra máu → đỏ
        with db.session_scope() as s:
            submit_response(s, s.query(Patient).one(), "F6", base | extra, "", rules=rules, forms_cfg=forms,
                            client=MockClient(), alert_channel=FakeChannel(fail=True), ner=False)
    with db.session_scope() as s:
        for a in s.query(Alert):
            a.created_at = a.created_at - timedelta(minutes=10)
    ch = FakeChannel()
    monkeypatch.setattr(jobs, "get_alert_channel", lambda _r: ch)
    return ch


def test_run_digests_sends_once_per_slot(db, alerts_db):
    from core.models import Alert

    at = jobs.now().replace(hour=23, minute=0)
    assert jobs.run_digests(at) == 1
    assert len(alerts_db.digests) == 1
    assert jobs.run_digests(at) == 0 and len(alerts_db.digests) == 1  # đã gửi các mốc hôm nay → không gửi lại
    with db.session_scope() as s:
        assert s.query(Alert).filter_by(level="yellow").one().sent_at is not None


def test_retry_unsent_red(db, alerts_db):
    from core.models import Alert

    assert jobs.retry_unsent_red(jobs.now()) == 1
    assert len(alerts_db.sent) == 1
    assert jobs.retry_unsent_red(jobs.now()) == 0
    with db.session_scope() as s:
        assert s.query(Alert).filter_by(level="red").one().sent_at is not None



def test_unhandled_red_is_reminded_then_escalated_once(db, alerts_db):
    """Rà soát 20/11/2026 (L2): ca đỏ đã gửi mà vẫn "Chưa xử lý" → nhắc lại sau 30', báo bác sĩ trực sau 120'."""
    from core.models import Alert

    assert jobs.retry_unsent_red(jobs.now()) == 1  # gửi lần đầu
    with db.session_scope() as s:
        created = s.query(Alert).filter_by(level="red").one().created_at
    assert jobs.remind_unhandled_red(created + timedelta(minutes=20)) == 0
    assert jobs.remind_unhandled_red(created + timedelta(minutes=31)) == 1
    assert "NHẮC LẠI" in alerts_db.sent[-1].reminder
    assert jobs.remind_unhandled_red(created + timedelta(minutes=40)) == 0  # mỗi mốc một lần
    assert jobs.remind_unhandled_red(created + timedelta(minutes=121)) == 1
    assert "BÁC SĨ TRỰC" in alerts_db.sent[-1].reminder
    assert jobs.remind_unhandled_red(created + timedelta(hours=5)) == 0


def test_closed_red_is_not_reminded_and_late_start_sends_highest_stage_only(db, alerts_db):
    from core.models import Alert

    jobs.retry_unsent_red(jobs.now())
    with db.session_scope() as s:
        created = s.query(Alert).filter_by(level="red").one().created_at
    n0 = len(alerts_db.sent)
    assert jobs.remind_unhandled_red(created + timedelta(hours=3)) == 1  # máy chủ bật lại muộn: chỉ 1 tin
    assert len(alerts_db.sent) == n0 + 1 and "BÁC SĨ TRỰC" in alerts_db.sent[-1].reminder
    with db.session_scope() as s:
        s.query(Alert).filter_by(level="red").one().status = "closed"
    assert jobs.remind_unhandled_red(created + timedelta(hours=6)) == 0


def _handle(db, status: str, at):  # noqa: ANN001, ANN202 – ghi xử trí như màn Cảnh báo, đặt thời điểm cho test
    from core.alerts import handle_alert
    from core.models import Alert

    with db.session_scope() as s:
        aid = s.query(Alert).filter_by(level="red").one().id
        handle_alert(s, aid, None, status=status, note="Synthetic", final_level=None)
        s.query(Alert).filter_by(id=aid).one().handled_at = at


def test_escalated_after_all_open_reminders_still_reminds_doctor(db, alerts_db):
    """Rà soát lần 4 (L8): đã nhắc đủ 30' + 120' khi "Chưa xử lý", chuyển bác sĩ ở phút 130 → bác sĩ vẫn được nhắc
    (mốc tính lại từ lúc chuyển)."""
    from core.models import Alert

    jobs.retry_unsent_red(jobs.now())
    with db.session_scope() as s:
        created = s.query(Alert).filter_by(level="red").one().created_at
    assert jobs.remind_unhandled_red(created + timedelta(minutes=31)) == 1
    assert jobs.remind_unhandled_red(created + timedelta(minutes=121)) == 1
    _handle(db, "escalated", created + timedelta(minutes=130))
    assert jobs.remind_unhandled_red(created + timedelta(minutes=150)) == 0  # mới chuyển 20'
    assert jobs.remind_unhandled_red(created + timedelta(minutes=161)) == 1
    assert "chờ bác sĩ" in alerts_db.sent[-1].reminder.lower()
    assert jobs.remind_unhandled_red(created + timedelta(minutes=251)) == 1
    assert "BÁC SĨ TRỰC" in alerts_db.sent[-1].reminder
    assert jobs.remind_unhandled_red(created + timedelta(hours=8)) == 0


def test_called_but_not_closed_is_reminded(db, alerts_db):
    """L8: điều dưỡng chỉ bấm "Lưu" (thai phụ không nghe máy) – ca "Đã gọi" chưa đóng vẫn được nhắc."""
    from core.models import Alert

    jobs.retry_unsent_red(jobs.now())
    with db.session_scope() as s:
        created = s.query(Alert).filter_by(level="red").one().created_at
    _handle(db, "called", created + timedelta(minutes=10))
    assert jobs.remind_unhandled_red(created + timedelta(minutes=35)) == 0  # 25' kể từ lúc gọi
    assert jobs.remind_unhandled_red(created + timedelta(minutes=41)) == 1
    assert "đã gọi nhưng chưa xong" in alerts_db.sent[-1].reminder.lower()


def test_escalated_red_waiting_for_doctor_is_reminded(db, alerts_db):
    """Rà soát lần 3 (L2 phần còn lại): ca đã chuyển "Chờ bác sĩ" mà bác sĩ chưa quyết định cũng được nhắc."""
    from core.models import Alert

    jobs.retry_unsent_red(jobs.now())
    with db.session_scope() as s:
        red = s.query(Alert).filter_by(level="red").one()
        red.status, created = "escalated", red.created_at
    assert jobs.remind_unhandled_red(created + timedelta(minutes=31)) == 1
    assert "chờ bác sĩ" in alerts_db.sent[-1].reminder.lower()

def test_purge_all_removes_old_exports(tmp_path, rules):
    from core.retention import purge_all

    old = time.time() - (int(rules["retention_days"]) + 1) * 86400
    for folder in ("uploads", "exports", "outbox"):
        (tmp_path / folder).mkdir()
        f_old, f_new = tmp_path / folder / "old.xlsx", tmp_path / folder / "new.xlsx"
        f_old.write_text("x")
        f_new.write_text("x")
        os.utime(f_old, (old, old))
    assert purge_all(rules, tmp_path) == {"uploads": 1, "exports": 1, "outbox": 1}
    assert all((tmp_path / f / "new.xlsx").exists() and not (tmp_path / f / "old.xlsx").exists()
               for f in ("uploads", "exports", "outbox"))


def test_daily_maintenance_once_a_day_and_cleans_sessions(db, monkeypatch):
    from core.models import UserSession

    monkeypatch.setattr(jobs, "purge_all", lambda _r: {"uploads": 0, "exports": 0, "outbox": 0})
    at = jobs.now()
    with db.session_scope() as s:
        s.add(UserSession(sid_hash="a" * 64, username="nurse", user_id=1, created_at=at - timedelta(days=3),
                          expires_at=at - timedelta(days=2)))
        s.add(UserSession(sid_hash="b" * 64, username="nurse", user_id=1, created_at=at,
                          expires_at=at + timedelta(hours=12)))
    assert jobs.daily_maintenance(at)["sessions"] == 1
    assert jobs.daily_maintenance(at) is None  # đã chạy hôm nay
    with db.session_scope() as s:
        assert [x.sid_hash for x in s.query(UserSession)] == ["b" * 64]
