"""FHIR resource 小工具函式(store 與 tools 共用)。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # **只在型別檢查時 import,執行時不 import。**
    #
    # `fhir_copilot.store.base` 這一行會先跑 `store/__init__.py`,而它 import
    # `store.local`,`store.local` 又 import 回這裡——一個真正的循環。它一直沒炸
    # 只是因為進入點剛好都是先碰到 `tools.base`;2026-07-27 加一個字母序排在
    # 前面的工具模組(allergies)就把進入點換掉,ImportError 立刻出現。
    #
    # JsonDict 只是型別別名、只出現在標註裡,而這個檔案有 `from __future__
    # import annotations`,所以標註是字串、執行期不需要這個名字。
    from fhir_copilot.store.base import JsonDict

_MISSING_DATETIME_SORT_KEY = (0, 0, 0, -1)


def patient_display_name(patient: JsonDict) -> str:
    """從 Patient.name 取顯示名(偏好 use=official)。"""
    names = patient.get("name") or []
    if not names:
        return "(unnamed)"
    chosen = next((n for n in names if n.get("use") == "official"), names[0])
    given = " ".join(chosen.get("given") or [])
    family = chosen.get("family") or ""
    full = f"{given} {family}".strip()
    return full or "(unnamed)"


def coding_text(codeable_concept: JsonDict | None) -> str | None:
    """取 CodeableConcept 的顯示文字:優先 text,其次第一個 coding.display,再其次 coding.code。"""
    if not codeable_concept:
        return None
    text = codeable_concept.get("text")
    if text:
        return str(text)
    codings = codeable_concept.get("coding") or []
    if codings:
        first = codings[0]
        display = first.get("display") or first.get("code")
        return str(display) if display else None
    return None


def coding_system_code(codeable_concept: JsonDict | None) -> tuple[str | None, str | None]:
    """取第一個 coding 的 (system, code)。"""
    if not codeable_concept:
        return None, None
    codings = codeable_concept.get("coding") or []
    if not codings:
        return None, None
    first = codings[0]
    system = first.get("system")
    code = first.get("code")
    return (str(system) if system else None), (str(code) if code else None)


_DATE_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?P<zone>Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))?"
)


def date_text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def ordering_note(values: Iterable[object]) -> str | None:
    """Check before truncation so even omitted imprecise dates trigger disclosure."""
    for value in values:
        match = _DATE_TIME.fullmatch(value) if isinstance(value, str) else None
        if not match or not match["zone"] or datetime_sort_key(value) == _MISSING_DATETIME_SORT_KEY:
            return (
                "有時區的時間依 UTC 排序,無時區者依原日曆與鐘面時間排列。"
                "升冪時年、月、日排在同區間較精確資料之前,缺漏或無效值排最前,降冪反向。"
                "精度或時區不足時,顯示順序及筆數截取無法保證實際先後。"
            )
    return None


def datetime_sort_key(value: object) -> tuple[int, int, int, int]:
    """Use zero for absent month/day and -1 for unknown time, distinct from midnight."""
    if not isinstance(value, str) or not value:
        return _MISSING_DATETIME_SORT_KEY
    try:
        if len(value) == 4 and value.isascii() and value.isdigit():
            return date(int(value), 1, 1).year, 0, 0, -1
        if len(value) == 7 and value[4] == "-":
            month = date.fromisoformat(value + "-01")
            return month.year, month.month, 0, -1
        if len(value) == 10 and value[4] == value[7] == "-":
            day = date.fromisoformat(value)
            return day.year, day.month, day.day, -1
        if not _DATE_TIME.fullmatch(value):
            return _MISSING_DATETIME_SORT_KEY
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone(UTC)
        seconds = (stamp.hour * 60 + stamp.minute) * 60 + stamp.second
        return stamp.year, stamp.month, stamp.day, seconds * 1_000_000 + stamp.microsecond
    except (ValueError, OverflowError):
        return _MISSING_DATETIME_SORT_KEY
