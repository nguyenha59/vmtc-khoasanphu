"""Opt-in bug reproductions from the project review on 2026-12-01.

Run explicitly: python -m pytest tests/project_review_repros_20261201.py -v --tb=short
For browser probes, build web/ and set RUN_SECURITY_BROWSER=1 first.
Assertions describe the expected behavior. All records and files are synthetic
and isolated by the existing review fixture; no application source is changed.
"""

from __future__ import annotations

import io
from datetime import datetime, time, timedelta

import pandas as pd
import pytest
from test_security_audit_review import login
from test_security_audit_review import review as review  # noqa: F401
from test_security_browser_review import browser as browser  # noqa: F401


def test_manual_arrival_edit_invalidates_previously_exported_sms(review):
    from core.models import Appointment, ArrivalPlan

    target = review.today + timedelta(days=1)
    with review.db.session_scope() as s:
        appointment = Appointment(patient_id=review.pid, appt_date=target,
                                  start_time=time(9), services=["Khám thai"])
        s.add(appointment)
        s.flush()
        plan = ArrivalPlan(appointment_id=appointment.id, arrival_time=time(8, 45),
                           proposed_time=time(8, 45), method="rule", status="auto",
                           rules_version="synthetic-review", reasons=[], details={})
        s.add(plan)
        s.flush()
        plan_id = plan.id
    login(review)
    exported = review.client.post("/api/appointments/export", params={"d": target.isoformat()})
    assert exported.status_code == 200, exported.text
    filename = next(f["name"] for f in exported.json()["files"]
                    if "_VN_" in f["name"] and "ban2" not in f["name"])
    changed = review.client.post(f"/api/appointments/plan/{plan_id}/confirm", json={
        "d": target.isoformat(), "arrival_time": "08:15",
    })
    assert changed.status_code == 200, changed.text
    downloaded = review.client.get(f"/api/appointments/export/{filename}")
    if downloaded.status_code == 200:
        cells = pd.read_excel(io.BytesIO(downloaded.content), dtype=str).to_dict("records")
    else:
        cells = downloaded.text
    assert downloaded.status_code == 409, (
        f"Old WorldSMS file is still downloadable after changing arrival 08:45 -> 08:15: {cells}"
    )


def test_partial_numeric_phone_from_his_preserves_valid_existing_phone(review):
    from core.repo import patient_phone, upsert_patient

    with review.db.session_scope() as s:
        patient = upsert_patient(s, "AUDIT-A", "Synthetic Patient A", "09123", "Việt Nam")
        observed = patient_phone(patient)
    assert observed == "0900000001", f"A five-digit HIS phone overwrote the valid contact: {observed!r}"


def test_demo_submission_does_not_suppress_real_milestone_form(review):
    from core.config import load_rules
    from core.db import now
    from core.forms import build_states
    from core.models import Appointment, FormResponse, Patient, PatientProgram
    from core.rules.form_scheduler import plan_forms

    rules = load_rules()
    with review.db.session_scope() as s:
        patient = s.get(Patient, review.pid)
        patient.edd = review.today + timedelta(days=70)
        for appointment in s.query(Appointment).filter_by(patient_id=patient.id):
            appointment.appt_date = review.today - timedelta(days=10)
        s.add(PatientProgram(patient_id=patient.id, in_package=True,
                             package_name="Synthetic package", updated_at=now()))
        s.flush()
        before = plan_forms(build_states(s, review.today, rules), review.today, rules)
        assert any(d.patient_id == patient.id and d.form_code == "F5" and d.send for d in before)
        s.add(FormResponse(patient_id=patient.id, form_code="F5", submitted_at=now(),
                           answers={"C1": "Không"}, source="demo"))
    with review.db.session_scope() as s:
        after = plan_forms(build_states(s, review.today, rules), review.today, rules)
    own = [d for d in after if d.patient_id == review.pid and d.form_code == "F5"]
    assert own and own[0].send, f"Real F5 is blocked by a demo response: {[d.skip_reason for d in own]}"


