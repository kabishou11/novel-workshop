"""时间戳。统一用带本地时区偏移的 ISO 格式，便于作者回查先后。"""

from __future__ import annotations

from datetime import datetime


def now_stamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
