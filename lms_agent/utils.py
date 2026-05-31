import html
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


try:
    LOCAL_TZ = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:
    # Windows Python may not have tzdata installed; fall back to China Standard Time.
    LOCAL_TZ = timezone(timedelta(hours=8))


def ensure_dirs(*paths: Path) -> None:
    for path in paths:
        path.mkdir(parents=True, exist_ok=True)


def safe_name(value: str, limit: int = 80) -> str:
    value = re.sub(r"[\\/:*?\"<>|]+", "_", value or "untitled")
    value = re.sub(r"\s+", " ", value).strip(" .")
    return value[:limit] or "untitled"


def clean_html(value: str) -> str:
    text = html.unescape(value or "")
    text = re.sub(r"</p>\s*<p>", "\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def local_time(iso_value: str | None) -> str:
    if not iso_value:
        return ""
    dt = datetime.fromisoformat(iso_value.replace("Z", "+00:00"))
    return dt.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_text_if_exists(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def approx_tokens(text: str) -> int:
    return max(1, len(text) // 3)
