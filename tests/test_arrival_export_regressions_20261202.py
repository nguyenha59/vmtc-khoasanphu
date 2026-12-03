"""Regression coverage for the six reported arrival-export errors; synthetic data only."""

from __future__ import annotations

import io
from datetime import date, datetime, time

import openpyxl
import pandas as pd
import pytest
from test_security_audit_review import login
from test_security_audit_review import review as review  # noqa: F401
from test_security_browser_review import browser as browser  # noqa: F401

from core.ai.llm_client import MockClient
from core.ai.masking import mask_text
from core.pipeline import process_his
from core.rules.note_patterns import find_ga

DAY = date(2026, 12, 3)


def synthetic_schedule() -> pd.DataFrame:
    visits = [
        ("SYN-PACKAGE", "09:00", "dky gói thai 27w"),
        ("SYN-LEEP", "12:00", "Chuẩn bị hồ sơ làm LEEP, KH tới 10h"),
        ("SYN-MERGED", "11:00", "Khám mốc 31 tuần"),
        ("SYN-MERGED", "10:30", "Siêu âm 4d tuần 31"),
        ("SYN-FOLLOWUP", "14:00", "tk sau hút buồng tử cung/phá thai nội khoa"),
    ]
    return pd.DataFrame([
        {"HN": pid, "Patient Name": f"Synthetic Patient {pid}", "Mobile": f"090000100{i}",
         "Appointment Start Date Time": datetime.combine(DAY, time.fromisoformat(hhmm)),
         "Appointment Resource": "BS. Lê Văn Khoa", "Appointment Comment": note}
        for i, (pid, hhmm, note) in enumerate(visits, 1)
    ])


@pytest.fixture(params=[None, MockClient()], ids=["no-ai", "mock-ai"])
def plans(request, his_cfg, rules):
    result = process_his(synthetic_schedule(), his_cfg, rules, DAY, client=request.param, ner=False)
    assert result.ok, result.report.as_dicts()
    return {p.merged.pid: p for p in result.planned}


def test_package_labs_and_ultrasound_take_90_minutes_without_false_warnings(plans):
    p = plans["SYN-PACKAGE"]
    assert p.service_plans[0].floor_minutes == 90
    assert p.arrival.arrival_time == time(7, 30)
    assert not {"OVER_CAP", "LAB_CONFIRM", "OPEN_TIME"}.intersection(p.decision.reasons)
    assert p.decision.status == "auto"
    assert "song song" in p.arrival.rule_applied and "75" in p.arrival.rule_applied


def test_preparation_does_not_clear_fasting_required_by_selected_procedure(plans):
    p = plans["SYN-LEEP"]
    assert any(sp.has("THU_THUAT") and sp.fasting for sp in p.service_plans)
    assert p.arrival.arrival_time == time(10)


def test_merged_ultrasound_has_ga_and_no_unrequested_doppler(plans):
    p = plans["SYN-MERGED"]
    assert all(sp.ga_weeks == 31 for sp in p.service_plans)
    assert all(not sp.has("DOPPLER") for sp in p.service_plans)
    assert set(p.service_names) == {"Siêu âm 4D / hình thái", "Khám bác sĩ"}
    assert p.arrival.arrival_time == time(9, 45)
    assert not any("không có tuần thai" in note for note in p.arrival.details)


def test_medical_phrase_survives_doctor_name_masking(plans):
    p = plans["SYN-FOLLOWUP"]
    assert p.mask and p.mask.ok
    assert "phá thai nội khoa" in p.mask.text
    assert "[BS]" not in p.mask.text


@pytest.mark.parametrize(("note", "expected"), [
    ("Siêu âm 4d tuần 31", (31, None)),
    ("sieu am 4d tuan 31", (31, None)),
    ("Khám mốc 31 tuần", (31, None)),
    ("Thai tuần 31 ngày 2", (31, 2)),
    ("Thai tuần 31, 2 ngày", (31, 2)),
    ("Thai tuần 3", None),
    ("Thai tuần 43", None),
    ("Thai tuần 131", None),
])
def test_gestational_age_week_prefix_and_bounds(note, expected):
    assert find_ga(note) == expected


