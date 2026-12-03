"""Opt-in second-pass logic review; synthetic, isolated data; no application fixes.

Run explicitly: python -m pytest tests/logic_review_repros_20261201.py -q --tb=short
Assertions describe intended business behavior, so confirmed bugs fail.
"""

from __future__ import annotations

from datetime import date, time, timedelta

import pandas as pd
from sqlalchemy import select
from test_security_audit_review import login
from test_security_audit_review import review as review  # noqa: F401


def his_frame(day, names=("AUDIT-A", "AUDIT-B"), note="Thai 30w"):
    return pd.DataFrame([
        {"HN": pid, "Patient Name": f"Synthetic Patient {i}", "Mobile": f"090000000{i + 1}",
         "Appointment Start Date Time": f"{day} {9 + i:02d}:00:00",
         "Appointment Resource": "Synthetic Doctor", "Appointment Comment": note}
        for i, pid in enumerate(names)
    ])


def import_his(review, raw, day):
    from core.config import load_his_columns, load_rules
    from core.pipeline import process_his
    from core.repo import save_his_result

    result = process_his(raw, load_his_columns(), load_rules(), day, client=None, ner=False)
    assert result.ok, result.report.as_dicts()
    with review.db.session_scope() as s:
        save_his_result(s, result, "synthetic-logic-review.xlsx", day, None)
    return result


def test_complete_his_reimport_removes_cancelled_patient_booking(review):
    from core.models import Appointment, Patient

    day = review.today + timedelta(days=1)
    raw = his_frame(day)
    import_his(review, raw, day)
    login(review)
    plans = review.client.get("/api/appointments", params={"d": day.isoformat()}).json()["items"]
    assert len(plans) == 2
    for plan in plans:
        hour = int(plan["start_time"].split(":")[0])
        confirmed = review.client.post(f"/api/appointments/plan/{plan['plan_id']}/confirm", json={
            "d": day.isoformat(), "arrival_time": f"{hour - 1:02d}:45",
        })
        assert confirmed.status_code == 200, confirmed.text
    import_his(review, raw.iloc[:1].copy(), day)
    with review.db.session_scope() as s:
        pids = list(s.scalars(select(Patient.pid).join(Appointment, Appointment.patient_id == Patient.id)
                             .where(Appointment.appt_date == day)))
    exported = review.client.post("/api/appointments/export", params={"d": day.isoformat()})
    assert exported.status_code == 200, exported.text
    n_sms = sum(item["rows"] for item in exported.json()["files"] if "_ban2" not in item["name"])
    assert pids == ["AUDIT-A"] and n_sms == 1, (
        f"Cancelled booking missing from the new complete export survives and receives a fresh reminder: {pids}, {n_sms=}"
    )


def test_patient_created_without_edd_is_visible_in_patient_search(review):
    login(review)
    created = review.client.post("/api/patients", json={
        "pid": "SYNTHNEW", "full_name": "Synthetic New Patient", "phone": "0900000003", "edd": None,
    })
    assert created.status_code == 201, created.text
    response = review.client.get("/api/patients", params={"q": "SYNTHNEW"})
    assert response.status_code == 200
    assert any(p["patient_id"] == created.json()["patient_id"] for p in response.json()["items"]), (
        f"Successfully created optional-EDD record cannot be found by PID: {response.json()}"
    )


def test_new_pregnancy_requires_fresh_confirmation_of_old_modules_and_insulin(review):
    from core.models import Patient

    with review.db.session_scope() as s:
        patient = s.get(Patient, review.pid)
        patient.delivery_date = review.today - timedelta(days=500)
        patient.edd = patient.delivery_date + timedelta(days=3)
        patient.risk_groups, patient.proposed_risk_flags, patient.on_insulin = ["M-DTD"], ["GDM"], True
    import_his(review, his_frame(review.today, ("AUDIT-A",), note="Thai 12w"), review.today)
    login(review)
    result = review.client.get(f"/api/patients/{review.pid}/form-plan")
    assert result.status_code == 200, result.text
    with review.db.session_scope() as s:
        p = s.get(Patient, review.pid)
        assert p.edd == review.today + timedelta(days=196) and p.delivery_date is None
    assert "M-DTD" not in result.json()["confirmed"] and not result.json()["insulin"], (
        f"Old-pregnancy confirmation and medication status are active in the new episode: {result.json()}"
    )


