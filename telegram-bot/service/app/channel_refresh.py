"""Read-only public channel reconciliation. Never use public HTML as a Bot API payload."""
import argparse
import hashlib
import html
import json
import re
from difflib import SequenceMatcher
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

POST = re.compile(r'data-post="Fitness_Talks/(\d+)"')
BODY = re.compile(r'<div class="tgme_widget_message_text[^>]*>(.*?)</div>', re.S)


def page(number):
    with urlopen(f"https://t.me/s/Fitness_Talks/{number}", timeout=15) as response:
        source = response.read().decode()
    parts = POST.split(source)
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts), 2)}


def content(block):
    match = BODY.search(block)
    if not match:
        return None
    return html.unescape(match[1])


def reconcile(root, numbers):
    audit = root / "Аудит перед единым проходом"
    baseline = json.loads((audit / "Лента.json").read_text("utf8"))
    verified = root / "Согласованные правки"
    observations = audit / "Обновления"
    cached = {}
    for number in dict.fromkeys(numbers):
        if number not in cached:
            cached.update(page(number))
        block = cached.get(number, "")
        current = content(block)
        if current is None:
            print(number, "Нет публичного текста. Нужна проверка.")
            continue
        history = observations / str(number)
        copies = sorted(history.glob("*.html"))
        approved = verified / f"{number} — лента.html"
        if approved.exists():
            copies.append(approved)
        previous = baseline.get(str(number), "")
        if copies:
            latest = max(copies, key=lambda path: path.stat().st_mtime_ns)
            previous = latest.read_text("utf8")
        old = content(previous)
        if old == current:
            print(number, "Совпадает")
            continue
        history.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        digest = hashlib.sha256(current.encode()).hexdigest()[:12]
        (history / f"{timestamp}-{digest}.html").write_text(block, "utf8")
        print(number, "Новая копия" if old is None else "Изменение")
        if old is not None:
            for op, a, b, c, d in SequenceMatcher(None, old, current, autojunk=False).get_opcodes():
                if op != "equal":
                    print(repr(old[a:b]), "→", repr(current[c:d]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Сверка публичных подписей Fitness_Talks")
    parser.add_argument("root", type=Path)
    parser.add_argument("numbers", type=int, nargs="+")
    args = parser.parse_args()
    reconcile(args.root, args.numbers)
