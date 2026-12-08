"""The newsroom: turning the simulation's record into reporting.

Uses what the simulation now keeps: why decisions were made, what people
remember, which events caused which, and the ongoing stories. From these it
writes follow-ups, quotes that come from a citizen's actual memories, letters
about real grievances, and descriptions of the people worth following.

The paper remembers what it has covered (st["followed"]) so it can say "as
reported" and avoid printing the same news twice.
"""
from . import config as C
from . import memory, stories as S
from .community import describe
from .paper import esc, person_name, town, rname


# ---------------------------------------------------------------- people and quotes
def who(w, p, skip=()):
    """'Mear Reda, a farmer of Vaeye' or 'Chi Pifa, the wrestling champion, of Zaeze'."""
    if p is None:
        return ""
    desc = describe(w, p.id, skip=skip)
    if desc:
        return f"{esc(p.name)}, {esc(desc)}, of {esc(town(w, p.region))}"
    return f"{esc(p.name)}, a {esc(p.job or 'retired person')} of {esc(town(w, p.region))}"


def _voice(text):
    """Memory text is written about the person ('in their region'); in a quote they speak for themselves."""
    return (text.replace("their region", "our region").replace("the family", "my family")
            .replace("the household", "our household").replace("their own", "their own"))


NEG = ["I haven't forgotten {t}.", "Ask anyone here about {t}.", "What sticks with me is {t}.",
       "I won't be told to forget {t}."]
POS = ["I remember {t}, and I'm grateful for it.", "Say what you like, there was {t}.",
       "{T}. That counts for something with me."]


def memory_quote(w, wr, region=None, about=None, sign=None, kinds=None, exclude=()):
    """A quote from someone whose strongest relevant memory says what they feel. '' if nobody fits."""
    about = w.president if about is None else about
    if about is None:
        return ""
    pool = [p for p in w.people.values() if p.age(w.day) >= C.ADULT_AGE and p.id not in exclude
            and p.id != about and (region is None or p.region == region)]
    wr.rng.shuffle(pool)
    for p in pool[:200]:
        m = memory.strongest(w, p, about=about, sign=sign, kinds=kinds)
        if m and memory.strength(w, m) >= 0.12:
            t = esc(_voice(m["t"]))
            line = wr.pick(NEG if m["f"] < 0 else POS).format(t=t, T=t[:1].upper() + t[1:])
            return _said(line, who(w, p))
    return ""


def _said(line, speaker):
    if line.endswith("."):
        line = line[:-1] + ","
    return f'"{line}" said {speaker}.'


def grievance_line(w, pres):
    """'The commonest complaints: how heavy the taxes are (123 people), the tax rise (80).'"""
    if not pres:
        return ""
    t = memory.tally(w, memory.adults(w), about=pres.id, sign=-1)
    top = sorted(t.items(), key=lambda kv: -kv[1][0])[:3]
    if not top:
        return ""
    parts = [f"{esc(m['t'])} ({n} people)" for k, (n, m) in top]
    return "Asked what they hold against the president, people most often name " + _join(parts) + "."


def gratitude_line(w, pres):
    if not pres:
        return ""
    t = memory.tally(w, memory.adults(w), about=pres.id, sign=1)
    top = sorted(t.items(), key=lambda kv: -kv[1][0])[:2]
    if not top:
        return ""
    parts = [f"{esc(_voice(m['t']))} ({n})" for k, (n, m) in top]
    return "Those who speak well of the president point to " + _join(parts) + "."


