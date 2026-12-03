"""Đọc / ghi file Excel an toàn.

- Ghi: mọi ô ghi dạng CHUỖI, không bao giờ là công thức (chống chèn công thức "=HYPERLINK(...)" từ tên / ghi chú).
- Đọc: kiểm tra file nén .xlsx trước khi giải nén (chống bom nén); XML do openpyxl đọc qua defusedxml (chống bom XML).
"""

from __future__ import annotations

import io
import zipfile
from typing import Any

import pandas as pd
from openpyxl import Workbook

MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024  # file HIS thật vài MB; quá mức này coi là bom nén
MAX_RATIO = 200  # tỉ lệ giải nén bất thường
MAX_MEMBERS = 2000


class UnsafeFile(ValueError):
    pass


def check_xlsx_bytes(content: bytes) -> None:
    """Từ chối file nén bất thường trước khi pandas/openpyxl đọc. File không phải zip (CSV) thì bỏ qua."""
    if not content.startswith(b"PK"):
        return
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            infos = z.infolist()
    except zipfile.BadZipFile as e:
        raise UnsafeFile("File Excel hỏng hoặc không đúng định dạng.") from e
    total = sum(i.file_size for i in infos)
    if len(infos) > MAX_MEMBERS or total > MAX_UNCOMPRESSED_BYTES or total > MAX_RATIO * max(len(content), 1):
        raise UnsafeFile("File Excel có cấu trúc bất thường (quá lớn khi giải nén) – từ chối để bảo vệ máy chủ.")


def _cell_value(v: Any) -> Any:
    """Số giữ dạng số (sắp xếp / tính được: 45 không thành "45.0"), ô trống / NaN để trống (không thành chữ "nan"),
    còn lại là CHUỖI. Không bao giờ trả công thức."""
    if v is None or (isinstance(v, float) and v != v) or v is pd.NaT:
        return None
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, float)):
        return int(v) if isinstance(v, float) and v.is_integer() else v
    try:
        import numpy as np

        if isinstance(v, np.integer):
            return int(v)
        if isinstance(v, np.floating):
            return None if np.isnan(v) else (int(v) if float(v).is_integer() else float(v))
    except ImportError:  # pragma: no cover
        pass
    return str(v)


def df_to_xlsx_bytes(df: pd.DataFrame, *, sheet_name: str | None = None, widths: list[int] | None = None,
                     freeze_header: bool = False) -> bytes:
    """Ghi DataFrame ra .xlsx: tiêu đề + dữ liệu đều là chuỗi thuần, không công thức.

    Khi widths=None dùng write-only mode (~3× nhanh hơn cho file lớn).
    """
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet._write_only import WriteOnlyCell

    if widths is not None:
        # Normal mode: cần column_dimensions để đặt chiều rộng cột.
        wb = Workbook()
        ws = wb.active
        if sheet_name:
            ws.title = sheet_name
        for c_idx, name in enumerate(df.columns, start=1):
            ws.cell(row=1, column=c_idx, value=str(name)).data_type = "s"
        for r_idx, r in enumerate(df.itertuples(index=False), start=2):
            for c_idx, v in enumerate(r, start=1):
                v = _cell_value(v)
                cell = ws.cell(row=r_idx, column=c_idx, value=v)
                if isinstance(v, str):
                    cell.data_type = "s"
        if freeze_header:
            ws.freeze_panes = "A2"
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    # Write-only mode: nhanh hơn, không hỗ trợ column_dimensions.
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(title=sheet_name or "Sheet")
    if freeze_header:
        ws.freeze_panes = "A2"
    header: list[WriteOnlyCell] = []
    for name in df.columns:
        c = WriteOnlyCell(ws, value=str(name))
        c.data_type = "s"
        header.append(c)
    ws.append(header)
    for r in df.itertuples(index=False):
        row: list[WriteOnlyCell] = []
        for v in r:
            v = _cell_value(v)
            c = WriteOnlyCell(ws, value=v)
            if isinstance(v, str):
                c.data_type = "s"
            row.append(c)
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def neutralize_formulas(ws: Any) -> int:
    """Sổ ghi bằng pandas/openpyxl: ô chữ bắt đầu bằng "=" bị lưu thành CÔNG THỨC (chèn công thức Excel) → ép về
    chuỗi thuần. Trả số ô đã sửa."""
    n = 0
    for row in ws.iter_rows():
        for cell in row:
            if cell.data_type == "f" or (isinstance(cell.value, str) and cell.value.startswith("=")):
                cell.data_type = "s"
                n += 1
    return n
