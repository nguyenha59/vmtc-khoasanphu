"""Benchmark P50 / P95 / P99 cho các luồng chính: encrypt/decrypt, mask_text, Excel, note_extractor.
Chạy: python scripts/bench_perf.py
Dùng dữ liệu giả, không gọi AI thật, không cần DB."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.fernet import Fernet as _F

os.environ.setdefault("APP_SECRET_KEY", _F.generate_key().decode())
os.environ.setdefault("LLM_PROVIDER", "mock")

import pandas as pd

# ───────────────────────────────────────────────────────────────
COL_W = 36


def _pct(times: list[float]) -> str:
    s = sorted(times)
    n = len(s)
    p50 = s[int(n * 0.50)]
    p95 = s[int(n * 0.95)]
    p99 = s[min(int(n * 0.99), n - 1)]
    mn = s[0]
    mx = s[-1]
    return (f"p50={p50*1000:6.1f}ms  p95={p95*1000:6.1f}ms  "
            f"p99={p99*1000:6.1f}ms  min={mn*1000:5.1f}ms  max={mx*1000:5.1f}ms")


def bench(label: str, fn, n: int = 200, warmup: int = 5) -> list[float]:
    for _ in range(warmup):
        fn()
    times = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        times.append(time.perf_counter() - t0)
    print(f"  {label:<{COL_W}} {_pct(times)}  (n={n})")
    return times


# ───────────────────────────────────────────────────────────────
print("\n=== Fernet encrypt / decrypt ===")
from core.security import decrypt, encrypt

NAME = "Nguyễn Thị Minh Châu"
PHONE = "0901234567"


def _enc_dec():
    e = encrypt(NAME)
    decrypt(e)


bench("encrypt+decrypt (1 record)", _enc_dec, n=500)


def _enc_dec_50():
    for _ in range(50):
        e = encrypt(NAME)
        decrypt(e)


bench("encrypt+decrypt (50 records)", _enc_dec_50, n=100)

# ───────────────────────────────────────────────────────────────
print("\n=== mask_text (ner=False) ===")
from core.ai.masking import mask_text

NOTE_SHORT = "Thai phụ Nguyễn Thị Lan, 0912345678, thai 32 tuần, đau bụng vùng hạ vị."
NOTE_LONG = NOTE_SHORT * 8  # ~400 ký tự


def _mask_short():
    mask_text(NOTE_SHORT, full_name="Nguyễn Thị Lan", pid="P001", ner=False)


def _mask_long():
    mask_text(NOTE_LONG, full_name="Nguyễn Thị Lan", pid="P001", ner=False)


bench("mask_text short (~80 chars)", _mask_short, n=300)
bench("mask_text long (~400 chars)", _mask_long, n=300)

# ───────────────────────────────────────────────────────────────
print("\n=== df_to_xlsx_bytes (safe_files) ===")
from core.safe_files import df_to_xlsx_bytes

DF_SMALL = pd.DataFrame([{"Họ tên": f"BN {i:03d}", "SĐT": f"090{i:07d}",
                           "Giờ hẹn": "08:30", "Ghi chú": "Thai 32 tuần"} for i in range(20)])
DF_LARGE = pd.DataFrame([{"Họ tên": f"BN {i:03d}", "SĐT": f"090{i:07d}",
                           "Giờ hẹn": "08:30", "Ghi chú": "Thai 32 tuần"} for i in range(100)])


def _xlsx_small_wo():
    df_to_xlsx_bytes(DF_SMALL)  # write-only (widths=None)


def _xlsx_large_wo():
    df_to_xlsx_bytes(DF_LARGE)


def _xlsx_small_w():
    df_to_xlsx_bytes(DF_SMALL, widths=[20, 15, 10, 30])  # normal mode


def _xlsx_large_w():
    df_to_xlsx_bytes(DF_LARGE, widths=[20, 15, 10, 30])


bench("xlsx 20 rows  — write-only", _xlsx_small_wo, n=100)
bench("xlsx 100 rows — write-only", _xlsx_large_wo, n=100)
bench("xlsx 20 rows  — normal mode (widths)", _xlsx_small_w, n=100)
bench("xlsx 100 rows — normal mode (widths)", _xlsx_large_w, n=100)

# ───────────────────────────────────────────────────────────────
print("\n=== note_extractor build_prompt (cache warm/cold) ===")
try:
    import datetime as _dt

    import core.ai.note_extractor as _ne
    from core.ai.note_extractor import build_prompt

    _appt_time = _dt.time(8, 30)

    def _build_cold():
        _ne._knowledge_block_cache = ("", "")  # reset về trạng thái chưa cache
        build_prompt("Siêu âm thai 32 tuần, kiểm tra bánh nhau", [], _appt_time)

    def _build_warm():
        build_prompt("Siêu âm thai 32 tuần, kiểm tra bánh nhau", [], _appt_time)

    bench("build_prompt cold (no cache)", _build_cold, n=50, warmup=2)
    bench("build_prompt warm (cache hit)", _build_warm, n=200)
except Exception as e:
    print(f"  build_prompt: bỏ qua ({e})")

# ───────────────────────────────────────────────────────────────
print("\n=== mask_text 50 ghi chú (1 batch HIS) ===")
NOTE_MED = "Siêu âm thai 32 tuần, kiểm tra bánh nhau, 0912345678, không có dấu hiệu bất thường."


def _mask_batch():
    for i in range(50):
        mask_text(NOTE_MED, full_name=f"BN {i:03d}", pid=f"P{i:04d}", ner=False)


bench("mask_text batch 50 ghi chú", _mask_batch, n=30, warmup=3)

# ───────────────────────────────────────────────────────────────
print("\n=== Tạo arrivals_xlsx (tính toán giờ đến) ===")
try:
    from datetime import date
    from datetime import time as dtime

    from core.repo import PlanView

    def _make_plan(i: int) -> PlanView:
        return PlanView(
            plan_id=i, appointment_id=i, patient_id=i, code=f"R{i:04d}", pid=f"P{i:04d}",
            full_name=f"BN {i:03d}", phone=f"090{i:07d}", nationality="VN",
            appt_date=date(2026, 12, 15), start_time=dtime(8 + i % 4, (i * 15) % 60),
            services=[], note="", masked_note=None,
            arrival_time=dtime(8, 0), proposed_time=dtime(8, 0),
            method="rule", confidence=0.9, status="confirmed",
            reasons=[], details={}, merged_from=[], extraction=None, warnings=[],
        )

    plans_20 = [_make_plan(i) for i in range(20)]
    plans_100 = [_make_plan(i) for i in range(100)]

    from api.routers.appointments import _export_rows

    def _arrivals_20():
        rows = _export_rows(plans_20)
        df = pd.DataFrame([{"HN": r.pid, "Họ tên": r.full_name,
                             "Giờ đến": r.arrival_time.strftime("%H:%M") if r.arrival_time else ""}
                           for r in rows])
        df_to_xlsx_bytes(df, sheet_name="Giờ đến", freeze_header=True, widths=[10, 25, 10])

    def _arrivals_100():
        rows = _export_rows(plans_100)
        df = pd.DataFrame([{"HN": r.pid, "Họ tên": r.full_name,
                             "Giờ đến": r.arrival_time.strftime("%H:%M") if r.arrival_time else ""}
                           for r in rows])
        df_to_xlsx_bytes(df, sheet_name="Giờ đến", freeze_header=True, widths=[10, 25, 10])

    bench("arrivals_xlsx 20 BN  (normal mode)", _arrivals_20, n=100)
    bench("arrivals_xlsx 100 BN (normal mode)", _arrivals_100, n=50)
except Exception as e:
    print(f"  arrivals_xlsx: bỏ qua ({e})")

print()