def _join(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def because(why):
    return f", because {esc(why)}" if why else ""


# ---------------------------------------------------------------- letters from memory
def memory_letters(w, p, pres):
    """Letters a citizen could write from what they remember."""
    out = []
    if not pres:
        return out
    m = memory.strongest(w, p, about=pres.id)
    if m and memory.strength(w, m) >= 0.15:
        t = esc(_voice(m["t"]))
        if m["f"] < 0:
            out.append(("grievance", f"Sir, I have not forgotten {t}, and I doubt I am the only one in "
                        f"{esc(town(w, p.region))}. I hope President {esc(pres.name)} has not forgotten it either."))
        else:
            out.append(("thanks", f"Sir, amid the usual grumbling, let me recall {t}. Credit where it is "
                        f"due to President {esc(pres.name)}."))
    # gratitude to a neighbor
    for mm in p.memories:
        if mm["k"] in ("collection", "food_shared", "organized_feast", "peacemaker") and mm["f"] > 0:
            helper = w.people.get(int(mm["a"]))
            if helper and memory.strength(w, mm) >= 0.2:
                out.append(("neighbor", f"Sir, I want it known how much I owe {esc(helper.name)} of "
                            f"{esc(town(w, helper.region))} for {esc(_voice(mm['t']))}. There are good people "
                            "in this nation."))
                break
    return out


# ---------------------------------------------------------------- follow-ups from ongoing stories
def followups(w, st, events, wr):
    """Stories that follow up on things already reported."""
    out = []
    followed = st.setdefault("followed", {})
    issue = st["issue"]
    week_start = w.day - 7
    late = []

    for s in list(w.stories.values()):
        key, kind = s["key"], s["kind"]
        last = followed.get(key)
        ended_now = s["status"] == "closed" and s["ended"] is not None and s["ended"] >= week_start
        began_now = s["began"] >= week_start
        if kind == "works":
            if s["data"].get("work") == "house":
                continue   # public houses are reported in the government round-up
            if ended_now and last is not None:
                out.append(_works_done(w, s))
            elif s["status"] == "open" and not began_now and (s["data"].get("late") and
                                                              (last is None or issue - last >= 6)):
                late.append(s)
            else:
                if began_now:
                    followed[key] = issue
                continue
        elif kind == "feud":
            if began_now:
                out.append(_feud_begun(w, wr, s))
            elif ended_now:
                out.append(_feud_ended(w, s))
            elif s["updates"] and s["updates"][-1][0] >= week_start and s["data"].get("blows"):
                out.append(_feud_blows(w, s))
            else:
                continue
        elif kind == "festival_row" and ended_now:
            out.append(_festival_after(w, wr, s))
        elif kind == "hunger" and ended_now and s["data"].get("peak", 0) >= 10:
            out.append(_hunger_eased(w, s))
        else:
            continue
        followed[key] = issue
    if late:
        out.append(_works_late(w, late))
    # forget stories long gone
    for k in [k for k in followed if k not in w.stories]:
        del followed[k]
    return [x for x in out if x]


def _weeks(a, b):
    n = max(1, round((b - a) / 7))
    return f"{n} week{'s' if n != 1 else ''}"


def _works_done(w, s):
    began = s["began"]
    planned = C.FACILITIES.get(s["data"].get("work"), {}).get("weeks")
    took = _weeks(began, s["ended"])
    region = rname(w, s["region"]) if s["region"] else ""
    what = esc(s["title"])
    para = f"{what[:1].upper() + what[1:]} for {esc(region)}, ordered {took} ago at a cost of " \
           f"{s['data'].get('cost', 0):.0f} coins, is {esc(s['outcome'])}."
    if planned:
        weeks_taken = max(1, round((s["ended"] - began) / 7))
        if weeks_taken > planned + 1:
            para += f" It was meant to take {planned} weeks."
        elif weeks_taken <= planned:
            para += " It was finished on time."
    return {"section": "government", "score": 38, "beat": "politics",
            "headline": f"Finished: {s['title'].replace('a ', '', 1).title()} in {region}", "paras": [para]}


def _works_late(w, late):
    paras = []
    for s in late:
        region = rname(w, s["region"]) if s["region"] else ""
        pct = s["data"].get("progress", 0.0)
        planned = C.FACILITIES.get(s["data"].get("work"), {}).get("weeks", 0)
        last = s["updates"][-1][2] if s["updates"] else ""
        held = ("the money has run out and work waits on the treasury" if "stopped" in last
                else "the holdup is stone and timber, and hands to lay them")
        weeks = max(1, round((w.day - s["began"]) / 7))
        paras.append(f"{esc(s['title'][:1].upper() + s['title'][1:])} in {esc(region)}: {weeks} weeks in, against "
                     f"the {planned} planned, and about {pct:.0%} done; {held}.")
    head = (f"Slow Going on the {late[0]['title'].replace('a ', '', 1).replace('new ', '').title()}"
            if len(late) == 1 else "Public Works Running Late")
    return {"section": "government", "score": 30, "beat": "politics", "headline": head, "paras": paras}


def _feud_begun(w, wr, s):
    a, b = (w.people.get(i) for i in s["people"])
    if not a or not b:
        return None
    paras = [f"{who(w, a, skip=('feuding',))}, and {who(w, b, skip=('feuding',))} are no longer on speaking terms. It began with hard words at the "
             "tavern, and the second quarrel was worse than the first."]
    q = ""
    for x, y in ((a, b), (b, a)):
        m = memory.strongest(w, x, about=y.id, sign=-1)
        if m:
            q = _said(wr.pick([f"I haven't forgotten {esc(_voice(m['t']))}.", "There's nothing more to say to that one.",
                               "Ask them, not me."]), esc(x.name))
            break
    if q:
        paras.append(q)
    return {"section": "people", "score": 34, "beat": "people", "headline": "A Feud in " + esc(town(w, a.region)),
            "paras": paras}


def _feud_blows(w, s):
    a, b = (w.people.get(i) for i in s["people"])
    if not a or not b:
        return None
    return {"section": "people", "score": 40, "beat": "people", "headline": "Feud Comes to Blows",
            "paras": [f"The feud between {esc(a.name)} and {esc(b.name)}, first reported in this paper, came to "
                      f"blows this week in {esc(town(w, a.region))}. Their families are taking sides."]}


def _feud_ended(w, s):
    names = [person_name(w, i) for i in s["people"]]
    how = s["outcome"] or "ended"
    how = f"they have {how}" if how.startswith("made peace") else f"it has {how}"
    return {"section": "people", "score": 30, "beat": "people", "headline": "A Feud Ends",
            "paras": [f"The feud between {esc(names[0])} and {esc(names[1])}, reported in these pages "
                      f"{_weeks(s['began'], s['ended'])} ago, is over: {esc(how)}."]}


def _festival_after(w, wr, s):
    before = s["data"].get("approval_before")
    after = s["data"].get("approval_after")
    pres = w.people.get(w.president)
    festival = "harvest festival" if s["data"].get("festival") == "harvest" else "midwinter feast"
    paras = [f"A month after the president refused to pay for the {festival}, the grumbling has not stopped."]
    if before is not None and after is not None:
        change = (after - before) * 100
        if change <= -3:
            paras.append(f"Approval of the president has fallen {abs(change):.0f} points since.")
        elif change >= 3:
            paras.append(f"Even so, approval of the president is {change:.0f} points higher than it was.")
        else:
            paras.append("Approval of the president has hardly moved since.")
    if pres:
        q = memory_quote(w, wr, about=pres.id, kinds=["festival_refused"])
        if q:
            paras.append(q)
    feasts = [u for u in s["updates"] if "held its own feast" in u[2]]
    if feasts:
        paras.append(f"{len(feasts)} {'town' if len(feasts) == 1 else 'towns'} held a feast of their own.")
    return {"section": "government", "score": 42, "beat": "politics", "headline": "The Festival, a Month On",
            "paras": paras}


def _hunger_eased(w, s):
    region = rname(w, s["region"])
    shared = [u for u in s["updates"] if "shared" in u[2]]
    paras = [f"The hunger in {esc(region)} has eased after {_weeks(s['began'], s['ended'])}. At its worst, "
             f"{s['data'].get('peak', 0)} people were going without enough to eat."]
    if shared:
        paras.append("Neighbors with grain to spare shared it " + ("once" if len(shared) == 1 else
                                                                  f"{len(shared)} times") + " while it lasted.")
    return {"section": "land", "score": 45, "beat": "land", "headline": f"Hunger Eases in {region}", "paras": paras}
