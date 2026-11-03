#!/usr/bin/env python3
"""Проба ног каскада: по одному вызову, раз в неделю.

Зачем. Разбор 2026-11-03: tavily и parallel отдавали 403 неизвестно сколько
времени. Отказ не был виден, потому что zai отвечал первым и каскад шёл мимо —
запасная нога, которую никто не зовёт, это не запасная нога. Учёт полос писал
только те вызовы, что случились, а этих вызовов не было.

Проба дёргает каждую ногу по одному разу и кладёт итог в logs/lane_probe.json
(один файл, перезаписывается). deep_research_health показывает его строкой и
ругается, если нога не ответила или проба устарела.

Квота: один запрос на ногу. Прогон раз в неделю — это единицы центов и минута
времени против недель слепоты.

Запуск: python3 scripts/ops/deep_research_lane_probe.py [--json]
"""

import datetime
import importlib.util
import json
import os
import sys
import time

CORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "deep_research.py")
OUT = os.environ.get("LANE_PROBE_OUT") or os.path.join(
    os.path.dirname(CORE), "..", "..", "logs", "lane_probe.json"
)
# Запрос нарочно скучный и стабильный: проба проверяет ногу, а не выдачу.
QUERY = ["python 3.14 asyncio changes"]
OBJECTIVE = "python 3.14 asyncio changes"
KEY_PLACEHOLDER = "probe"


def load_core():
    spec = importlib.util.spec_from_file_location("dr_core", CORE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    mod = load_core()
    key = ""
    try:
        key = mod.parallel_key() or ""
    except Exception:  # ponytail: broad — проба не должна падать из-за ключа
        pass
    rungs = mod._cascade(list(QUERY), key, OBJECTIVE)

    result = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "lanes": {}}
    failed = []
    for name, call in rungs:
        started = time.time()
        try:
            body = call()
            secs = time.time() - started
            size = len(body or "")
            ok = bool(size)
            row = {"ok": ok, "secs": round(secs, 1), "chars": size}
            if not ok:
                row["err"] = "empty answer"
                failed.append(name)
            print(f"{name:<16} {'ok' if ok else 'ПУСТО':<8} {secs:>5.1f}с {size:>6} знаков")
        except Exception as exc:  # ponytail: broad — любая нога может отвалиться
            secs = time.time() - started
            row = {"ok": False, "secs": round(secs, 1), "err": f"{type(exc).__name__}: {exc}"[:200]}
            failed.append(name)
            print(f"{name:<16} {'ОТКАЗ':<8} {secs:>5.1f}с {row['err'][:70]}")
        result["lanes"][name] = row

    path = os.path.abspath(OUT)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print(f"\nитог: {len(rungs) - len(failed)} из {len(rungs)} ног отвечают; записано в {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