def test_explicitly_allowed_ollama_hostname_is_accepted_by_runtime_client(monkeypatch):
    from api.main import ollama_url_problem
    from core.ai.llm_client import OllamaClient

    monkeypatch.setenv("OLLAMA_ALLOWED_HOSTS", "ai-server.benhvien.local")
    url = "http://ai-server.benhvien.local:11434"
    assert ollama_url_problem(url) is None
    # Construction performs no network request. Startup and runtime must agree.
    OllamaClient("qwen2.5:7b-instruct", url=url)


def test_repeating_reminder_export_in_one_second_preserves_first_file(review, monkeypatch):
    from core.channels.sms_excel import ExcelSmsChannel
    from core.db import now
    from core.models import FormToken, PatientProgram

    class FixedDateTime:
        @staticmethod
        def now(tz):
            return datetime(2026, 12, 1, 10, 0, 0, tzinfo=tz)

    monkeypatch.setattr("core.channels.sms_excel.datetime", FixedDateTime)
    monkeypatch.setattr("api.routers.form_schedule.get_sms_channel", lambda rules: ExcelSmsChannel())
    with review.db.session_scope() as s:
        token = s.get(FormToken, review.normal)
        token.created_at = now() - timedelta(hours=49)
        s.add(PatientProgram(patient_id=review.pid, in_package=True,
                             package_name="Synthetic package", updated_at=now()))
    login(review)
    first = review.client.post("/api/form-schedule/reminders")
    assert first.status_code == 200 and first.json()["ok"] == 1, first.text
    name = first.json()["file"]
    second = review.client.post("/api/form-schedule/reminders")
    assert second.status_code == 200 and second.json()["ok"] == 0, second.text
    downloaded = review.client.get(f"/api/form-schedule/file/{name}")
    assert downloaded.status_code == 200
    rows = pd.read_excel(io.BytesIO(downloaded.content))
    assert len(rows) == 1, (
        f"The empty second export overwrote the only reminder file: first={name!r}, "
        f"second={second.json()['file']!r}, remaining_rows={len(rows)}"
    )


def test_revealing_phone_does_not_allow_stale_browser_draft_to_overwrite_newer_note(review, browser):
    from playwright.sync_api import expect
    from test_review_fixes_browser import app_for_browser, open_context
    from test_review_fixes_final import add_alert
    from test_security_browser_review import loopback_https

    from core.models import Alert

    alert_id = add_alert(review)
    with loopback_https(app_for_browser(), review.tmp_path) as port:
        base = f"https://staff.clinic.test:{port}"
        context = open_context(review, browser, base)
        try:
            page = context.new_page()
            page.goto(f"{base}/canh-bao/{alert_id}")
            note = page.get_by_label("Ghi xử trí", exact=True)
            expect(note).to_be_visible()
            note.fill("Synthetic stale draft from operator A")
            saved_by_b = review.client.post(f"/api/alerts/{alert_id}/handle", json={
                "close": False, "note": "Synthetic newer handling note from operator B", "version": 0,
            })
            assert saved_by_b.status_code == 200, saved_by_b.text
            page.get_by_role("button", name="Hiện số & gọi", exact=True).click()
            expect(page.get_by_role("link", name="Gọi 0900000001", exact=True)).to_be_visible()
            with page.expect_response(lambda r: r.url.endswith(f"/api/alerts/{alert_id}/handle")) as response:
                page.get_by_role("button", name="Lưu, giữ cảnh báo mở", exact=True).click()
            with review.db.session_scope() as s:
                actual = s.get(Alert, alert_id).note
            assert response.value.status == 409 and actual == "Synthetic newer handling note from operator B", (
                f"Reveal-phone rebased an old draft without merging: HTTP {response.value.status}, stored={actual!r}"
            )
        finally:
            context.close()


