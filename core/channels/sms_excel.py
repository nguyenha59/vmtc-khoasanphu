"""Kênh SMS mặc định: xuất file Excel để tải lên WorldSMS."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from core.channels.base import RowResult, SendResult, SmsRow
from core.config import TZ, work_dir
from core.safe_files import df_to_xlsx_bytes


class ExcelSmsChannel:
    name = "excel"

    def __init__(self, out_dir: Path | None = None) -> None:
        self.out_dir = out_dir or work_dir("exports")

    def send_batch(self, template_code: str, rows: list[SmsRow]) -> SendResult:
        if not rows:
            return SendResult(channel=self.name, template=template_code)
        keys: list[str] = []
        for r in rows:
            for k in r.params:
                if k not in keys:
                    keys.append(k)
        df = pd.DataFrame([{"Số điện thoại": r.phone, **r.params} for r in rows],
                          columns=["Số điện thoại", *keys])
        data = df_to_xlsx_bytes(df)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(TZ)
        path = self.out_dir / f"{template_code}_{ts:%Y-%m-%d_%H%M%S}_{ts.microsecond:06d}.xlsx"
        path.write_bytes(data)
        return SendResult(channel=self.name, template=template_code,
                          rows=[RowResult(r.patient_code, "exported") for r in rows],
                          file_path=path, file_bytes=data)
