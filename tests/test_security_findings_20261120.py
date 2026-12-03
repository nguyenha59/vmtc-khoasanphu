"""Rà soát bảo mật 20/11/2026 (mức Trung bình): chèn công thức Excel ở file giờ đến và sổ danh mục tri thức,
bác sĩ tự duyệt đề xuất của chính mình, thiếu khai báo thư viện, script demo LAN."""

from __future__ import annotations

import io
import tomllib

import pytest
from openpyxl import load_workbook

from core.config import ROOT, load_rules, load_visit_services
from core.knowledge import edit_sheet, to_workbook
from core.rule_config import approve, propose
from core.safe_files import df_to_xlsx_bytes
from core.security import PermissionDenied

EVIL = '=HYPERLINK("http://x.example/a","Bấm vào đây")'


def _no_formula(wb) -> None:  # noqa: ANN001
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                assert c.data_type != "f", (ws.title, c.coordinate, c.value)


def test_safe_writer_keeps_formula_text_as_string() -> None:
    import pandas as pd

    data = df_to_xlsx_bytes(pd.DataFrame([{"Họ tên": EVIL, "Ghi chú": "+cmd|' /C calc'!A0"}]), sheet_name="Giờ đến",
                            freeze_header=True, widths=[20, 30])
    wb = load_workbook(io.BytesIO(data))
    _no_formula(wb)
    ws = wb["Giờ đến"]
    assert ws["A2"].value == EVIL and ws.freeze_panes == "A2" and ws.column_dimensions["B"].width == 30


def test_arrivals_endpoint_uses_safe_writer() -> None:
    src = (ROOT / "api" / "routers" / "appointments.py").read_text(encoding="utf-8")
    body = src.split('def arrivals_xlsx', 1)[1].split("\n@router", 1)[0]
    assert "df_to_xlsx_bytes" in body and "to_excel" not in body


def test_knowledge_workbook_has_no_formulas(tmp_path) -> None:  # noqa: ANN001
    cat = load_visit_services()
    cat["facts"][0]["note"] = EVIL
    x = tmp_path / "k.xlsx"
    to_workbook(cat, x)
    _no_formula(load_workbook(x))
    edit_sheet(x, "Nguồn", ["Kiểm tự động"], lambda rec: {"Kiểm tự động": EVIL} if rec.get("Mã") else {})
    _no_formula(load_workbook(x))


def test_doctor_cannot_approve_own_proposal(db, tmp_rules) -> None:  # noqa: ANN001
    rules = load_rules(tmp_rules)
    with db.session_scope() as s:
        ch = propose(s, "thresholds.epds_threshold", 11, "thử", role="doctor", user_id=2, rules=rules)
        with pytest.raises(PermissionDenied):
            approve(s, ch.id, role="doctor", user_id=2, rules=rules)
        assert approve(s, ch.id, role="doctor", user_id=5, rules=rules)  # bác sĩ khác duyệt được
    assert load_rules(tmp_rules).get("thresholds.epds_threshold") == 11


def test_itsdangerous_is_declared() -> None:
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    assert any(d.startswith("itsdangerous") for d in deps)


def test_lan_demo_scripts_are_restricted() -> None:
    fw = (ROOT / "demo" / "mo_cong_8000.cmd").read_text(encoding="utf-8")
    assert "profile=any" not in fw and "profile=private" in fw and "remoteip=localsubnet" in fw
    lan = (ROOT / "demo" / "chay_demo_lan.cmd").read_text(encoding="utf-8")
    assert 'findstr /r /c:"^APP_DEMO_LAN=1"' in lan and "APP_ENV=production" in lan
    assert 'findstr /r /c:"^SYNTHETIC_DATA_ONLY' not in lan  # không gắn demo LAN với cờ mở đường OpenAI


# ---------------------------------------------------------------- L1 / L4: khóa vận hành có lưới an toàn
def test_ai_confidence_min_needs_doctor_and_range(db, tmp_rules) -> None:  # noqa: ANN001
    from core.rule_config import RuleChangeError

    rules = load_rules(tmp_rules)
    meta = rules.get("rule_meta")["arrival.ai_confidence_min"]
    assert meta["requires_doctor"] is True and meta["range"] == [0.6, 0.95]
    with db.session_scope() as s:
        for bad in (0.01, 5.0):  # tắt lưới an toàn / mọi form thành vàng
            with pytest.raises(RuleChangeError):
                propose(s, "arrival.ai_confidence_min", bad, "thử", role="nurse", user_id=1, rules=rules)
        ch = propose(s, "arrival.ai_confidence_min", 0.85, "thử", role="nurse", user_id=1, rules=rules)
        assert ch.status == "pending"  # không còn tự áp dụng – chờ bác sĩ
    assert load_rules(tmp_rules).get("arrival.ai_confidence_min") == 0.8