def test_new_pregnancy_not_rejected_using_impossible_old_gestational_age(review):
    from core.models import Patient

    with review.db.session_scope() as s:
        p = s.get(Patient, review.pid)
        p.edd, p.delivery_date = review.today - timedelta(days=500), None
    result = import_his(review, his_frame(review.today, ("AUDIT-A",), note="Thai 12w"), review.today)
    with review.db.session_scope() as s:
        observed = s.get(Patient, review.pid).edd
    assert observed == review.today + timedelta(days=196), (
        f"A clear new-pregnancy HIS record was compared to impossible old GA and discarded: {observed=}, "
        f"new_ga={result.planned[0].decision.ga_weeks}"
    )


def test_stale_form_plan_edit_does_not_remove_another_nurses_new_module(review):
    login(review)
    path = f"/api/patients/{review.pid}/form-plan"
    before = review.client.get(path)
    assert before.status_code == 200 and before.json()["confirmed"] == []
    newer = review.client.put(path, json={"codes": ["M-DTD"], "insulin": True})
    assert newer.status_code == 200, newer.text
    saved = review.client.put(path, json={"codes": ["M-THA"], "insulin": False})
    assert saved.status_code == 409 or "M-DTD" in saved.json().get("confirmed", []), (
        f"An older editor silently removed newly confirmed diabetes monitoring: HTTP {saved.status_code}, {saved.json()}"
    )


def test_reopened_alert_starts_a_new_reminder_phase_at_reopen_time(review, monkeypatch):
    from test_review_fixes_final import add_alert

    from core.alerts import reopen_from_review
    from core.channels.alert_mock import MockAlertChannel
    from core.db import now
    from core.jobs import remind_unhandled_red
    from core.models import Alert, AlertReview

    alert_id = add_alert(review, status="closed")
    original_time = now() - timedelta(hours=2)
    with review.db.session_scope() as s:
        alert = s.get(Alert, alert_id)
        alert.handled_at, alert.final_level = original_time, "false_alarm"
        alert.created_at, alert.sent_at = original_time - timedelta(hours=1), original_time - timedelta(hours=1)
        r = AlertReview(alert_id=alert_id, kind="downgrade_review", status="pending", created_at=original_time)
        s.add(r)
        s.flush()
        review_id = r.id
    reopened_at = now()
    with review.db.session_scope() as s:
        reopen_from_review(s, review_id, None)
    with review.db.session_scope() as s:
        alert = s.get(Alert, alert_id)
        assert alert.status == "escalated"
        inherited_time = alert.handled_at
    channel = MockAlertChannel(review.tmp_path / "synthetic-reopened-reminders.jsonl")
    monkeypatch.setattr("core.jobs.get_alert_channel", lambda rules: channel)
    count = remind_unhandled_red(now())
    assert count == 0 and not channel.sent, (
        f"Newly reopened case is immediately escalated as overdue: {inherited_time=}, {reopened_at=}, "
        f"reminders={[p.reminder for p in channel.sent]}"
    )


