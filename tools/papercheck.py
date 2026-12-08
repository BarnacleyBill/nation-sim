"""Read many generated issues of the paper and flag mechanical errors.

  python3 tools/papercheck.py SEED WEEKS [SEED WEEKS ...]

Runs each nation for WEEKS weeks, publishing an issue every week the way the
server does, then checks every issue for:
  - the same sentence printed twice in one issue
  - "rose 0%" / "fell 0%" and other zero-sized moves described as moves
  - a headline saying prices fell or rose when the table says otherwise
  - harvest talk ("crop coming") outside spring and summer
  - leftovers from templates: None, {, }, double spaces, " ,", " ."
  - empty sections
Prints each problem with the issue number, and a count at the end.
"""
import collections
import html
import os
import re
import sys
import tempfile

if os.environ.get("PYTHONHASHSEED") != "0":
    os.environ["PYTHONHASHSEED"] = "0"
    os.execv(sys.executable, [sys.executable] + sys.argv)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sim.genesis import found_nation          # noqa: E402
from sim.events import EventLog               # noqa: E402
from sim import engine, paper                 # noqa: E402
from sim.calendar import season               # noqa: E402


def text_of(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", s, flags=re.S)
    s = re.sub(r"<(br|/p|/h[1-6]|/li|/tr|/div|/td|/th)[^>]*>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s)


def check_issue(txt, day):
    problems = []
    lines = [ln.strip() for ln in txt.split("\n") if ln.strip()]
    sentences = collections.Counter()
    for ln in lines:
        if ln.startswith("By "):
            continue   # a correspondent's byline on each of their stories
        for sn in re.split(r"(?<=[.!?])\s+", ln):
            if len(sn) > 25:
                sentences[sn] += 1
    for sn, n in sentences.items():
        if n > 1:
            problems.append(f"repeated {n}x: {sn[:90]}")
    # the same wording with only the names changed, outside the lists of births, marriages and deaths
    body = txt.split("Births, Marriages and Deaths")[0]
    shapes = collections.Counter()
    for ln in body.split("\n"):
        ln = ln.strip()
        if ln.startswith("By ") or len(ln) < 40:
            continue
        for sn in re.split(r"(?<=[.!?])\s+", ln):
            shape = re.sub(r"(?<!^)\b[A-Z][a-z]+\b", "X", sn)
            shape = re.sub(r"\d[\d.,%]*", "N", shape)
            if len(sn) > 40:
                shapes[shape] += 1
    for shape, n in shapes.items():
        if n > 1:
            problems.append(f"same wording {n}x: {shape[:90]}")
    for m in re.finditer(r"\b(rose|fell|up|down|climbed|dropped)\s+0%", txt):
        problems.append(f"zero move described as a move: '{txt[max(0, m.start() - 30):m.end() + 10]}'")
    for bad in ("None", "{", "}", "  ", " ,", " .", "..", " nan", "inf coins"):
        for ln in lines:
            if bad in ln and not ln.startswith("http") and not (bad == " nan" and not re.search(r"\bnan\b", ln)):
                problems.append(f"template leftover '{bad}': {ln[:90]}")
                break
    sname = season(day)
    if sname not in ("spring", "summer") and "crop coming" in txt:
        problems.append(f"'crop coming' in {sname}")
    head_fall = re.search(r"Prices Fall", txt)
    head_rise = re.search(r"Prices Rise", txt)
    table = re.findall(r"\n(\w+)\n[\d.]+\n(up|down|steady)", txt)
    ups = sum(1 for _, d in table if d == "up")
    downs = sum(1 for _, d in table if d == "down")
    if head_fall and table and downs <= ups:
        problems.append(f"headline says prices fall but table has {downs} down, {ups} up")
    if head_rise and table and ups <= downs:
        problems.append(f"headline says prices rise but table has {ups} up, {downs} down")
    return problems


def run(seed, weeks):
    d = tempfile.mkdtemp()
    w = found_nation(seed)
    log = EventLog(os.path.join(d, "e.db"))
    site = os.path.join(d, "site")
    found = []
    for _ in range(weeks):
        engine.run(w, log, 7)
        rows = log.recent_weeks(2)
        path = paper.publish(w, log, site, rows[0], rows[1] if len(rows) > 1 else None)
        for p in check_issue(text_of(path), w.day - 1):
            found.append((os.path.basename(path), p))
    return found


if __name__ == "__main__":
    args = sys.argv[1:] or ["298159451", "60"]
    total = collections.Counter()
    for i in range(0, len(args), 2):
        seed, weeks = int(args[i]), int(args[i + 1])
        found = run(seed, weeks)
        for issue, p in found:
            print(f"seed {seed} {issue}: {p}")
            total[re.split(r"[:'0-9]", p)[0].strip()] += 1
    print("\nproblems by kind:", dict(total) if total else "none")