@pytest.mark.parametrize(("key", "bad"), [("forms.token_ttl_days", 3650), ("forms.skip_if_visit_within_days", 365),
                                          ("forms.min_gap_days", 1), ("noshow.call_threshold", 0.99)])
def test_operational_keys_have_bounds(db, tmp_rules, key: str, bad) -> None:  # noqa: ANN001
    from core.rule_config import RuleChangeError

    rules = load_rules(tmp_rules)
    with db.session_scope() as s, pytest.raises(RuleChangeError, match="khoảng"):
        propose(s, key, bad, "thử", role="nurse", user_id=1, rules=rules)


def test_every_operational_numeric_key_has_range() -> None:
    rules = load_rules()
    for key, meta in rules.get("rule_meta").items():
        v = rules.get(key)
        if meta.get("editable") and not meta.get("requires_doctor") and isinstance(v, (int, float)) \
                and not isinstance(v, bool):
            lo, hi = meta.get("range") or (None, None)
            assert lo is not None and lo <= v <= hi, key


# ---------------------------------------------------------------- B4: bộ giới hạn tần suất không phình bộ nhớ
def test_rate_limiter_drops_stale_keys() -> None:
    from api.throttle import RateLimiter

    lim = RateLimiter(max_requests=60, window=600, max_keys=1000)
    for i in range(5000):
        lim.hit(f"10.{i // 65536}.{i // 256 % 256}.{i % 256}", t=float(i) / 100)
    assert len(lim) <= 1001
    lim.hit("1.2.3.4", t=10_000.0)  # một giờ sau: mọi mốc cũ quá cửa sổ
    for i in range(1001):
        lim.hit(f"172.16.{i // 256}.{i % 256}", t=10_001.0)
    assert len(lim) <= 1001


def test_ipv6_grouped_by_64() -> None:
    from api.throttle import RateLimiter, ip_bucket

    assert ip_bucket("2001:db8::1") == ip_bucket("2001:db8::ffff:2") == "2001:db8::/64"
    assert ip_bucket("::ffff:1.2.3.4") == "1.2.3.4" and ip_bucket("1.2.3.4") == "1.2.3.4"
    lim = RateLimiter(max_requests=3, window=600)
    waits = [lim.hit(f"2001:db8::{i:x}", t=1.0) for i in range(4)]
    assert waits[:3] == [0, 0, 0] and waits[3] > 0  # xoay địa chỉ trong cùng /64 vẫn bị tính chung


# ---------------------------------------------------------------- R1: file Excel an toàn mà số vẫn là số
def test_safe_writer_keeps_numbers_and_blanks() -> None:
    import pandas as pd

    df = pd.DataFrame([{"Đến trước (phút)": 45, "Tỉ lệ": 0.5, "SĐT": "0901234567", "Ghi chú": None},
                       {"Đến trước (phút)": "", "Tỉ lệ": float("nan"), "SĐT": "0907654321", "Ghi chú": EVIL}])
    ws = load_workbook(io.BytesIO(df_to_xlsx_bytes(df))).active
    assert ws["A2"].value == 45 and ws["A2"].data_type == "n" and ws["B2"].value == 0.5
    assert ws["C2"].value == "0901234567" and ws["D2"].value is None  # SĐT giữ số 0 đầu; ô trống không thành "nan"
    assert ws["B3"].value is None and ws["D3"].value == EVIL and ws["D3"].data_type == "s"


# ---------------------------------------------------------------- B2: giao diện không mời tự duyệt
def test_config_marks_own_proposals() -> None:
    src = (ROOT / "api" / "routers" / "config.py").read_text(encoding="utf-8")
    assert '"own": c.proposed_by is not None and c.proposed_by == user.user_id' in src
    ui = (ROOT / "web" / "src" / "pages" / "Config.tsx").read_text(encoding="utf-8")
    assert "data.can_approve && c.own" in ui
