"""Ngày hiện tại cho agent: LLM không biết hôm nay là ngày nào, embedding không hiểu "yesterday".

- `today()`: ngày theo giờ server, hoặc cố định bằng biến AGENT_TODAY=YYYY-MM-DD
  (để demo với bộ dữ liệu sinh cho một ngày cụ thể).
- `date_line()`: một dòng "Today is …" đặt vào prompt để LLM tự quy đổi ngày tương đối.
- `expand_relative_dates()`: thêm ngày tuyệt đối vào câu truy vấn trước khi embedding,
  vì tài liệu ghi "2026-11-29" chứ không ghi "yesterday". Đây là dạng đơn giản nhất của
  query rewriting — viết lại câu hỏi cho khớp cách tài liệu được viết.
"""
import os
import re
from datetime import date, timedelta

_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\byesterday\b", re.I), "yesterday"),
    (re.compile(r"\btoday\b", re.I), "today"),
    (re.compile(r"\blast week\b|\bprevious week\b|\bpast week\b", re.I), "last_week"),
    (re.compile(r"\bthis week\b", re.I), "this_week"),
    (re.compile(r"\blast month\b", re.I), "last_month"),
    (re.compile(r"\bthis month\b", re.I), "this_month"),
]


def today() -> date:
    value = os.getenv("AGENT_TODAY", "").strip()
    if value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass  # sai định dạng thì dùng ngày thật thay vì làm hỏng mọi câu trả lời
    return date.today()


def _long(d: date) -> str:
    return f"{d:%A}, {d:%B} {d.day}, {d.year} ({d.isoformat()})"


def date_line() -> str:
    """Dòng ngày hiện tại đặt vào prompt, vd "Today is Monday, November 30, 2026 (2026-11-30)."."""
    return f"Today is {_long(today())}."


def _range(start: date, end: date) -> str:
    return f"{start.isoformat()} to {end.isoformat()}"


def expand_relative_dates(query: str) -> str:
    """Nối ngày tuyệt đối vào câu truy vấn nếu có "yesterday", "last week"…; không có thì giữ nguyên."""
    now = today()
    monday = now - timedelta(days=now.weekday())
    first_of_month = now.replace(day=1)
    last_month_end = first_of_month - timedelta(days=1)
    hints = {
        "yesterday": lambda: f"yesterday = {_long(now - timedelta(days=1))}",
        "today": lambda: f"today = {_long(now)}",
        "last_week": lambda: f"last week = {_range(monday - timedelta(days=7), monday - timedelta(days=1))}",
        "this_week": lambda: f"this week = {_range(monday, now)}",
        "last_month": lambda: f"last month = {last_month_end:%B %Y}",
        "this_month": lambda: f"this month = {now:%B %Y}",
    }
    found = [hints[key]() for pattern, key in _PATTERNS if pattern.search(query)]
    return f"{query} ({'; '.join(found)})" if found else query
