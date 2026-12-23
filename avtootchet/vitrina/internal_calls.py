"""Локальный список исключений для статистики. Журнал в 1С и снимок SQLite не меняются."""
from __future__ import annotations

import json
import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from ..marketing.export import CALLBACK_HOURS


def _number(text: str) -> str:
    digits = re.sub(r"\D", "", text or "")
    if len(digits) == 11 and digits[0] in "78":
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


@dataclass(frozen=True)
class CallExclusions:
    codes: frozenset[str] = frozenset()
    phones: frozenset[str] = frozenset()

    @classmethod
    def load(cls, path: Path) -> "CallExclusions":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return cls()
        if not isinstance(data, dict) or data.keys() - {"client_codes", "phones"}:
            raise ValueError("Неверные поля списка исключений")
        codes, phones = data.get("client_codes", []), data.get("phones", [])
        for values in (codes, phones):
            if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
                raise ValueError("Нужен список непустых строк")
        numbers = frozenset(_number(v) for v in phones)
        if "" in numbers:
            raise ValueError("Нужен полный номер телефона")
        return cls(frozenset(v.strip() for v in codes), numbers)

    def matches(self, call: dict, owners: dict) -> bool:
        # Пользователь 1С принял или совершил звонок. Проверяем только вторую сторону.
        code = call.get("client_code")
        phone = _number(call.get("phone"))
        if code in self.codes or phone in self.phones:
            return True
        # Без контрагента по телефону можно сделать вывод только при однозначной привязке.
        cards = owners.get(phone)
        return bool(not code and phone and cards and cards <= self.codes)


def refresh_callbacks(calls: list[dict], excluded: list[dict], as_of: datetime | None) -> None:
    """У общего номера исключённый разговор мог закрыть пропущенный звонок клиента.
    Пересчитываем только затронутые номера по хронологической выборке, до фильтров сайта.
    """
    affected = {c["phone"] for c in excluded if c.get("phone")}
    if not affected:
        return
    contacts = defaultdict(list)
    missed = []
    for c in calls:
        phone = c.get("phone")
        if phone not in affected:
            continue
        if c["missed"]:
            missed.append(c)
        elif c.get("dir") == "out" or float(c.get("dur") or 0) > 0:
            contacts[phone].append(c["_t"])
    for c in missed:
        times = contacts[c["phone"]]
        start = c["_t"]
        end = start + timedelta(hours=CALLBACK_HOURS)
        i = bisect_right(times, start)
        if i < len(times) and times[i] <= end:
            c["callback"] = "да"
            c["callback_min"] = round((times[i] - start).total_seconds() / 60, 1)
        else:
            c["callback"] = "ожидание" if as_of and end > as_of else "нет"
            c["callback_min"] = ""