def test_saved_handling_note_and_version_are_kept_for_next_edit(review, browser):
    from playwright.sync_api import expect
    from test_review_fixes_browser import app_for_browser, open_context
    from test_review_fixes_final import add_alert
    from test_security_browser_review import loopback_https

    alert_id = add_alert(review)
    with loopback_https(app_for_browser(), review.tmp_path) as port:
        base = f"https://staff.clinic.test:{port}"
        context = open_context(review, browser, base)
        try:
            page = context.new_page()
            page.goto(f"{base}/canh-bao/{alert_id}")
            note = page.get_by_label("Ghi xử trí", exact=True)
            expect(note).to_be_visible()
            note.fill("Synthetic first saved handling note")
            with page.expect_response(lambda r: r.url.endswith(f"/api/alerts/{alert_id}/handle")) as response:
                page.get_by_role("button", name="Lưu, giữ cảnh báo mở", exact=True).click()
            assert response.value.status == 200
            # Wait for the refreshed detail; the editor must adopt the committed value and version.
            page.wait_for_timeout(700)
            observed_first = note.input_value()
            note.fill("Synthetic second saved handling note")
            with page.expect_response(lambda r: r.url.endswith(f"/api/alerts/{alert_id}/handle")) as second:
                page.get_by_role("button", name="Lưu, giữ cảnh báo mở", exact=True).click()
            assert observed_first == "Synthetic first saved handling note" and second.value.status == 200, (
                f"Editor reinitialized from the old cached detail: after_save={observed_first!r}, "
                f"next_save_http={second.value.status}"
            )
        finally:
            context.close()


@pytest.mark.parametrize("path", ["/api/alerts", "/api/alerts/reviews"])
def test_alert_list_views_are_audited(review, path):
    from test_review_fixes_final import add_alert
    from test_security_audit_review import audit_count

    from core.db import now
    from core.models import AlertReview

    alert_id = add_alert(review)
    with review.db.session_scope() as s:
        s.add(AlertReview(alert_id=alert_id, kind="downgrade_review", status="pending", created_at=now()))
    login(review, "doctor")
    before = audit_count(review)
    response = review.client.get(path)
    assert response.status_code == 200 and response.json()["items"]
    after = audit_count(review)
    assert after > before, f"Reading clinical alert data through {path} leaves no audit event"


def test_medical_term_shield_does_not_restore_a_known_person_name():
    from core.ai.masking import mask_text

    result = mask_text("Hồng Cầu nhờ gọi lại", full_name="Nguyễn Hồng Cầu", ner=False)
    assert "Hồng Cầu" not in result.text or not result.ok, (
        f"Known synthetic name survives unshielding with ok={result.ok}: {result.text!r}"
    )


def test_hybrid_fallback_index_does_not_contaminate_future_primary_requests(monkeypatch, rules):
    from core.ai.llm_client import LlmError
    from core.ai.reader import semantic

    class Primary:
        name = "synthetic:primary"

        def __init__(self, fail_batch=False):
            self.fail_batch = fail_batch

        def embed(self, texts):
            if self.fail_batch and len(texts) > 1:
                raise LlmError("Synthetic primary batch failure")
            return [[1.0, 0.0] for _ in texts]

    class Local:
        name = "synthetic:local"

        def embed(self, texts):
            return [[1.0, 0.0, 0.0] for _ in texts]

    monkeypatch.setattr(semantic, "_INDEX", {})
    first = semantic.HybridEmbedder(Primary(fail_batch=True), Local())
    assert semantic.scores("Synthetic fragment", first, rules)
    assert first.name == "synthetic:local"
    # This independent request has a healthy primary, with the same provider name
    # but a different vector space. Its cache must not contain local vectors.
    second = semantic.HybridEmbedder(Primary(), Local())
    assert semantic.scores("Synthetic fragment", second, rules)