def test_form_export_rechecks_module_removed_while_selecting_questions(review, monkeypatch):
    from core.channels.sms_mock import MockSmsChannel
    from core.db import now
    from core.models import Appointment, Patient, PatientProgram

    day = date(2026, 12, 3)  # Thursday: M-THA due; GA 38 => no routine milestone.
    monkeypatch.setattr("api.routers.form_schedule._today", lambda: day)
    channel = MockSmsChannel()
    monkeypatch.setattr("api.routers.form_schedule.get_sms_channel", lambda rules: channel)
    monkeypatch.setattr("api.routers.form_schedule.selector_client", lambda rules: None)
    with review.db.session_scope() as s:
        p = s.get(Patient, review.pid)
        p.edd, p.risk_groups = day + timedelta(days=14), ["M-THA"]
        for a in s.scalars(select(Appointment).where(Appointment.patient_id == p.id)):
            a.appt_date = day - timedelta(days=10)
        s.add(PatientProgram(patient_id=p.id, in_package=True,
                             package_name="Synthetic package", updated_at=now()))

    def select_then_remove(*args, **kwargs):
        with review.db.session_scope() as s:
            s.get(Patient, review.pid).risk_groups = []
        return {}

    monkeypatch.setattr("api.routers.form_schedule.precompute_selections", select_then_remove)
    login(review)
    result = review.client.post("/api/form-schedule/export")
    assert result.status_code == 200, result.text
    assert result.json()["ok"] == 0 and not channel.sent, (
        f"Stopped monitoring module was still exported after selection: {result.json()}, sends={len(channel.sent)}"
    )


def test_expired_token_from_previous_module_does_not_trigger_current_module_call(review):
    from core.db import now
    from core.forms import module_call_list
    from core.models import FormToken, Patient

    at = now()
    with review.db.session_scope() as s:
        p = s.get(Patient, review.pid)
        p.risk_groups = ["M-DTD"]  # Old M-THA was explicitly stopped; diabetes is now followed.
        for i in range(2):
            s.add(FormToken(token=f"synthetic-old-hypertension-{i}", patient_id=p.id, form_code="M-THA",
                            created_at=at - timedelta(days=7 + i), expires_at=at - timedelta(days=1), used_at=None))
    with review.db.session_scope() as s:
        rows = module_call_list(s, at, 48)
    assert not any(p.id == review.pid for p, _forms in rows), (
        f"Old stopped module appears as missed reports for current monitoring: {[(p.code, forms) for p, forms in rows]}"
    )


def test_profile_keeps_historical_gestational_age_when_patient_starts_new_pregnancy(review):
    from core.models import Appointment, NoteExtraction, Patient

    old_day = review.today - timedelta(days=500)
    with review.db.session_scope() as s:
        p = s.get(Patient, review.pid)
        p.edd = old_day + timedelta(days=280 - 142)
        a = Appointment(patient_id=p.id, appt_date=old_day, start_time=time(9), services=[])
        s.add(a)
        s.flush()
        old_id = a.id
        s.add(NoteExtraction(appointment_id=a.id, ga_weeks=20, ga_days=2,
                             risk_flags=[], votes=[], raw={}, rules_version="synthetic"))
    login(review)
    before = review.client.get("/api/profile", params={"q": review.code})
    assert before.status_code == 200, before.text
    old = next(v for v in before.json()["visits"] if v["id"] == old_id)
    assert old["ga"] == "20+2"
    with review.db.session_scope() as s:
        s.get(Patient, review.pid).edd = review.today + timedelta(days=138)
    after = review.client.get("/api/profile", params={"q": review.code})
    assert after.status_code == 200, after.text
    observed = next(v for v in after.json()["visits"] if v["id"] == old_id)
    assert observed["ga"] == "20+2", f"A later pregnancy rewrites the displayed old clinical visit: {observed}"


def test_profile_query_does_not_choose_wrong_patient_when_pid_matches_someones_code(review):
    login(review)
    created = review.client.post("/api/patients", json={
        "pid": review.code, "full_name": "Synthetic Different Person", "phone": "0900000003",
        "edd": (review.today + timedelta(days=70)).isoformat(),
    })
    assert created.status_code == 201, created.text
    other_id = created.json()["patient_id"]
    result = review.client.get("/api/profile", params={"q": review.code})
    assert result.status_code == 409, (
        f"PID search silently opens a different person's code-matched record: "
        f"expected PID owner {other_id}, got HTTP {result.status_code} {result.json().get('patient_id')}"
    )
