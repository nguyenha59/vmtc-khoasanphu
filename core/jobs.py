"""Việc định kỳ chạy nền trong máy chủ API (mỗi phút):

1. Gửi bản gom cảnh báo VÀNG đúng các mốc `channels.yellow_digest_times` (trước đây chỉ gửi khi có người bấm nút).
   Máy chủ khởi động lại sau mốc → gửi bù; mỗi mốc ghi vào audit_log nên không gửi trùng.
2. Gửi lại cảnh báo ĐỎ chưa gửi được (kênh gửi lỗi lúc tạo – xem core.alerts._send_after_commit).
   Ca ĐỎ đã gửi mà vẫn "Chưa xử lý" quá `channels.red_reminder_minutes` → nhắc lại / báo bác sĩ trực (mỗi mốc 1 lần).
3. Mỗi ngày một lần: xóa file uploads / exports / outbox quá `retention_days`, dọn phiên đăng nhập đã hết hạn.

Không gọi mạng trong lúc đang giữ khóa ghi CSDL: luôn đọc → gửi → ghi.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import replace
from datetime import datetime, timedelta

from sqlalchemy import delete, select

from core import audit
from core.alerts import claim_send, mark_sent, payload_for, release_claim, send_yellow_digest
from core.channels import get_alert_channel
from core.config import load_rules
from core.db import now, session_scope
from core.models import Alert, Assessment, AuditLog, FormResponse, Patient, UserSession
from core.retention import purge_all

log = logging.getLogger(__name__)
RED_RETRY_AFTER = timedelta(minutes=2)  # để lần gửi ngay sau khi lưu (after_commit) chạy trước


def due_digest_slots(times: list[str], at: datetime, done: set[str]) -> list[str]:
    """Các mốc hôm nay đã tới giờ mà chưa gửi. Hàm thuần."""
    today = at.date().isoformat()
    out = []
    for t in times:
        hh, mm = (int(x) for x in t.split(":"))
        slot = f"{today} {hh:02d}:{mm:02d}"
        if (at.hour, at.minute) >= (hh, mm) and slot not in done:
            out.append(slot)
    return out


def _done(action: str, prefix: str) -> set[str]:
    with session_scope() as s:
        return {e for (e,) in s.execute(select(AuditLog.entity_id).where(AuditLog.action == action,
                                                                         AuditLog.entity_id.like(f"{prefix}%")))}


def run_digests(at: datetime) -> int:
    rules = load_rules()
    slots = due_digest_slots(list(rules["channels"]["yellow_digest_times"]), at,
                             _done("auto_yellow_digest", at.date().isoformat()))
    if not slots:
        return 0
    with session_scope() as s:
        n = send_yellow_digest(s, get_alert_channel(rules))  # đọc → gửi → ghi sent_at
        for slot in slots:
            audit.log("auto_yellow_digest", "slot", slot, {"count": n}, session=s)
    return n


def retry_unsent_red(at: datetime) -> int:
    rules = load_rules()
    channel = get_alert_channel(rules)
    with session_scope() as s:
        rows = s.execute(
            select(Alert, Assessment, Patient)
            .join(Assessment, Alert.assessment_id == Assessment.id)
            .join(FormResponse, Assessment.response_id == FormResponse.id)
            .join(Patient, FormResponse.patient_id == Patient.id)
            # Mọi ca đỏ CHƯA ĐÓNG chưa gửi được (kể cả đã gọi / chờ bác sĩ): bác sĩ vẫn phải nhận thông báo.
            .where(Alert.level == "red", Alert.sent_at.is_(None), Alert.status != "closed",
                   Alert.created_at <= at - RED_RETRY_AFTER)
        ).all()
        todo = [(a.id, payload_for(a, p, list((asm.findings or {}).get("reasons", [])), at)) for a, asm, p in rows]
    sent = 0
    for alert_id, payload in todo:  # mỗi cảnh báo một giao dịch ngắn, gửi mạng ngoài giao dịch
        # Giành quyền gửi có thời hạn (core.alerts.claim_send): không gửi trùng khi chạy song song; sent_at chỉ ghi
        # SAU khi kênh nhận tin → tiến trình dừng giữa chừng thì lần chạy sau SEND_LEASE gửi lại.
        with session_scope() as s:
            claim = claim_send(s, alert_id, at)
        if claim is None:
            continue
        try:
            channel.send(payload)
        except Exception as e:  # noqa: BLE001
            with session_scope() as s:  # trả quyền lại để lần sau thử tiếp
                release_claim(s, [alert_id], claim)
            audit.log("alert_send_failed", "alert", alert_id, {"error": type(e).__name__, "retry": True})
            continue
        with session_scope() as s:
            mark_sent(s, [alert_id])
        audit.log("alert_resent", "alert", alert_id)
        sent += 1
    return sent


REMINDER_TEXT = {
    "open": ("NHẮC LẠI: ca đỏ chưa ai xử lý sau {m} phút", "BÁO BÁC SĨ TRỰC: ca đỏ chưa ai xử lý sau {m} phút"),
    # Đã gọi nhưng chưa đóng (vd thai phụ không nghe máy, điều dưỡng chỉ bấm "Lưu") – rà soát lần 4, L8.
    "called": ("NHẮC LẠI: ca đỏ đã gọi nhưng chưa xong sau {m} phút",
               "BÁO BÁC SĨ TRỰC: ca đỏ đã gọi nhưng chưa xong sau {m} phút"),
    # Ca đã chuyển bác sĩ ("Chờ bác sĩ") mà bác sĩ chưa quyết định (rà soát lần 3, L2 phần còn lại).
    "escalated": ("NHẮC LẠI: ca đỏ chờ bác sĩ quyết định sau {m} phút",
                  "BÁO BÁC SĨ TRỰC: ca đỏ chờ bác sĩ chưa quyết định sau {m} phút"),
}


def remind_unhandled_red(at: datetime) -> int:
    """Ca ĐỎ đã gửi mà chưa đóng – "Chưa xử lý" (open), "Đã gọi" (called) hoặc "Chờ bác sĩ" (escalated) – quá mốc
    `channels.red_reminder_minutes` → gửi lại kèm chữ nhắc.

    Mốc tính từ LẦN ĐỔI TRẠNG THÁI / GHI XỬ TRÍ GẦN NHẤT (handled_at; chưa ai xử lý thì từ lúc tạo) – rà soát lần 4
    (L8): trước đây tính từ lúc tạo và mỗi mốc chỉ một lần cho cả cảnh báo, nên ca chuyển bác sĩ sau khi đã nhắc đủ
    các mốc thì bác sĩ không bao giờ được nhắc. Mỗi giai đoạn (trạng thái + thời điểm) có bộ mốc riêng, mỗi mốc gửi
    một lần (audit_log `alert_red_reminder`, mã "<alert_id>@<giai đoạn>:<mốc>"). Máy chủ tắt lâu, bật lại khi đã
    qua nhiều mốc → chỉ gửi mốc cao nhất (không dội nhiều tin cùng lúc)."""
    rules = load_rules()
    stages = [int(m) for m in ((rules.get("channels") or {}).get("red_reminder_minutes") or []) if int(m) > 0]
    if not stages:
        return 0
    channel = get_alert_channel(rules)
    done = _done("alert_red_reminder", "")
    with session_scope() as s:
        rows = s.execute(
            select(Alert, Assessment, Patient)
            .join(Assessment, Alert.assessment_id == Assessment.id)
            .join(FormResponse, Assessment.response_id == FormResponse.id)
            .join(Patient, FormResponse.patient_id == Patient.id)
            .where(Alert.level == "red", Alert.status.in_(tuple(REMINDER_TEXT)), Alert.sent_at.is_not(None),
                   Alert.created_at <= at - timedelta(minutes=min(stages)))
        ).all()
        todo = []
        for a, asm, p in rows:
            since = max(a.created_at, a.handled_at or a.created_at)
            phase = f"{a.id}@{a.status}-{since:%Y%m%d%H%M%S}"
            due = [i for i, m in enumerate(stages) if since <= at - timedelta(minutes=m)]
            if not due or f"{phase}:{due[-1]}" in done:
                continue
            payload = payload_for(a, p, list((asm.findings or {}).get("reasons", [])), at)
            texts = REMINDER_TEXT[a.status]
            text = texts[min(due[-1], len(texts) - 1)].format(m=stages[due[-1]])
            todo.append((a.id, phase, due, replace(payload, reminder=text)))
    sent = 0
    for alert_id, phase, due, payload in todo:
        try:
            channel.send(payload)
        except Exception as e:  # noqa: BLE001 – lần sau (1 phút) thử lại
            audit.log("alert_send_failed", "alert", alert_id, {"error": type(e).__name__, "reminder": True})
            continue
        for i in due:  # mốc thấp hơn coi như đã qua – không gửi bù
            if f"{phase}:{i}" not in done:
                audit.log("alert_red_reminder", "alert", f"{phase}:{i}", {"minutes": stages[i], "sent": i == due[-1], "rules_version": rules.rules_version})
        sent += 1
    return sent


def daily_maintenance(at: datetime) -> dict[str, int] | None:
    day = at.date().isoformat()
    if _done("daily_maintenance", day):
        return None
    rules = load_rules()
    purged = purge_all(rules)
    with session_scope() as s:
        from core.config import load_forms
        from core.patients import auto_apply_form_plans

        purged["auto_form_plans"] = len(auto_apply_form_plans(s, at.date(), rules, load_forms()))
        res = s.execute(delete(UserSession).where(UserSession.expires_at < at - timedelta(days=1)))
        out = {**purged, "sessions": res.rowcount or 0}  # type: ignore[attr-defined]
        audit.log("daily_maintenance", "date", day, out, session=s)
    return out


def tick(at: datetime | None = None) -> None:
    at = at or now()
    for job in (run_digests, retry_unsent_red, remind_unhandled_red, daily_maintenance):
        try:
            job(at)
        except Exception:  # một việc lỗi không làm dừng các việc khác / vòng lặp
            log.exception("Việc định kỳ %s lỗi", job.__name__)


_stop = threading.Event()
_thread: threading.Thread | None = None


def start(interval_seconds: int = 60) -> None:
    """Chạy nền trong tiến trình API. Tắt bằng APP_JOBS=0 (test, hoặc khi chạy nhiều tiến trình)."""
    global _thread
    if os.environ.get("APP_JOBS", "1") == "0" or (_thread is not None and _thread.is_alive()):
        return
    _stop.clear()

    def loop() -> None:
        while not _stop.is_set():
            tick()
            _stop.wait(interval_seconds)

    _thread = threading.Thread(target=loop, name="tl-jobs", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