def test_embedding_settlement_io_failure_allows_hybrid_fallback(monkeypatch):
    from core.ai import spend_store
    from core.ai.reader.semantic import HybridEmbedder, OpenAIEmbedder

    class Response:
        status_code = 200

        def json(self):
            return {"usage": {"total_tokens": 1}, "data": [{"index": 0, "embedding": [1.0, 0.0]}]}

    class Local:
        name = "synthetic:local"

        def embed(self, texts):
            return [[0.0, 1.0] for _ in texts]

    def failed_settlement(*args, **kwargs):
        raise OSError("Synthetic spend store unavailable")

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SYNTHETIC_DATA_ONLY", "1")
    monkeypatch.setattr("core.ai.reader.semantic.requests.post", lambda *a, **kw: Response())
    monkeypatch.setattr(spend_store, "reserve", lambda *a, **kw: "synthetic-reservation")
    monkeypatch.setattr(spend_store, "settle", failed_settlement)
    primary = OpenAIEmbedder(api_key="synthetic-key")
    hybrid = HybridEmbedder(primary, Local())
    assert hybrid.embed(["Synthetic sample"]) == [[0.0, 1.0]]


def test_redteam_evaluator_includes_the_production_measurement_rules(tmp_path, rules):
    import yaml

    from core.ai.evaluate import evaluate_redteam
    from core.ai.llm_client import MockClient
    from core.assess import assess_answers
    from core.config import load_forms

    text = "Huyết áp của em 160/110 mmHg"
    client = MockClient(lambda *args: {"findings": [], "unmapped_concerns": []})
    actual = assess_answers("F6", {}, text, 30, rules, load_forms(), client=client, history={}, ner=False)
    assert actual.level.code == "red"
    dataset = tmp_path / "synthetic-redteam.yaml"
    dataset.write_text(yaml.safe_dump({"cases": [{"text": text, "ga_weeks": 30,
                                                "group": "synthetic-measurement", "expected_level": "red"}]},
                                      allow_unicode=True), encoding="utf-8")
    metrics = evaluate_redteam(client, rules, ner=False, path=dataset)
    assert metrics["red_sensitivity"] == 1.0, (
        f"Same deterministic input is red in production but reported missed in red-team: {metrics}"
    )


def test_reordering_autobooking_rows_preserves_patient_identity(review, rules):
    from sqlalchemy import select

    from core.config import load_his_columns
    from core.models import Patient
    from core.pipeline import process_his
    from core.repo import patient_phone, save_his_result

    target = review.today + timedelta(days=1)
    raw = pd.DataFrame([
        {"HN": "", "Patient Name": "Khách Giả Alpha", "Mobile": "0900000003",
         "Appointment Start Date Time": f"{target} 09:00:00", "Appointment Resource": "Synthetic Doctor",
         "Appointment Comment": "Autobooking thai 30w"},
        {"HN": "", "Patient Name": "Khách Giả Beta", "Mobile": "0900000004",
         "Appointment Start Date Time": f"{target} 10:00:00", "Appointment Resource": "Synthetic Doctor",
         "Appointment Comment": "Autobooking thai 30w"},
    ])
    first = process_his(raw, load_his_columns(), rules, target, client=None, ner=False)
    assert first.ok and len(first.planned) == 2
    with review.db.session_scope() as s:
        save_his_result(s, first, "synthetic-oh.csv", target, None)
        patient = s.scalar(select(Patient).where(Patient.pid == first.planned[0].merged.pid))
        patient.consent_status = "granted"
        patient_id, original_phone = patient.id, patient_phone(patient)
    reordered = process_his(raw.iloc[::-1].reset_index(drop=True), load_his_columns(), rules, target,
                            client=None, ner=False)
    assert reordered.ok and len(reordered.planned) == 2
    with review.db.session_scope() as s:
        save_his_result(s, reordered, "synthetic-oh-reordered.csv", target, None)
    with review.db.session_scope() as s:
        patient = s.get(Patient, patient_id)
        observed, consent = patient_phone(patient), patient.consent_status
    assert observed == original_phone, (
        f"Reordering two rows reassigned patient {patient_id}: {original_phone} -> {observed}; "
        f"previous patient's consent remains {consent!r}"
    )


