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


def public_feed():
    seen = {}
    before = None
    while True:
        address = "https://t.me/s/Fitness_Talks"
        if before:
            address += f"?before={before}"
        with urlopen(address, timeout=16) as response:
            parts = POST.split(response.read().decode())
        numbers = [int(parts[i]) for i in range(1, len(parts), 2)]
        if not numbers:
            if not seen:
                raise ValueError("Канал не вернул публикаций")
            return seen
        for i, number in enumerate(numbers):
            seen.setdefault(number, parts[2 * i + 2])
        if min(numbers) == 1:
            return seen
        if before and min(numbers) >= before:
            raise ValueError("Лента перестала продвигаться к более ранним публикациям")
        before = min(numbers)


def public_buttons(block):
    return re.findall(r'<a [^>]*class="[^"]*tgme_widget_message_inline_button[^"]*"[^>]*>.*?</a>', block, re.S)


def weekly(root):
    audit = root / "Аудит перед единым проходом"
    initial = json.loads((audit / "Лента.json").read_text("utf8"))
    seen = public_feed()
    known = {int(n) for n in initial}
    previous = sorted(audit.glob("Сверка-*.json"))
    if previous:
        known.update(int(n) for n in json.loads(previous[-1].read_text("utf8"))["numbers"])
    missing = sorted(known - seen.keys())
    changed = reconcile(root, seen, cached=seen, quiet=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    report = {"observed_at": timestamp, "numbers": sorted(seen), "missing": missing, "changed": changed}
    (audit / f"Сверка-{timestamp}.json").write_text(json.dumps(report), "utf8")
    print("Сверено", len(seen), "Изменения", changed, "Вне выдачи", missing)
    return seen


def reconcile(root, numbers, *, cached=None, quiet=False):
    audit = root / "Аудит перед единым проходом"
    baseline = json.loads((audit / "Лента.json").read_text("utf8"))
    verified = root / "Согласованные правки"
    observations = audit / "Обновления"
    cached = {} if cached is None else cached
    changed = []
    for number in dict.fromkeys(numbers):
        if number not in cached:
            cached.update(page(number))
        block = cached.get(number, "")
        current = content(block)
        if current is None and not quiet:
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
        if old == current and public_buttons(previous) == public_buttons(block) and previous:
            if not quiet:
                print(number, "Совпадает")
            continue
        history.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        changed.append(number)
        fingerprint = json.dumps([current, public_buttons(block)], ensure_ascii=False)
        digest = hashlib.sha256(fingerprint.encode()).hexdigest()[:12]
        (history / f"{timestamp}-{digest}.html").write_text(block, "utf8")
        if quiet:
            continue
        print(number, "Новая копия" if old is None else "Изменение")
        if old is not None and current is not None:
            for op, a, b, c, d in SequenceMatcher(None, old, current, autojunk=False).get_opcodes():
                if op != "equal":
                    print(repr(old[a:b]), "→", repr(current[c:d]))

    return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Сверка публичных подписей Fitness_Talks")
    parser.add_argument("root", type=Path)
    parser.add_argument("numbers", type=int, nargs="*")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if args.all == bool(args.numbers):
        parser.error("Укажите номера постов или --all")
    if args.all:
        weekly(args.root)
    else:
        reconcile(args.root, args.numbers)