def test_doppler_requires_written_request_even_if_ai_adds_it(rules):
    from core.pipeline import plan_services
    from core.rules.arrival import NoteAI
    from core.rules.merge import MergedAppt, Slot

    note = "Khám mốc 31 tuần"
    m = MergedAppt(pid="SYN-AI", appt_date=DAY, start_time=time(11), end_time=None,
                   services=[], note=note, full_name="Synthetic Patient", phone="0900001006",
                   phone_raw="", nationality="Việt Nam", department="", doctor="",
                   booking_source="", booked_at=None, slots=[Slot(time(11), "", note)])
    ai = NoteAI(ok=True, confidence=1.0, ga_weeks=31, visit_type="ANC", services=["KHAM", "DOPPLER"])
    inferred, _, _ = plan_services(m, ai, rules)
    assert not inferred[0].has("DOPPLER")
    m.note = "Khám mốc 31 tuần, Doppler"
    m.slots = [Slot(time(11), "", m.note)]
    explicit, _, _ = plan_services(m, ai, rules)
    assert explicit[0].has("DOPPLER")


def test_medical_shield_preserves_terms_and_still_masks_named_people():
    result = mask_text("phá thai nội khoa, BS Lê Văn Khoa", doctor_names=["BS. Lê Văn Khoa"], ner=False)
    assert result.ok and "phá thai nội khoa" in result.text
    assert "Lê" not in result.text and "[BS]" in result.text
    patient = mask_text("Nội Khoa", full_name="Nội Khoa", ner=False)
    assert patient.ok and "[TÊN]" in patient.text and "Khoa" not in patient.text
    doctor = mask_text("Nội Khoa", doctor_names=["BS. Nội Khoa"], ner=False)
    assert doctor.ok and "[BS]" in doctor.text and "Khoa" not in doctor.text