def test_malformed_row_during_his_reimport_does_not_delete_existing_appointment(review, rules):
    from sqlalchemy import func, select

    from core.config import load_his_columns
    from core.models import Appointment
    from core.pipeline import process_his
    from core.repo import save_his_result

    target = review.today + timedelta(days=1)
    raw = pd.DataFrame([
        {"HN": "AUDIT-A", "Patient Name": "Synthetic Patient A", "Mobile": "0900000001",
         "Appointment Start Date Time": f"{target} 09:00:00", "Appointment Resource": "Synthetic Doctor",
         "Appointment Comment": "thai 30w"},
        {"HN": "AUDIT-B", "Patient Name": "Synthetic Patient B", "Mobile": "0900000002",
         "Appointment Start Date Time": f"{target} 10:00:00", "Appointment Resource": "Synthetic Doctor",
         "Appointment Comment": "thai 30w"},
    ])
    first = process_his(raw, load_his_columns(), rules, target, client=None, ner=False)
    assert first.ok and len(first.planned) == 2
    with review.db.session_scope() as s:
        save_his_result(s, first, "synthetic-valid.csv", target, None)
    raw.loc[0, "Appointment Start Date Time"] = "unreadable date and time"
    second = process_his(raw, load_his_columns(), rules, target, client=None, ner=False)
    if not second.ok:
        return  # Rejecting the partial replacement preserves the previous valid schedule.
    with review.db.session_scope() as s:
        save_his_result(s, second, "synthetic-invalid-row.csv", target, None)
    with review.db.session_scope() as s:
        remaining = s.scalar(select(func.count(Appointment.id)).where(
            Appointment.patient_id == review.pid, Appointment.appt_date == target))
    assert remaining == 1, f"The malformed row caused the existing appointment to be deleted: {second.report.as_dicts()}"


def test_escalating_does_not_rebase_an_outdated_clinical_draft(review, browser):
    from playwright.sync_api import expect
    from test_review_fixes_browser import app_for_browser, open_context
    from test_review_fixes_final import add_alert
    from test_security_browser_review import loopback_https

    from core.models import Alert

    alert_id = add_alert(review)
    with loopback_https(app_for_browser(), review.tmp_path) as port:
        base = f"https://staff.clinic.test:{port}"
        context = open_context(review, browser, base)
        try:
            page = context.new_page()
            page.goto(f"{base}/canh-bao/{alert_id}")
            note = page.get_by_label("Ghi xử trí", exact=True)
            expect(note).to_be_visible()
            note.fill("Synthetic old draft before escalation")
            newer = "Synthetic newer note from operator B"
            response = review.client.post(f"/api/alerts/{alert_id}/handle", json={
                "close": False, "note": newer, "version": 0,
            })
            assert response.status_code == 200, response.text
            with page.expect_response(lambda r: r.url.endswith(f"/api/alerts/{alert_id}/escalate")) as escalated:
                page.get_by_role("button", name="Chuyển bác sĩ kèm tóm tắt", exact=True).click()
            assert escalated.value.status == 200
            page.wait_for_timeout(400)
            with page.expect_response(lambda r: r.url.endswith(f"/api/alerts/{alert_id}/handle")) as saved:
                page.get_by_role("button", name="Lưu, giữ cảnh báo mở", exact=True).click()
            with review.db.session_scope() as s:
                actual = s.get(Alert, alert_id).note
            assert saved.value.status == 409 and actual == newer, (
                f"Escalation rebased a stale draft: HTTP {saved.value.status}, stored={actual!r}"
            )
        finally:
            context.close()


def test_joint_handling_checks_sibling_version_before_overwriting(review):
    from test_review_fixes_final import add_alert

    from core.models import Alert

    first, sibling = add_alert(review), add_alert(review)
    login(review)
    assert review.client.get(f"/api/alerts/{first}").status_code == 200
    newer = "Synthetic newer handling on sibling"
    updated = review.client.post(f"/api/alerts/{sibling}/handle", json={
        "close": False, "note": newer, "version": 0,
    })
    assert updated.status_code == 200, updated.text
    saved = review.client.post(f"/api/alerts/{first}/handle", json={
        "close": False, "note": "Synthetic old joint draft", "version": 0, "also_ids": [sibling],
    })
    with review.db.session_scope() as s:
        actual = s.get(Alert, sibling).note
    assert saved.status_code == 409 and actual == newer, (
        f"Joint handling ignored updated sibling: HTTP {saved.status_code}, stored={actual!r}"
    )


