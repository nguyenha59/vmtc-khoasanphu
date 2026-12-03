"""Che dữ liệu cá nhân trước khi gửi mô hình ngôn ngữ (docs/05 mục 1).

Còn sót số điện thoại / CCCD / tên → MaskResult(ok=False): KHÔNG gửi cho LLM.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Lock

from core.textutil import deaccent, nfc

log = logging.getLogger(__name__)
_NER_LOCK = Lock()

# SĐT: 0xxx / +84xxx / 84xxx / (+84), cho phép dấu cách, chấm, gạch giữa các số.
PHONE_RE = re.compile(r"(?<!\d)(?:\(?\+?84\)?|0)(?:[\s.\-]?\d){9,10}(?!\d)")
# Thẻ BHYT: 2 chữ + 13 số (DN4010123456789).
BHYT_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}\d{13}(?!\d)")
# Hộ chiếu: 1–2 chữ + 7–8 số (C1234567, B9876543).
PASSPORT_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{1,2}\d{7,8}(?![A-Za-z0-9])")
# Mã số 7–8 chữ số đứng riêng (PID / mã BN của người khác).
# Không đứng giữa số khác / ngày (14/11/2026, 1.234.567). Sau "BN:" hay trước dấu phẩy vẫn phải che.
CODE_RE = re.compile(r"(?<![\d/.])\d{7,8}(?![\d/]|[.,]\d)")
# Đường dẫn / mạng xã hội.
URL_RE = re.compile(r"(?:https?://|www\.|(?:fb|facebook|zalo|instagram|tiktok)\.(?:com|me|vn)/)\S+", re.IGNORECASE)
# Ngày sinh: "sinh ngày 12/03/1995", "ns 1995", "DOB 12-03-1995"; ngày có năm 4 số trước 2020.
DOB_RE = re.compile(
    r"(?:(?:ngày|ngay)\s+sinh|sinh\s+(?:ngày|ngay|năm|nam)|\bns|\bdob)\s*:?\s*(?:\d{1,2}[/.\-]\d{1,2}[/.\-])?\d{4}",
    re.IGNORECASE,
)
OLD_DATE_RE = re.compile(r"(?<!\d)\d{1,2}[/.\-]\d{1,2}[/.\-](?:19\d{2}|200\d|201\d)(?!\d)")
# Chữ cái viết hoa tiếng Việt (không dùng dải À-Ỹ vì dải đó lẫn cả chữ thường như "đ").
_UP = "A-ZĐÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ"
_CAP_WORD = rf"[{_UP}][\w.]*"
# Địa chỉ: từ khóa địa chỉ CHỈ tính khi theo sau là số hoặc chữ viết hoa ("đường Láng", "quận 3", "P.Bến Nghé")
# → không che nhầm "đường huyết", "tiểu đường", "dương tính", "quan trọng". Lấy tới dấu phẩy / chấm phẩy,
# nối tiếp đoạn sau dấu phẩy nếu đoạn đó cũng là địa chỉ hoặc chỉ gồm ≤ 4 từ viết hoa (tên phường / quận).
_ADDR_WORD = (
    r"(?i:số\s*nhà|nhà\s*số|so\s*nha|nha\s*so|ngõ|ngách|hẻm|kiệt|đường|phố|phường|quận|huyện|thị\s*xã|thôn|xóm|"
    r"tổ\s*dân\s*phố|khu\s*phố|chung\s*cư|tòa|toà|ngo|ngach|hem|duong|pho|phuong|quan|huyen|thon|xom|"
    r"P\.|Q\.|TP\.?|ở|o)"
)
# "đường 75g" (nghiệm pháp dung nạp đường) là liều lượng, không phải số nhà / tên đường.
_DOSE = r"\s*\d+(?:[.,]\d+)?\s*(?i:g|gr|gam|gram|mg|ml|%)(?!\w)"
_ADDR_KEY = rf"(?:(?i:địa\s*chỉ|dia\s*chi|\bđc|\bdc)\s*:?|\b{_ADDR_WORD}(?!{_DOSE})(?=\s*(?:\d|[{_UP}])))"
_CAPS_SEG = rf"{_CAP_WORD}(?:\s+{_CAP_WORD}){{0,3}}(?=\s*(?:[,;\n]|$))"
ADDRESS_RE = re.compile(
    rf"{_ADDR_KEY}[^,;\n]{{0,60}}(?:,\s*(?:{_ADDR_KEY}[^,;\n]{{0,40}}|{_CAPS_SEG}))*"
)
# "tên Hùng", "ten hung", "tên là Trần Tuấn": viết hoa → tới 3 từ; viết thường → 1 từ.
NAMED_RE = re.compile(rf"\b(?:[Tt]ên|[Tt]en|TÊN|TEN)(?:\s+(?:là|la))?\s+(?:{_CAP_WORD}(?:\s+{_CAP_WORD}){{0,2}}|[a-zđ]\w+)")
# CCCD 12 số, kể cả viết tách nhóm "0123 4567 8901".
CCCD_RE = re.compile(r"(?<!\d)\d(?:[\s.\-]?\d){11}(?!\d)")
# CMND cũ 9 số.
CMND_RE = re.compile(r"(?<!\d)\d{9}(?!\d)")
# Lưới an toàn ở lần quét 2: mọi dãy ≥ 9 chữ số (kể cả có dấu tách) đều coi là còn sót.
LONG_NUMBER_RE = re.compile(r"(?<!\d)\d(?:[\s.\-]?\d){8,}(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Email viết tránh "@" / "." (rà soát 20/11/2026, A1): "lan at gmail dot com", "lan a còng gmail chấm com".
SPOKEN_EMAIL_RE = re.compile(
    r"(?i)[\w.+-]+\s*[\(\[]?\s*(?:@|\bat|\ba\s*còng|\ba\s*cong)\s*[\)\]]?\s*[\w-]+"
    r"(?:\s*[\(\[]?\s*(?:\.|dot|chấm|cham)\s*[\)\]]?\s*[\w-]+){0,2}"
    r"\s*[\(\[]?\s*(?:\.|dot|chấm|cham)\s*[\)\]]?\s*(?:com|net|org|edu|vn|gov)\b"
)
# Số đọc bằng chữ / lẫn chữ số (A1): "không chín một hai ba bốn năm sáu bảy tám", "09 một hai 345 sáu bảy tám".
_DIGIT_WORDS = {
    "không": 1, "khong": 1, "một": 1, "mot": 1, "mốt": 1, "hai": 1, "ba": 1, "bốn": 1, "bon": 1, "tư": 1,
    "năm": 1, "nam": 1, "lăm": 1, "lam": 1, "sáu": 1, "sau": 1, "bảy": 1, "bẩy": 1, "bay": 1, "tám": 1, "tam": 1,
    "chín": 1, "chin": 1, "linh": 1, "o": 1,
}
_DIGIT_TOKEN = r"(?:\d+|" + "|".join(sorted((re.escape(w) for w in _DIGIT_WORDS), key=len, reverse=True)) + r")"
SPOKEN_NUMBER_RE = re.compile(rf"(?i)(?<!\w){_DIGIT_TOKEN}(?:[\s,.\-]+{_DIGIT_TOKEN}){{4,}}(?!\w)")
SPOKEN_MIN_DIGITS = 9  # ≥ 9 chữ số (SĐT 10 số, CMND 9 số) – "hai ba ngày" / "tuần 12" không bị che


def _mask_spoken_numbers(text: str) -> tuple[str, int]:
    def repl(m: re.Match[str]) -> str:
        tokens = re.findall(_DIGIT_TOKEN, m.group(0), flags=re.I)
        digits = sum(len(t) if t.isdigit() else 1 for t in tokens)
        words = sum(not t.isdigit() for t in tokens)
        # Có ≥ 3 chữ số đọc bằng chữ: dãy toàn chữ số (vd huyết áp "130 85 128 80") do mẫu số thường xử lý,
        # không che nhầm ở đây.
        return "[SĐT]" if digits >= SPOKEN_MIN_DIGITS and words >= 3 else m.group(0)

    out = SPOKEN_NUMBER_RE.sub(repl, text)
    return out, out.count("[SĐT]") - text.count("[SĐT]")
PLACEHOLDER_RE = re.compile(r"\[(?:SĐT|CCCD|PID|EMAIL|TÊN|BS|BHYT|HỘ CHIẾU|MÃ|LINK|NGÀY SINH|ĐỊA CHỈ)\]")

NerFn = Callable[[str], list[str]]


@dataclass
class MaskResult:
    text: str
    ok: bool
    replaced: dict[str, int] = field(default_factory=dict)
    leftovers: list[str] = field(default_factory=list)  # chỉ nhãn loại, KHÔNG chứa giá trị
    # Tên người NER tìm thấy trong toàn văn – chỉ dùng trong bộ nhớ để che đoạn trích (mask_fragment); không lưu, không in.
    persons: list[str] = field(default_factory=list, repr=False)


def _underthesea_ner(text: str) -> list[str]:
    """Trả danh sách thực thể người (PER) do underthesea nhận dạng."""
    from underthesea import ner  # nhập muộn vì nạp mô hình chậm

    persons: list[str] = []
    current: list[str] = []
    # Underthesea initializes shared tokenization/POS/chunk/NER models lazily. Concurrent
    # first calls can see partially initialized models (e.g. featurizer=None).
    with _NER_LOCK:
        tokens = ner(text)
    for token in tokens:
        word, tag = token[0], token[-1]
        if tag == "B-PER":
            if current:
                persons.append(" ".join(current))
            current = [word]
        elif tag == "I-PER" and current:
            current.append(word)
        else:
            if current:
                persons.append(" ".join(current))
            current = []
    if current:
        persons.append(" ".join(current))
    return persons


_default_ner: NerFn | None = None


def default_ner() -> NerFn | None:
    global _default_ner
    if _default_ner is None:
        try:
            import underthesea  # noqa: F401

            _default_ner = _underthesea_ner
        except Exception:  # pragma: no cover - thiếu thư viện
            log.warning("Không có underthesea – không xác minh được tên trong văn bản.")
            return None
    return _default_ner


# Đệm tên tiếng Việt không tự định danh một người – không che riêng lẻ để khỏi làm hỏng ghi chú.
_NAME_PARTICLES = {"thị", "văn", "thi", "van"}

# Thuật ngữ y khoa có chữ trùng họ / tên người ("Dương" – dương tính, "Đường" – đường huyết, "Hồng" – hồng cầu,
# "Tâm" – tâm thu…). Giữ nguyên khi che tên, nếu không ghi chú mất nghĩa ("HPV [TÊN] tính 16").
# So cả dạng có dấu và không dấu, không phân biệt hoa thường; chỉ giữ đúng CỤM (một chữ "Dương" đứng riêng vẫn bị che).
_MEDICAL_TERMS = [
    "dương tính", "âm tính", "đường huyết", "đường máu", "đường niệu", "hồng cầu", "bạch cầu", "tiểu cầu",
    "tâm thu", "tâm trương", "huyết áp", "thai nhi", "tử cung", "cổ tử cung", "phụ khoa", "sản khoa", "nội khoa",
]
_MEDICAL_RE = re.compile(
    r"(?<!\w)(?:" + "|".join(sorted({re.escape(v) for t in _MEDICAL_TERMS for v in (t, deaccent(t))}, key=len, reverse=True))
    + r")(?!\w)",
    re.IGNORECASE,
)
_SHIELD_BASE = 0xE100  # ký tự vùng riêng (không phải \w) giữ chỗ cho cụm thuật ngữ trong lúc che


def _shield_terms(text: str, name_set: frozenset[str] | None = None) -> tuple[str, list[str]]:
    kept: list[str] = []

    def keep(m: re.Match[str]) -> str:
        # Thuật ngữ trùng khớp chính xác với một biến thể tên bệnh nhân / bác sĩ → không shield,
        # để bước che tên (_sub_words) xử lý thay thế bằng [TÊN].
        if name_set and deaccent(m.group(0)).lower() in name_set:
            return m.group(0)
        kept.append(m.group(0))
        return chr(_SHIELD_BASE + len(kept) - 1)

    return _MEDICAL_RE.sub(keep, text), kept


def _unshield(text: str, kept: list[str]) -> str:
    for i, term in enumerate(kept):
        text = text.replace(chr(_SHIELD_BASE + i), term)
    return text


def _name_variants(full_name: str) -> list[str]:
    """Họ tên đầy đủ, từng từ trong tên và từng cặp từ liền nhau, kèm dạng không dấu.

    Che mọi từ (không chỉ từ cuối) vì tên nước ngoài có thể đặt tên gọi trước họ
    ("Yuki Tanaka", "Emily Smith") hoặc tên gọi hai âm ("Kim Min Ji").
    """
    full_name = nfc(full_name).strip()
    if not full_name:
        return []
    parts = full_name.split()
    variants = {full_name}
    variants |= {p for p in parts if p.lower() not in _NAME_PARTICLES}
    variants |= {" ".join(parts[i : i + 2]) for i in range(len(parts) - 1)}
    # Dạng không dấu: từ đơn ngắn ("Đỗ"→"do", "Hồ"→"ho", "Lê"→"le") trùng chữ thường trong ghi chú
    # không dấu → chỉ thêm dạng không dấu cho cụm nhiều từ hoặc từ dài ≥ 4 ký tự.
    variants |= {deaccent(v) for v in list(variants) if " " in v or len(v) >= 4 or deaccent(v) == v}
    return sorted((v for v in variants if len(v) >= 2), key=len, reverse=True)


def _sub_words(text: str, words: list[str], placeholder: str) -> tuple[str, int]:
    n = 0
    for w in words:
        pattern = re.compile(rf"(?<!\w){re.escape(w)}(?!\w)", re.IGNORECASE)
        text, k = pattern.subn(placeholder, text)
        n += k
    return text, n


def _regex_pass(text: str, pid: str | None) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    # PID trước: PID có thể đủ dài để trùng mẫu số giấy tờ.
    if pid:
        text, counts["PID"] = re.subn(rf"(?<!\w){re.escape(pid)}(?!\w)", "[PID]", text)
    text, counts["EMAIL"] = EMAIL_RE.subn("[EMAIL]", text)
    text, k = SPOKEN_EMAIL_RE.subn("[EMAIL]", text)
    counts["EMAIL"] += k
    text, counts["LINK"] = URL_RE.subn("[LINK]", text)
    text, counts["BHYT"] = BHYT_RE.subn("[BHYT]", text)
    text, counts["NGÀY SINH"] = DOB_RE.subn("[NGÀY SINH]", text)
    text, k = OLD_DATE_RE.subn("[NGÀY SINH]", text)
    counts["NGÀY SINH"] += k
    text, counts["SĐT"] = PHONE_RE.subn("[SĐT]", text)
    text, counts["CCCD"] = CCCD_RE.subn("[CCCD]", text)
    text, k = _mask_spoken_numbers(text)  # sau mẫu số thường: chỉ bắt phần còn sót (chữ / lẫn chữ số)
    counts["SĐT"] += k
    text, k = CMND_RE.subn("[CCCD]", text)
    counts["CCCD"] += k
    text, counts["HỘ CHIẾU"] = PASSPORT_RE.subn("[HỘ CHIẾU]", text)
    text, counts["MÃ"] = CODE_RE.subn("[MÃ]", text)
    text, counts["ĐỊA CHỈ"] = ADDRESS_RE.subn("[ĐỊA CHỈ]", text)
    text, counts["TÊN"] = NAMED_RE.subn(lambda m: m.group(0).split()[0] + " [TÊN]", text)
    return text, counts


_NER_NOT_NAMES = {
    "tai", "tai kham", "pap", "pap smear", "kham", "sieu am", "thai", "be", "con", "doppler", "double", "triple",
    "npdn", "ogtt", "rh", "gbs", "hpv", "insulin",
    "tha", "dtdtk", "sa", "xn", "ha", "bp", "hiv", "hbsag", "ctg", "cccd",
    # rà soát 18/11/2026: "SA NT", "XN GBS", "KH cần phiên dịch" bị che thành [TÊN]
    "nt", "kh", "bs", "kgm", "tkss", "tk", "hs", "cbnv", "ycbs", "dky", "dk", "w", "d", "2d", "3d", "4d", "sa4d",
    "sadd", "ctm", "tptnt", "nst", "bhcg", "leep", "ivf", "iui", "nipt", "drp", "mvm", "ovm", "ko", "bn", "tt", "kq",
    "vmc", "dau do", "monitor", "goi", "mo", "pt", "ps", "lmt", "kn", "ck",
}


# Âm tiết vừa là từ chuyên môn vừa là tên người Việt ("Thái", "Hà", "Tài", "Mơ"…): chỉ coi là chuyên môn khi viết HOA
# kiểu viết tắt ("HA", "THA") – "Thái Hà", "Hà" vẫn là tên (rà soát code 18/11/2026).
_NAME_LIKE = {"thai", "ha", "tai", "mo", "be", "con", "tha", "kim", "lan"}


def _medical_token(tok: str) -> bool:
    plain = deaccent(tok).lower()
    if plain not in _NER_NOT_NAMES:
        return False
    if plain in _NAME_LIKE:
        # "HA", "THA" (viết hoa, không dấu) hoặc viết thường ("thai") = chuyên môn; "Thái", "Hà" (viết hoa chữ đầu) = tên
        return tok.islower() or (tok.isupper() and len(tok) >= 2 and deaccent(tok) == tok)
    return True


def _medical_only(entity: str) -> bool:
    """Cụm chỉ gồm chữ viết tắt / từ chuyên môn (vd "SA NT", "XN GBS") – không phải tên người.
    Cụm có âm tiết giống tên ("Thái Hà", "Hà") mà không viết hoa kiểu viết tắt → vẫn là tên."""
    toks = entity.replace("/", " ").replace("+", " ").split()
    if len(toks) > 1 and " ".join(deaccent(t).lower() for t in toks) in _NER_NOT_NAMES:
        return True  # cụm chuyên môn nhiều chữ: "Tái khám", "Siêu âm", "Pap smear"
    return bool(toks) and all(_medical_token(t) for t in toks)


class NerUnavailable(Exception):
    """Không thể hoàn tất bước kiểm chứng tên; không được coi là không có tên."""


def _ner_persons(text: str, ner: NerFn | None) -> list[str]:
    if ner is None:
        return []
    stripped = PLACEHOLDER_RE.sub(" ", text)
    try:
        found = ner(stripped)
        if not isinstance(found, list) or not all(isinstance(p, str) for p in found):
            raise TypeError("NER trả sai kiểu")
    except Exception as e:
        log.warning("NER không dùng được (%s)", type(e).__name__)
        raise NerUnavailable from e
    # Bỏ chữ viết tắt y khoa toàn chữ hoa (ĐTĐTK, THA, SA…) và từ y khoa đầu câu ("Tái khám", "Pap smear")
    # mà NER hay nhận nhầm là tên người.
    return [
        p for p in found
        if isinstance(p, str) and len(p.strip()) >= 2 and not PLACEHOLDER_RE.fullmatch(p.strip())
        and not _medical_only(p.strip())
    ]


def mask_text(
    text: str,
    *,
    full_name: str | None = None,
    pid: str | None = None,
    doctor_names: list[str] | None = None,
    ner: NerFn | None | bool = True,
) -> MaskResult:
    """Che SĐT, CCCD, PID, email, tên khách, tên bác sĩ; quét lại lần 2."""
    ner_fn: NerFn | None = default_ner() if ner is True else (ner or None)  # type: ignore[assignment]
    text = nfc(text or "")
    if not text.strip():
        return MaskResult(text=text, ok=True)

    masked, counts = _regex_pass(text, pid)
    name_words = _name_variants(full_name or "")
    doc_words: list[str] = []
    for dn in doctor_names or []:
        clean = re.sub(r"^(BS\.?|Bác sĩ|ThS\.?|TS\.?)\s*", "", nfc(dn), flags=re.IGNORECASE)
        doc_words += _name_variants(clean)
    name_set = frozenset(deaccent(w).lower() for w in [*name_words, *doc_words])
    masked, shielded = _shield_terms(masked, name_set=name_set or None)
    masked, k = _sub_words(masked, name_words, "[TÊN]")
    counts["TÊN"] = counts.get("TÊN", 0) + k
    masked, counts["BS"] = _sub_words(masked, sorted(set(doc_words), key=len, reverse=True), "[BS]")

    ner_failed = ner is True and ner_fn is None
    try:
        persons = _ner_persons(masked, ner_fn)
    except NerUnavailable:
        persons, ner_failed = [], True
    if persons:
        masked, k = _sub_words(masked, sorted(set(persons), key=len, reverse=True), "[TÊN]")
        counts["TÊN"] = counts.get("TÊN", 0) + k

    # Lần quét thứ 2
    leftovers: list[str] = []
    for rx, label in ((LONG_NUMBER_RE, "SỐ"), (EMAIL_RE, "EMAIL"), (PASSPORT_RE, "HỘ CHIẾU"), (URL_RE, "LINK"),
                      (CODE_RE, "MÃ")):
        leftovers += [label for _m in rx.finditer(masked)]
    if pid and re.search(rf"(?<!\w){re.escape(pid)}(?!\w)", masked):
        leftovers.append("PID")
    for w in name_words:
        if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", masked, re.IGNORECASE):
            leftovers.append("TÊN")
    try:
        leftovers += ["NER" for _p in _ner_persons(masked, ner_fn)]
    except NerUnavailable:
        ner_failed = True
    if ner_failed:
        leftovers.append("NER_UNAVAILABLE")
    masked = _unshield(masked, shielded)
    return MaskResult(
        text=masked, ok=not leftovers, replaced={k: v for k, v in counts.items() if v}, leftovers=leftovers,
        persons=sorted(set(persons)),
    )


def mask_fragment(fragment: str, *, full_name: str | None, pid: str | None, persons: list[str]) -> str:
    """Che một đoạn trích (bằng chứng) của văn bản gốc trước khi LƯU. Dùng lại tên NER đã tìm trong toàn văn.
    Che không sạch → trả rỗng (không lưu gì còn hơn lưu dữ liệu cá nhân)."""
    if not (fragment or "").strip():
        return ""
    def present(t: str) -> list[str]:  # chỉ tên còn thật sự xuất hiện (lần quét 2 chạy trên văn bản đã che)
        return [p for p in persons if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", t, re.IGNORECASE)]

    r = mask_text(fragment, full_name=full_name, pid=pid, ner=present)
    return r.text if r.ok else ""