def test_upload_and_xlsx_export_include_all_six_corrections(review, monkeypatch):
    from api.routers import appointments
    from core.models import ArrivalPlan

    monkeypatch.setattr(appointments, "default_ner", lambda: None)
    login(review)
    buf = io.BytesIO()
    synthetic_schedule().to_excel(buf, index=False)
    uploaded = review.client.post("/api/appointments/upload", data={"d": DAY.isoformat(), "use_ai": "false"},
                                  files={"file": ("synthetic.xlsx", buf.getvalue(),
                                                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert uploaded.status_code == 200 and uploaded.json()["ok"], uploaded.text
    items = review.client.get("/api/appointments", params={"d": DAY.isoformat()}).json()["items"]
    assert len(items) == 4
    assert all(len(p["visit_types"]) == len(set(p["visit_types"])) for p in items)
    # Historical records can already contain duplicate labels. Reading/export must normalize those too.
    with review.db.session_scope() as s:
        p = s.get(ArrivalPlan, items[0]["plan_id"])
        p.details = {**p.details, "visit_types": p.details["visit_types"] * 2}
    listed = review.client.get("/api/appointments", params={"d": DAY.isoformat()}).json()["items"]
    assert all(len(p["visit_types"]) == len(set(p["visit_types"])) for p in listed)
    exported = review.client.get("/api/appointments/arrivals-xlsx", params={"d": DAY.isoformat()})
    assert exported.status_code == 200
    sheet = openpyxl.load_workbook(io.BytesIO(exported.content), data_only=True).active
    records = [dict(zip(next(sheet.values), row, strict=True)) for row in list(sheet.values)[1:]]
    by_pid = {r["HN"]: r for r in records}
    package = by_pid["SYN-PACKAGE"]
    assert (package["Đến trước (phút)"], package["Giờ đến"]) == (90, "07:30")
    assert not package["Lý do cần xác nhận"]
    assert by_pid["SYN-LEEP"]["Nhịn ăn"] == "Có"
    assert "phá thai nội khoa" in by_pid["SYN-FOLLOWUP"]["Ghi chú (đã che)"]
    merged = by_pid["SYN-MERGED"]
    assert merged["Loại khám"] == "Khám thai định kỳ"
    assert "Doppler" not in merged["Dịch vụ dự kiến"]
    assert "không có tuần thai" not in merged["Cách tính"]
    assert merged["Giờ đến"] == "09:45"


@pytest.mark.parametrize("stale_field", ["knowledge_version", "calculation_version"])
def test_stored_results_need_reprocessing_when_catalogue_or_code_changes(review, monkeypatch, stale_field):
    from api.routers import appointments
    from core.models import ArrivalPlan

    monkeypatch.setattr(appointments, "default_ner", lambda: None)
    login(review)
    buf = io.BytesIO()
    synthetic_schedule().iloc[:1].to_excel(buf, index=False)

    def upload():
        response = review.client.post("/api/appointments/upload", data={"d": DAY.isoformat(), "use_ai": "false"},
                                      files={"file": ("synthetic.xlsx", buf.getvalue())})
        assert response.status_code == 200 and response.json()["ok"], response.text

    upload()
    fresh = review.client.post("/api/appointments/export", params={"d": DAY.isoformat()})
    assert fresh.status_code == 200, fresh.text
    filename = fresh.json()["files"][0]["name"]
    listing = review.client.get("/api/appointments", params={"d": DAY.isoformat()}).json()
    with review.db.session_scope() as s:
        p = s.get(ArrivalPlan, listing["items"][0]["plan_id"])
        p.details = {**p.details, stale_field: "obsolete"}
        p.status = "confirmed"  # A previous human confirmation cannot make an outdated calculation current.
    listing = review.client.get("/api/appointments", params={"d": DAY.isoformat()}).json()
    assert listing["stale_calculation"] and not listing["exports"]
    for mode in ("full", "services_only"):
        response = review.client.get("/api/appointments/arrivals-xlsx", params={"d": DAY.isoformat(), "mode": mode})
        assert response.status_code == 409 and "Kiểm tra & xử lý" in response.json()["detail"]
    assert review.client.post("/api/appointments/export", params={"d": DAY.isoformat()}).status_code == 409
    assert review.client.get(f"/api/appointments/export/{filename}").status_code == 409
    upload()
    refreshed = review.client.get("/api/appointments", params={"d": DAY.isoformat()}).json()
    assert not refreshed["stale_calculation"]
    assert review.client.get("/api/appointments/arrivals-xlsx", params={"d": DAY.isoformat()}).status_code == 200


def test_browser_warns_and_disables_export_until_old_results_are_reprocessed(review, browser, monkeypatch):
    from playwright.sync_api import expect
    from test_review_fixes_browser import app_for_browser, open_context
    from test_security_browser_review import loopback_https

    from api.routers import appointments
    from core.models import ArrivalPlan

    monkeypatch.setattr(appointments, "default_ner", lambda: None)
    login(review)
    buf = io.BytesIO()
    synthetic_schedule().iloc[:1].to_excel(buf, index=False)
    uploaded = review.client.post("/api/appointments/upload", data={"d": DAY.isoformat(), "use_ai": "false"},
                                  files={"file": ("synthetic.xlsx", buf.getvalue())})
    assert uploaded.status_code == 200 and uploaded.json()["ok"]
    listing = review.client.get("/api/appointments", params={"d": DAY.isoformat()}).json()
    with review.db.session_scope() as s:
        plan = s.get(ArrivalPlan, listing["items"][0]["plan_id"])
        plan.details = {**plan.details, "knowledge_version": "1.15.0"}
    with loopback_https(app_for_browser(), review.tmp_path) as port:
        base = f"https://staff.clinic.test:{port}"
        context = open_context(review, browser, base)
        try:
            page = context.new_page()
            page.goto(f"{base}/lich-hen")
            page.get_by_label("Ngày hẹn", exact=True).fill(DAY.isoformat())
            expect(page.get_by_text("Cần tính lại lịch hẹn", exact=True)).to_be_visible()
            expect(page.get_by_role("link", name="Bản 1: tiếp đón 15' + dịch vụ", exact=True)).to_be_disabled()
            expect(page.get_by_role("link", name="Bản 2: chỉ thời gian dịch vụ", exact=True)).to_be_disabled()
            expect(page.get_by_role("button", name="Xuất 2 file", exact=True)).to_be_disabled()
            page.locator('input[type="file"]').set_input_files({
                "name": "synthetic.xlsx", "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "buffer": buf.getvalue(),
            })
            page.get_by_text("Dùng AI đọc ghi chú", exact=True).click()
            expect(page.locator('input[type="checkbox"]')).not_to_be_checked()
            page.get_by_role("button", name="Kiểm tra & xử lý", exact=True).click()
            expect(page.get_by_text("Cần tính lại lịch hẹn", exact=True)).to_have_count(0)
            expect(page.get_by_role("link", name="Bản 1: tiếp đón 15' + dịch vụ", exact=True)).to_be_enabled()
        finally:
            context.close()