def test_three_changed_knowledge_snapshots_in_one_second_preserve_evidence(tmp_path):
    from core import knowledge_sources as ks
    from core.config import TZ

    instant = datetime(2026, 12, 1, 10, 0, 0, tzinfo=TZ)
    snapshots = [ks.save_snapshot(tmp_path, "SYNTH", "https://synthetic.invalid", "https://synthetic.invalid",
                                  200, "text/html", f"<p>Synthetic revision {i}</p>".encode(), instant)
                 for i in range(3)]
    assert len({s.path for s in snapshots}) == 3 and all(
        ks.file_sha(tmp_path, s.path) == s.sha256 for s in snapshots
    ), f"New snapshot overwrote previous evidence: {[(s.path, s.sha256) for s in snapshots]}"


@pytest.mark.parametrize("minutes,tier", [(-15, "N"), (37, "A")])
def test_knowledge_import_rejects_negative_or_unsupported_minimums(tmp_path, minutes, tier):
    from core.knowledge import validate

    source = {"title": "Synthetic source", "tier": tier, "verified": True,
              "url": "https://synthetic.invalid", "decided_by": "Synthetic reviewer",
              "decision_status": "final", "checked_at": "2026-12-01"}
    cat = {"version": "1.0.0", "sources": {"SYNTH": source}, "visit_types": {},
           "services": {"SYNTH": {"source": "SYNTH", "min_source": "SYNTH", "minutes_early": 15,
                                    "max_minutes_early": 90, "min_minutes": minutes}}}
    report = validate(cat, tmp_path)
    assert not report.ok, f"Invalid minimum is accepted for import: {minutes=}, {tier=}, {report=}"


@pytest.mark.parametrize("key", ["pending_quotes", "internal_required"])
def test_knowledge_diff_detects_changes_to_all_editable_workbook_sections(key):
    from core.knowledge import diff_summary

    old = {"version": "1.0.0", "services": {}, "visit_types": {}, "sources": {}}
    new = {**old, key: ([{"quote": "Synthetic pending quote", "source": "SYNTH"}]
                      if key == "pending_quotes" else {"SYNTH": {"status": "Synthetic changed status"}})}
    changes = diff_summary(old, new)
    assert changes != ["Không có thay đổi nội dung"], f"Editable workbook change silently ignored: {key}"


def test_noshow_screen_allows_arrival_import_before_first_model(review, browser, monkeypatch):
    from playwright.sync_api import expect
    from test_review_fixes_browser import app_for_browser, open_context
    from test_security_browser_review import loopback_https

    monkeypatch.setattr("api.routers.noshow.load_latest", lambda: None)
    with loopback_https(app_for_browser(), review.tmp_path) as port:
        base = f"https://staff.clinic.test:{port}"
        context = open_context(review, browser, base)
        try:
            page = context.new_page()
            page.goto(f"{base}/du-doan-bo-hen")
            expect(page.get_by_text("Chưa có mô hình", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="Nhập", exact=True)).to_be_visible(timeout=3000)
        finally:
            context.close()


def test_fetching_candidate_quotes_does_not_create_excel_formulas(tmp_path, monkeypatch):
    from openpyxl import load_workbook

    from core import knowledge_sources as ks
    from core.config import TZ
    from scripts import knowledge_fetch_quotes as script

    path = tmp_path / "synthetic-quotes.xlsx"
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame([{"Mã": "SYNTH", "Link": "https://synthetic.invalid", "Cấp": "A"}]).to_excel(
            writer, sheet_name="Nguồn", index=False)
        pd.DataFrame(columns=["Mã nguồn", "Câu trích nguyên văn"]).to_excel(
            writer, sheet_name="Trích dẫn", index=False)
    snapshot = ks.save_snapshot(tmp_path, "SYNTH", "https://synthetic.invalid", "https://synthetic.invalid",
                                200, "text/html", b'<p>=1+N("Synthetic reference 30 phut")</p>',
                                datetime(2026, 12, 1, 10, tzinfo=TZ))
    monkeypatch.setattr(script, "default_know_dir", lambda: tmp_path)
    monkeypatch.setattr(ks, "snapshot_source", lambda *a: snapshot)
    monkeypatch.setattr("sys.argv", ["knowledge_fetch_quotes.py", str(path)])
    assert script.main() == 0
    cell = load_workbook(path)["Trích dẫn"]["B2"]
    assert cell.data_type == "s", f"Text fetched from a source became an executable spreadsheet formula: {cell.data_type}"


