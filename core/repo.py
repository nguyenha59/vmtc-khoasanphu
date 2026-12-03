"""Lưu / đọc dữ liệu nghiệp vụ trong CSDL. Mã hóa trường nhạy cảm khi lưu."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core import audit
from core.db import now
from core.models import (
    Appointment,
    Arrival,
    ArrivalPlan,
    ImportBatch,
    NoshowPrediction,
    NoteExtraction,
    Patient,
    User,
    VisitResult,
)
from core.pipeline import ARRIVAL_CALCULATION_VERSION, PlannedAppt, ProcessResult
from core.security import AppUser, decrypt, encrypt, is_valid_phone, normalize_phone


def ensure_user(s: Session, u: AppUser) -> int:
    row = s.scalar(select(User).where(User.username == u.username))
    if row is None:
        try:
            with s.begin_nested():  # hai lần đăng nhập đầu tiên cùng lúc → một bên thắng, bên kia đọc lại
                row = User(username=u.username, name=u.name, role=u.role)
                s.add(row)
                s.flush()
        except IntegrityError:
            row = s.scalar(select(User).where(User.username == u.username))
            assert row is not None
    return row.id


def next_code(s: Session) -> str:
    n = s.scalar(select(func.count(Patient.id))) or 0
    code = f"R{n + 1:04d}"
    while s.scalar(select(Patient.id).where(Patient.code == code)) is not None:
        n += 1
        code = f"R{n + 1:04d}"
    return code


def upsert_patient(s: Session, pid: str, full_name: str, phone: str, nationality: str) -> Patient:
    p = s.scalar(select(Patient).where(Patient.pid == pid))
    if p is None:
        p = Patient(pid=pid, full_name_enc=encrypt(full_name) or "", phone_enc=encrypt(phone) or "",
                    nationality=nationality, code=next_code(s), risk_groups=[], proposed_risk_flags=[])
        s.add(p)
        s.flush()
    else:
        # File HIS là nguồn đúng: cập nhật họ tên / SĐT / quốc tịch theo lần tải mới nhất (tin nhắn dùng tên này).
        if full_name and full_name != (decrypt(p.full_name_enc) or ""):
            p.full_name_enc = encrypt(full_name) or p.full_name_enc
            from core import audit

            audit.log("patient_name_updated_from_his", "patient", p.code, {}, session=s)  # không ghi tên vào nhật ký
        # Chỉ thay khi SĐT mới hợp lệ, hoặc hồ sơ chưa có SĐT hợp lệ ("không có", "xem ghi chú" không đè số đúng).
        new_norm = normalize_phone(phone)
        if new_norm and (is_valid_phone(new_norm) or not is_valid_phone(normalize_phone(decrypt(p.phone_enc) or ""))):
            p.phone_enc = encrypt(new_norm) or p.phone_enc
        p.nationality = nationality or p.nationality
    return p


def patient_name(p: Patient) -> str:
    return decrypt(p.full_name_enc) or ""


def patient_phone(p: Patient) -> str:
    return decrypt(p.phone_enc) or ""


PREGNANCY_MAX_WEEKS = 42  # thai kỳ dài nhất – mốc đầu thai kỳ = ngày dự sinh − 42 tuần


def delivered_this_pregnancy(delivery_date: date | None, edd: date | None) -> bool:
    """Ngày sinh đã ghi thuộc LẦN MANG THAI HIỆN TẠI (không phải lần sinh trước còn sót trên hồ sơ)."""
    if delivery_date is None:
        return False
    return edd is None or delivery_date >= edd - timedelta(weeks=PREGNANCY_MAX_WEEKS)


def prenatal_link_closed(form_code: str, delivery_date: date | None, edd: date | None,
                         postpartum_codes: set[str]) -> bool:
    """Đường dẫn form THAI KỲ hết hiệu lực khi đã ghi ngày sinh của thai này – kể cả ngày sinh ghi lùi (đường dẫn tạo
    sau ngày sinh vì khoa chưa biết). Form sau sinh vẫn dùng được."""
    return form_code not in postpartum_codes and delivered_this_pregnancy(delivery_date, edd)


def last_visits(s: Session, patients: list[Patient], before: date) -> dict[int, date]:
    """Lần khám THỰC TẾ gần nhất trước ngày `before` theo patient.id.

    Ngày có danh sách khách đến: chỉ tính khi khách có tên trong danh sách (vắng = bỏ hẹn, không phải đã khám).
    Ngày chưa nhập danh sách: tạm coi lịch hẹn là lần khám (chưa biết đến hay không)."""
    if not patients:
        return {}
    ids = [p.id for p in patients]
    pid_to_id = {p.pid: p.id for p in patients}
    appts = s.execute(select(Appointment.patient_id, Appointment.appt_date).distinct()
                      .where(Appointment.patient_id.in_(ids), Appointment.appt_date < before)).all()
    imported = set(s.scalars(select(Arrival.visit_date).distinct()
                             .where(Arrival.visit_date.in_({d for _, d in appts}))).all()) if appts else set()
    came = {(pid_to_id[pid], d) for pid, d in s.execute(
        select(Arrival.pid, Arrival.visit_date).distinct()
        .where(Arrival.pid.in_(list(pid_to_id)), Arrival.visit_date < before)).all()}
    out: dict[int, date] = {}
    for pid_, d in [*((x, y) for x, y in appts if y not in imported), *came]:
        if pid_ not in out or d > out[pid_]:
            out[pid_] = d
    return out


def ga_on(p: Patient, d: date) -> tuple[int, int] | None:
    """Tuần thai tại ngày d. Đã sinh (d ≥ delivery_date) → None, không còn tuần thai."""
    if p.edd is None:
        return None
    if p.delivery_date is not None and d >= p.delivery_date:
        return None
    total = 280 - (p.edd - d).days
    if total < 0:
        return None
    # > 44 tuần = không thể xảy ra trong thai kỳ hiện tại (EDD thuộc thai kỳ cũ hoặc sai).
    if total > 44 * 7:
        return None
    return total // 7, total % 7


def stage_text(p: Patient, d: date) -> str:
    """Nhãn hiển thị: '32+1' khi mang thai, 'Hậu sản 5 ngày' sau sinh, '—' nếu không rõ."""
    if p.delivery_date is not None and d >= p.delivery_date:
        return f"Hậu sản {(d - p.delivery_date).days} ngày"
    ga = ga_on(p, d)
    return f"{ga[0]}+{ga[1]}" if ga else "—"


RISK_TO_MODULE = {"HTN": "M-THA", "PREECLAMPSIA": "M-THA", "GDM": "M-DTD"}


def _update_patient_from_note(p: Patient, plan: PlannedAppt) -> dict[str, Any]:
    info: dict[str, Any] = {}
    w, d = plan.decision.ga_weeks, plan.decision.ga_days
    ex = plan.extraction
    min_confidence = 1.0
    if ex and ex.ai:
        configured_min = ex.raw.get("min_confidence")
        if configured_min is None:
            from core.config import load_rules

            configured_min = load_rules()["arrival"]["ai_confidence_min"]
        min_confidence = float(configured_min)
    # Một đề xuất AI chưa chắc chắn không được tự ghi hồ sơ; GA đọc chắc bằng luật vẫn dùng được.
    if ex and ex.ai and ex.ai.ga_weeks is not None and not (
        ex.ai.ga_grounded and ex.ai.ga_confidence is not None and ex.ai.ga_confidence >= min_confidence
    ):
        from core.rules.note_patterns import find_ga

        grounded_ga = find_ga(plan.merged.note)
        w, d = grounded_ga if grounded_ga else (None, None)
        info["ga_ai_unverified"] = True
    if w is not None:
        appt_d = plan.merged.appt_date
        expected = ga_on(p, appt_d)
        expected_w = expected[0] + expected[1] / 7 if expected else None
        from core.ai.note_extractor import ga_inconsistent

        if ga_inconsistent(w, expected_w):
            info["ga_inconsistent"] = True
        else:
            p.edd = appt_d + timedelta(days=280 - (w * 7 + (d or 0)))
            # Ngày sinh trên hồ sơ có trước khi thai này bắt đầu → của LẦN SINH TRƯỚC: chuyển sang thai kỳ mới (bỏ
            # ngày sinh khỏi hồ sơ; giá trị cũ ghi vào audit_log ở save_his_result) để lịch form trước sinh chạy lại.
            if p.delivery_date is not None and not delivered_this_pregnancy(p.delivery_date, p.edd):
                info["previous_delivery_date"] = p.delivery_date.isoformat()
                p.delivery_date = None
                # Thai kỳ mới → xóa module theo dõi và thuốc của thai kỳ cũ; không giữ lại
                # on_insulin từ lần mang thai trước (cần xác nhận lại theo chỉ định mới).
                info["previous_risk_groups"] = list(p.risk_groups or [])
                info["previous_on_insulin"] = bool(p.on_insulin)
                p.risk_groups, p.on_insulin = [], False
    if ex and ex.ai and ex.ai.confidence >= min_confidence and ex.ai.risk_flags:
        flags = sorted(set(p.proposed_risk_flags or []) | set(ex.ai.risk_flags))
        p.proposed_risk_flags = flags
    return info


def _carry_over(s: Session, old_ids: list[int], res: ProcessResult) -> tuple[
        dict[tuple[int, date], tuple[str, str, str | None, datetime]],
        dict[tuple[int, date, time], tuple[time | None, str, int | None, datetime | None]], set[int]]:
    """Trước khi thay lịch của các ngày trong file: lấy ra những gì đã ghi trên lịch cũ để không mất.

    - Kết quả khám (VisitResult, khóa ngoại tới lịch): chuyển sang lịch mới cùng thai phụ + ngày; file mới không còn
      lịch đó (hoặc có nhiều kết quả cùng ngày) → GIỮ lịch cũ, không xóa dữ liệu khám.
    - Giờ đến điều dưỡng đã xác nhận: giữ nếu lịch mới cùng thai phụ + ngày + giờ hẹn.
    Trả (kết quả cần chuyển, xác nhận cần giữ, id lịch cũ phải giữ).
    """
    if not old_ids:
        return {}, {}, set()
    pids = {plan.merged.pid for plan in res.planned}
    id_by_pid = {pid: pk for pid, pk in s.execute(select(Patient.pid, Patient.id).where(Patient.pid.in_(pids)))} if pids else {}
    new_keys = {(id_by_pid[pl.merged.pid], pl.merged.appt_date) for pl in res.planned if pl.merged.pid in id_by_pid}
    moving: dict[tuple[int, date], tuple[str, str, str | None, datetime]] = {}
    keep_ids: set[int] = set()
    for vr, a in s.execute(select(VisitResult, Appointment).join(Appointment, VisitResult.appointment_id == Appointment.id)
                           .where(Appointment.id.in_(old_ids)).order_by(Appointment.start_time)):
        key = (a.patient_id, a.appt_date)
        if key in new_keys and key not in moving:
            moving[key] = (vr.data_enc, vr.source, vr.reference_version, vr.created_at)
            s.delete(vr)
        else:
            keep_ids.add(a.id)
    confirmed = {}
    for pl, a in s.execute(select(ArrivalPlan, Appointment).join(Appointment, ArrivalPlan.appointment_id == Appointment.id)
                           .where(Appointment.id.in_(old_ids), ArrivalPlan.status == "confirmed")):
        note = decrypt(a.note_enc) if a.note_enc else ""
        confirmed[(a.patient_id, a.appt_date, a.start_time)] = (pl.arrival_time, pl.method, pl.confirmed_by,
                                                                 pl.confirmed_at,
                                                                 plan_fingerprint(pl.proposed_time, pl.method,
                                                                                  pl.details or {}, note))
    s.flush()
    return moving, confirmed, keep_ids


def plan_fingerprint(proposed: time | None, method: str | None, details: dict[str, Any], note: str) -> tuple:
    """"Dấu vân tay" của kết quả tính mà điều dưỡng đã xác nhận: ghi chú, giờ đến tính ra (cả bản 2), dịch vụ tính giờ,
    nhịn ăn, khám chờ. Tải lại file mà dấu vân tay đổi (vd khoa sửa số phút trong danh mục) → xác nhận cũ hết hiệu lực
    (rà soát 18/11/2026: ca đã xác nhận giữ giờ cũ, khách đến muộn hơn mức cần)."""
    codes = sorted(x.get("code", "") for x in details.get("planned_services") or [] if not x.get("conditional"))
    # Không so method: xác nhận một lịch khám chờ bằng giờ cụ thể đổi method thành "manual" – so method thì lần tải
    # lại nào cũng thấy "khác". Giờ tính ra (proposed = None với khám chờ) đã đủ phân biệt.
    del method
    return (" ".join((note or "").split()).lower(), _t(proposed), details.get("arrival_alt"), tuple(codes),
            bool(details.get("fasting")))


def save_his_result(
    s: Session, res: ProcessResult, file_name: str, target_date: date, user_id: int | None
) -> int:
    batch = ImportBatch(kind="his", file_name=file_name, row_count=len(res.rows),
                        errors=res.report.as_dicts(), target_date=target_date, created_by=user_id,
                        created_at=now())
    s.add(batch)
    s.flush()
    # Thay lịch của đúng những ngày có trong file (không theo ngày đang chọn trên màn hình): chọn nhầm ngày
    # thì không xóa lịch của ngày khác, tải lại cùng file thì không bị trùng hai bộ.
    if not res.planned:  # không có lịch hợp lệ (đã chặn ở pipeline E08) – không bao giờ xóa lịch đang có
        return batch.id
    days = {plan.merged.appt_date for plan in res.planned}
    planned_pids = {plan.merged.pid for plan in res.planned}
    # source_pids: TẤT CẢ pid có trong file (kể cả hàng lỗi) – dùng để phân biệt "hàng lỗi / không hợp lệ"
    # với "bệnh nhân không còn trong file (đã hủy lịch trên HIS)".
    # - pid trong source_pids nhưng KHÔNG trong planned_pids → giữ lịch cũ (hàng lỗi).
    # - pid KHÔNG trong source_pids → xóa lịch (bệnh nhân bị hủy lịch trên HIS).
    source_pids = {r.pid for r in res.rows if r.pid}
    old_ids = list(s.scalars(
        select(Appointment.id)
        .join(Patient, Patient.id == Appointment.patient_id)
        .where(
            Appointment.appt_date.in_(days),
            or_(Patient.pid.in_(planned_pids),
                Patient.pid.notin_(source_pids) if source_pids else False),
        )
    ))
    moving, old_confirmed, keep_ids = _carry_over(s, old_ids, res)
    old_ids = [i for i in old_ids if i not in keep_ids]
    if old_ids:
        s.execute(delete(ArrivalPlan).where(ArrivalPlan.appointment_id.in_(old_ids)))
        s.execute(delete(NoteExtraction).where(NoteExtraction.appointment_id.in_(old_ids)))
        s.execute(delete(NoshowPrediction).where(NoshowPrediction.appointment_id.in_(old_ids)))
        s.execute(delete(Appointment).where(Appointment.id.in_(old_ids)))
    for plan in res.planned:
        m = plan.merged
        nat = m.nationality
        if m.nationality_guessed:
            # Đoán theo tên không ghi đè quốc tịch CỤ THỂ đã có từ cột Quốc tịch thật (khác "Việt Nam" mặc định / nhãn đoán)
            existing = s.scalar(select(Patient).where(Patient.pid == m.pid))
            stored = (existing.nationality or "") if existing is not None else ""
            if stored and stored not in ("Việt Nam", m.nationality) and "(theo tên)" not in stored:
                nat = stored
        p = upsert_patient(s, m.pid, m.full_name, m.phone or m.phone_raw, nat)
        extra = _update_patient_from_note(p, plan)
        if "previous_delivery_date" in extra:
            audit.log("new_pregnancy_from_his", "patient", p.code,
                      {"previous_delivery_date": extra["previous_delivery_date"],
                       "edd": p.edd.isoformat() if p.edd else None}, user_id=user_id, session=s)
        a = Appointment(patient_id=p.id, appt_date=m.appt_date, start_time=m.start_time, end_time=m.end_time,
                        services=m.services or plan.service_names, department=m.department, doctor=m.doctor,
                        note_enc=encrypt(m.note) if m.note else None, booking_source=m.booking_source,
                        booked_at=m.booked_at, batch_id=batch.id, merged_from=m.merged_from,
                        row_warnings=m.warnings)
        s.add(a)
        s.flush()
        moved = moving.pop((p.id, m.appt_date), None)
        if moved is not None:  # kết quả khám của lịch cũ cùng thai phụ + ngày → gắn sang lịch mới
            data_enc, source, ref_v, created = moved
            s.add(VisitResult(appointment_id=a.id, data_enc=data_enc, source=source, reference_version=ref_v,
                              created_at=created))
        ex = plan.extraction
        if m.note:
            ai = ex.ai if ex else None
            s.add(NoteExtraction(
                appointment_id=a.id,
                ga_weeks=plan.decision.ga_weeks, ga_days=plan.decision.ga_days,
                risk_flags=ai.risk_flags if ai else [],
                arrival_hint=(plan.arrival.ai_time.strftime("%H:%M") if plan.arrival.ai_time else None),
                votes=ex.votes if ex else [], confidence=ex.confidence if ex else None,
                model=ex.model if ex else None, prompt_version=ex.prompt_version if ex else None,
                rules_version=res.rules_version,
                masked_note=plan.mask.text if plan.mask and plan.mask.ok else None,
                raw={**(ex.raw if ex else {}), **extra,
                     "mask_ok": plan.mask.ok if plan.mask else True,
                     "mask_leftovers_count": len(plan.mask.leftovers) if plan.mask else 0,
                     "ai": _ai_dict(ai)},
            ))
        ap = ArrivalPlan(
            appointment_id=a.id, arrival_time=plan.arrival.arrival_time, proposed_time=plan.arrival.arrival_time,
            method="waiting" if plan.arrival.waiting else plan.arrival.method,
            confidence=ex.confidence if ex else None,
            status=plan.decision.status, reasons=plan.decision.reasons, rules_version=res.rules_version,
            details={
                "calculation_version": ARRIVAL_CALCULATION_VERSION,
                "rule_applied": plan.arrival.rule_applied,
                "ai_status": plan.ai_status,
                "rule_time": _t(plan.arrival.rule_time),
                "rule_minutes": plan.arrival.rule_minutes,
                "explicit_time": _t(plan.arrival.explicit_time),
                "ai_time": _t(plan.arrival.ai_time),
                "notes": plan.arrival.details,
                "conflict_detail": m.conflict_detail,
                "merged_from": m.merged_from,
                "max_minutes_early": plan.arrival.max_minutes_early,
                "arrival_alt": _t(plan.arrival.alt_time),
                "visit_types": plan.visit_names,
                "planned_services": [
                    {"code": x.code, "name": x.name, "why": x.why, "source": x.source, "conditional": x.conditional}
                    for sp in plan.service_plans for x in sp.services
                ],
                "maybe_services": plan.maybe_names,
                "fasting": any(sp.fasting for sp in plan.service_plans),
                "basis": plan.basis,
                "knowledge_version": next((sp.knowledge_version for sp in plan.service_plans), None),
            },
        )
        kept = old_confirmed.get((p.id, m.appt_date, m.start_time))
        if kept is not None:
            old_time, old_method, by, at, old_fp = kept
            new_fp = plan_fingerprint(ap.proposed_time, ap.method, ap.details or {}, m.note or "")
            if old_fp[2] is None:  # xác nhận trước khi có "bản 2" (chưa lưu arrival_alt) → không so bản 2
                new_fp = (*new_fp[:2], None, *new_fp[3:])
            if old_fp == new_fp:  # kết quả tính y hệt lần đã xác nhận → giữ xác nhận
                ap.arrival_time, ap.method, ap.confirmed_by, ap.confirmed_at = old_time, old_method, by, at
                ap.status = "confirmed"
                ap.details = {**(ap.details or {}), "kept_confirmation": True}
            else:  # tính lại ra kết quả khác → cần xác nhận lại, hiện cả giờ cũ và giờ mới
                old_s = _t(old_time) or "khám chờ"
                new_s = _t(ap.proposed_time) or "khám chờ"
                msg = f"Lần trước đã xác nhận {old_s} – nay tính lại ra {new_s} (giờ / dịch vụ đã đổi) – xác nhận lại"
                ap.status = "needs_review"
                ap.reasons = ["RECHECK", *[r for r in (ap.reasons or []) if r != "RECHECK"]]
                det = dict(ap.details or {})
                det["previous_confirmed"] = _t(old_time)
                det["notes"] = [msg, *(det.get("notes") or [])]
                ap.details = det
                audit.log("confirmation_invalidated", "appointment", a.id,
                          {"old": _t(old_time), "new": _t(ap.proposed_time)}, user_id=user_id, session=s)
        s.add(ap)
    audit.log("upload_his", "import_batch", batch.id,
              {"file": file_name, "rows": len(res.rows), "planned": len(res.planned),
               "auto_rate": round(res.auto_rate, 3), "rules_version": res.rules_version},
              user_id=user_id, session=s)
    return batch.id


def _t(t: time | None) -> str | None:
    return t.strftime("%H:%M") if t else None


def _ai_dict(ai: Any) -> dict[str, Any] | None:
    if ai is None:
        return None
    return {
        "explicit_arrival_time": _t(ai.explicit_arrival_time), "minutes_early": ai.minutes_early,
        "needs_fasting": ai.needs_fasting, "ga_weeks": ai.ga_weeks, "ga_days": ai.ga_days,
        "risk_flags": ai.risk_flags, "asks_confirmation": ai.asks_confirmation, "evidence": ai.evidence,
        "ga_confidence": ai.ga_confidence, "ga_grounded": ai.ga_grounded,
        "visit_type": getattr(ai, "visit_type", None), "services": list(getattr(ai, "services", []) or []),
    }


@dataclass
class PlanView:
    plan_id: int
    appointment_id: int
    patient_id: int
    code: str
    pid: str
    full_name: str
    phone: str
    nationality: str
    appt_date: date
    start_time: time
    services: list[str]
    note: str
    masked_note: str | None
    arrival_time: time | None
    proposed_time: time | None
    method: str
    confidence: float | None
    status: str
    reasons: list[str]
    details: dict[str, Any]
    merged_from: list[int]
    extraction: dict[str, Any] | None
    warnings: list[str]


def plans_for_date(s: Session, d: date, plan_id: int | None = None) -> list[PlanView]:
    """Kế hoạch giờ đến của một ngày. plan_id → chỉ một dòng (không giải mã cả ngày khi bấm xác nhận một lịch)."""
    q = (
        select(ArrivalPlan, Appointment, Patient)
        .join(Appointment, ArrivalPlan.appointment_id == Appointment.id)
        .join(Patient, Appointment.patient_id == Patient.id)
        .where(Appointment.appt_date == d)
        .order_by(Appointment.start_time, Patient.pid)
    )
    if plan_id is not None:
        q = q.where(ArrivalPlan.id == plan_id)
    out = []
    for plan, a, p in s.execute(q).all():
        ne = s.scalar(select(NoteExtraction).where(NoteExtraction.appointment_id == a.id))
        out.append(PlanView(
            plan_id=plan.id, appointment_id=a.id, patient_id=p.id, code=p.code or "", pid=p.pid,
            full_name=patient_name(p), phone=patient_phone(p), nationality=p.nationality or "",
            appt_date=a.appt_date, start_time=a.start_time, services=list(a.services or []),
            note=decrypt(a.note_enc) or "", masked_note=ne.masked_note if ne else None,
            arrival_time=plan.arrival_time, proposed_time=plan.proposed_time, method=plan.method,
            confidence=plan.confidence, status=plan.status, reasons=list(plan.reasons or []),
            details=dict(plan.details or {}), merged_from=list(a.merged_from or []),
            extraction=({"ga_weeks": ne.ga_weeks, "ga_days": ne.ga_days, "risk_flags": ne.risk_flags,
                         "confidence": ne.confidence, "model": ne.model, "prompt_version": ne.prompt_version,
                         "ai": (ne.raw or {}).get("ai"), "votes": ne.votes,
                         "ga_inconsistent": (ne.raw or {}).get("ga_inconsistent", False)} if ne else None),
            warnings=list(a.row_warnings or []),
        ))
    return out


def confirm_plan(s: Session, plan_id: int, arrival: time | None, user_id: int | None, note: str = "") -> None:
    """Xác nhận giờ đến. arrival=None → giữ là "khám chờ" (chỉ cho lịch khám chờ)."""
    plan = s.get(ArrivalPlan, plan_id)
    assert plan is not None
    if arrival is None and plan.method != "waiting":
        raise ValueError("Chỉ lịch khám chờ mới được xác nhận không có giờ đến.")
    old = plan.arrival_time
    changed = old != arrival
    plan.arrival_time = arrival
    plan.status = "confirmed"
    if changed:
        plan.method = "manual"
    plan.confirmed_by = user_id
    plan.confirmed_at = now()
    audit.log("confirm_arrival", "arrival_plan", plan_id,
              {"old": _t(old), "new": _t(arrival), "proposed": _t(plan.proposed_time), "changed": changed,
               "reasons": plan.reasons, "note": note},
              user_id=user_id, session=s)

