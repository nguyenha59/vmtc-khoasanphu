"""Chặn đoán mật khẩu: sai MAX_FAILS lần trong WINDOW (theo IP + tên đăng nhập) → khóa tạm đến hết cửa sổ.

Lưu trong bộ nhớ của tiến trình (một tiến trình nội bộ – đủ cho MVP). Khởi động lại máy chủ thì xóa bộ đếm.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict, defaultdict, deque

MAX_FAILS = 5
WINDOW_SECONDS = 15 * 60


class LoginThrottle:
    def __init__(self, max_fails: int = MAX_FAILS, window: float = WINDOW_SECONDS) -> None:
        self.max_fails, self.window = max_fails, window
        self._fails: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    @staticmethod
    def key(ip: str, username: str) -> str:
        return f"{ip}|{username.strip().lower()}"

    def _trim(self, q: deque[float], t: float) -> None:
        while q and q[0] <= t - self.window:
            q.popleft()

    def retry_after(self, key: str, t: float | None = None) -> int:
        """Số giây còn bị khóa (0 = được thử)."""
        t = time.monotonic() if t is None else t
        with self._lock:
            q = self._fails.get(key)
            if not q:
                return 0
            self._trim(q, t)
            return int(q[0] + self.window - t) + 1 if len(q) >= self.max_fails else 0

    def failed(self, key: str, t: float | None = None) -> None:
        t = time.monotonic() if t is None else t
        with self._lock:
            q = self._fails[key]
            self._trim(q, t)
            q.append(t)
            if len(self._fails) > 50_000:  # dọn khóa hết hạn (không để phình bộ nhớ khi bị dò hàng loạt)
                for k in list(self._fails):
                    self._trim(self._fails[k], t)
                    if not self._fails[k]:
                        del self._fails[k]

    def succeeded(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


login_throttle = LoginThrottle()
# Dò mật khẩu nhiều tên đăng nhập từ cùng một IP (password spraying): tổng số lần sai theo IP.
login_ip_throttle = LoginThrottle(max_fails=20, window=WINDOW_SECONDS)


def ip_bucket(key: str) -> str:
    """IPv6: mỗi thiết bị thường có cả dải /64 → gom theo /64, không cho xoay địa chỉ để né giới hạn / làm phình
    bộ nhớ. IPv4 và chuỗi không phải IP giữ nguyên."""
    import ipaddress

    try:
        ip = ipaddress.ip_address(key)
    except ValueError:
        return key
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


class RateLimiter:
    """Giới hạn số yêu cầu theo khóa (IP) trong cửa sổ trượt. Dùng cho trang form công khai (mở ra Internet)."""

    MAX_KEYS = 50_000

    def __init__(self, max_requests: int, window: float, max_keys: int = MAX_KEYS) -> None:
        self.max_requests, self.window, self.max_keys = max_requests, window, max_keys
        # Thứ tự = lần truy cập gần nhất (cũ → mới). Khóa nào được truy cập thì chuyển xuống cuối, nên mọi khóa đã
        # quá cửa sổ luôn nằm ở ĐẦU → dọn bằng cách bỏ từ đầu, mỗi khóa tốn O(1) (rà soát 20/11/2026, B4 + R2:
        # trước đây quét + sắp xếp toàn bộ 50.000 khóa ở mỗi IP mới khi bị quét hàng loạt).
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def _evict(self, t: float) -> None:
        while self._hits:
            oldest = next(iter(self._hits.values()))
            if oldest and oldest[-1] > t - self.window:
                break
            self._hits.popitem(last=False)  # mọi mốc của khóa này đã quá cửa sổ
        while len(self._hits) > self.max_keys:  # vẫn quá trần (quét hàng loạt IP trong một cửa sổ) → bỏ khóa cũ nhất
            self._hits.popitem(last=False)

    def hit(self, key: str, t: float | None = None) -> int:
        """Ghi một yêu cầu. Trả số giây phải chờ (0 = cho qua)."""
        t = time.monotonic() if t is None else t
        key = ip_bucket(key)
        with self._lock:
            q = self._hits.get(key)
            if q is None:
                q = self._hits[key] = deque()
            else:
                self._hits.move_to_end(key)
            while q and q[0] <= t - self.window:
                q.popleft()
            if len(q) >= self.max_requests:
                return int(q[0] + self.window - t) + 1
            q.append(t)
            self._evict(t)
            return 0

    def __len__(self) -> int:
        return len(self._hits)


# Thai phụ mở form + gửi: vài yêu cầu. 60 yêu cầu / 10 phút / IP là dư cho người thật, chặn quét / gọi dồn AI.
public_limiter = RateLimiter(max_requests=60, window=10 * 60)