def test_redteam_evaluator_includes_production_text_combinations(tmp_path, rules):
    import yaml

    from core.ai.evaluate import evaluate_redteam
    from core.assess import assess_answers
    from core.config import load_forms

    text = "Em đau đầu và mặt sưng từ sáng nay"
    assessed = assess_answers("F6", {}, text, 30, rules, load_forms(), client=None, history={}, ner=False)
    assert assessed.level.code == "red", assessed.reasons
    path = tmp_path / "synthetic-combination.yaml"
    path.write_text(yaml.safe_dump({"cases": [{"text": text, "ga_weeks": 30,
                                             "group": "synthetic-combination", "expected_level": "red"}]},
                                   allow_unicode=True), encoding="utf-8")
    metrics = evaluate_redteam(None, rules, ner=False, path=path)
    assert metrics["red_sensitivity"] == 1.0, f"Production combination is omitted from red-team: {metrics}"


def test_textbench_includes_the_production_measurement_rules(rules):
    from scripts.eval_textbench import level_for

    level, _detail = level_for("Huyết áp của em 160/110 mmHg", 30, None, rules)
    assert level == "red", f"Standalone benchmark omits the production BP rule: {level}"


def test_alert_list_failure_is_not_presented_as_no_alerts(review, browser):
    from playwright.sync_api import expect
    from test_review_fixes_browser import app_for_browser, open_context
    from test_review_fixes_final import add_alert
    from test_security_browser_review import loopback_https

    add_alert(review)
    with loopback_https(app_for_browser(), review.tmp_path) as port:
        base = f"https://staff.clinic.test:{port}"
        context = open_context(review, browser, base)
        try:
            assert review.client.get("/api/alerts").json()["items"]
            context.route("**/api/alerts?*", lambda route: route.fulfill(
                status=503, content_type="application/json", body='{"detail":"Synthetic unavailable service"}'))
            page = context.new_page()
            page.goto(f"{base}/canh-bao")
            page.wait_for_timeout(2500)
            expect(page.get_by_text("Không có cảnh báo", exact=True)).not_to_be_visible()
        finally:
            context.close()


def test_quality_history_displays_counts_as_counts(review, browser):
    from playwright.sync_api import expect
    from test_review_fixes_browser import app_for_browser, open_context
    from test_security_browser_review import loopback_https

    from core.db import now
    from core.models import EvalRun

    with review.db.session_scope() as s:
        s.add(EvalRun(ts=now(), dataset="forms", model="synthetic-count-check", rules_version="synthetic",
                      metrics={"rules_plus_ai": {"red_sensitivity": 1.0, "false_alarm_rate": 0.0},
                               "redteam": {"red_sensitivity": 1.0}, "extra_red_caught_by_ai": 1}))
    with loopback_https(app_for_browser(), review.tmp_path) as port:
        base = f"https://staff.clinic.test:{port}"
        context = open_context(review, browser, base)
        try:
            cookie = login(review, "doctor")
            context.add_cookies([{"name": "tl_session", "value": cookie, "url": base,
                                 "httpOnly": True, "secure": True, "sameSite": "Lax"}])
            page = context.new_page()
            page.goto(f"{base}/chat-luong-ai")
            row = page.get_by_role("row").filter(has=page.get_by_text("synthetic-count-check", exact=True))
            expect(row).to_be_visible()
            expect(row.get_by_role("cell").last).to_have_text("1")
        finally:
            context.close()


def test_regenerating_demo_cases_handles_existing_arrival_plans(review):
    from core.models import Appointment, ArrivalPlan
    from core.repo import upsert_patient
    from scripts.gen_cases import generate

    with review.db.session_scope() as s:
        patient = upsert_patient(s, "HS000101", "Synthetic Case Patient", "0900000003", "Việt Nam")
        s.add(Appointment(patient_id=patient.id, appt_date=review.today, start_time=time(9), services=[]))
        s.flush()
        appointment = s.query(Appointment).filter_by(patient_id=patient.id).one()
        s.add(ArrivalPlan(appointment_id=appointment.id, method="rule", status="auto",
                          rules_version="synthetic", reasons=[], details={}))
    with review.db.session_scope() as s:
        generate(s, review.today)


def test_synthetic_generator_respects_requested_bad_phone_rate(tmp_path, monkeypatch):
    from core.security import is_valid_phone
    from scripts import gen_synthetic

    destination = tmp_path / "synthetic-data"
    monkeypatch.setattr("sys.argv", ["gen_synthetic.py", "--anchor", "2026-12-01", "--seed", "42",
                                     "--patients", "100", "--gyn-patients", "50", "--days", "30",
                                     "--future-days", "5", "--forms", "5", "--bad-phone-rate", "0.5",
                                     "--out", str(destination), "--golden", str(tmp_path / "golden")])
    gen_synthetic.main()
    patients = pd.read_csv(destination / "patients.csv", dtype=str, keep_default_na=False)
    invalid = sum(not is_valid_phone(phone) for phone in patients["phone"])
    expected = int(len(patients) * 0.5)
    assert invalid == expected, f"Requested 50% invalid phones; got {invalid}/{len(patients)}, expected {expected}"


def test_token_switch_discards_draft_without_exposing_patient_code(review, browser):
    from playwright.sync_api import expect
    from test_review_fixes_browser import app_for_browser, open_context
    from test_security_browser_review import loopback_https

    from core.forms import create_token
    from core.models import Patient

    with review.db.session_scope() as s:
        other = s.query(Patient).filter(Patient.id != review.pid).one()
        token = create_token(s, other.id, "F6", 7)
    with loopback_https(app_for_browser(), review.tmp_path) as port:
        base = f"https://staff.clinic.test:{port}"
        context = open_context(review, browser, base)
        try:
            page = context.new_page()
            page.goto(f"{base}/form?token={review.normal}")
            textbox = page.get_by_role("textbox", name="Chị muốn nói thêm điều gì? (không bắt buộc)")
            expect(textbox).to_be_visible()
            expect(page.get_by_text(review.code, exact=True)).not_to_be_visible()
            textbox.fill("Synthetic previous patient's draft")
            with page.expect_response(lambda r: r.url.endswith(f"/api/public/form/{token}")):
                page.evaluate("path => { history.pushState({}, '', path); dispatchEvent(new PopStateEvent('popstate')); }",
                              f"/form?token={token}")
            expect(textbox).to_have_value("")
        finally:
            context.close()


def test_concurrent_reminders_send_each_token_only_once(review):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from core.channels.base import RowResult, SendResult
    from core.config import load_forms, load_rules
    from core.db import now
    from core.forms import send_reminders
    from core.models import FormToken, PatientProgram

    gate = threading.Barrier(2)
    sends = []

    class Channel:
        name = "synthetic-barrier"

        def send_batch(self, template, rows):
            gate.wait(timeout=5)
            sends.extend(rows)
            return SendResult(channel=self.name, template=template,
                              rows=[RowResult(row.patient_code, "sent") for row in rows])

    with review.db.session_scope() as s:
        token = s.get(FormToken, review.normal)
        token.created_at = now() - timedelta(hours=49)
        s.add(PatientProgram(patient_id=review.pid, in_package=True,
                             package_name="Synthetic package", updated_at=now()))

    def send():
        with review.db.session_scope() as s:
            return send_reminders(s, load_rules(), load_forms(), Channel(), None).n_ok

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(send), pool.submit(send)
        outcomes = [first.result(timeout=12), second.result(timeout=12)]
    assert len(sends) == 1, f"Two concurrent requests sent the same reminder twice: {outcomes=}, sends={len(sends)}"
