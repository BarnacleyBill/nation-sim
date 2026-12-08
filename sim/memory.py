"""What people remember, and why they feel the way they do.

Each person keeps a handful of memories: things that touched them for good or
ill, with what or whom they are about, how strongly they felt, and the event
behind them. Small things fade within a season; big ones last about a year.

Memories are the record behind opinions. When the government does something
that moves someone's opinion of the president, it goes through remember(), which
both changes the opinion (as before) and keeps the reason. Letters, quotes,
petitions and campaign platforms draw on these reasons.

A memory is a small dict:
  d  day it happened          k  kind (a short code, e.g. "festival_refused")
  a  about: "president" or a person id (as a string)
  f  feeling, -1 to 1         w  weight, 0 to 1 (how much it mattered)
  t  a few words, written so they finish "remembers ..." or "is grateful for ..."
  e  the event id behind it, if any     n  times it has happened (for repeats)
"""
from . import config as C

MAX_MEMORIES = 8
SHORT_HALF_LIFE = 60     # days, for memories of weight under 0.5
LONG_HALF_LIFE = 240     # days, for weightier ones


def strength(w, m):
    half = LONG_HALF_LIFE if m["w"] >= 0.5 else SHORT_HALF_LIFE
    return m["w"] * 0.5 ** ((w.day - m["d"]) / half)


def remember(w, p, kind, feeling, text, about="president", weight=0.3, event=None, effect=0.0):
    """Give p a memory. `effect` is how much it moves their opinion of the president this
    week (the same nudges the government always gave; now they come with a reason)."""
    if effect:
        p.gov_effect += effect
    about = str(about)
    for m in p.memories:
        # the same kind of thing again soon after: it deepens the old memory
        if m["k"] == kind and m["a"] == about and w.day - m["d"] <= 120:
            m["n"] = m.get("n", 1) + 1
            m["w"] = min(1.0, max(m["w"], weight) + 0.1)
            m["d"] = w.day
            if event is not None:
                m["e"] = event
            return m
    m = {"d": w.day, "k": kind, "a": about, "f": round(feeling, 2), "w": round(min(1.0, weight), 2),
         "t": text, "e": event, "n": 1}
    p.memories.append(m)
    if len(p.memories) > MAX_MEMORIES:
        p.memories.sort(key=lambda x: strength(w, x))
        del p.memories[0]
    return m


def strongest(w, p, about=None, sign=None, kinds=None):
    """The memory weighing most on p right now, optionally only about someone, only good
    (sign=1) or bad (sign=-1), or only of some kinds."""
    best, best_s = None, 0.05
    for m in p.memories:
        if about is not None and m["a"] != str(about):
            continue
        if sign is not None and (m["f"] > 0) != (sign > 0):
            continue
        if kinds is not None and m["k"] not in kinds:
            continue
        s = strength(w, m) * abs(m["f"])
        if s > best_s:
            best, best_s = m, s
    return best


def tally(w, people, about="president", sign=-1, min_strength=0.1):
    """How many of these people hold each kind of memory about someone, strongly enough
    to matter: {kind: [count, example memory]}. Used for grievances and gratitude."""
    out = {}
    for p in people:
        seen = set()
        for m in p.memories:
            if m["a"] != str(about) or (m["f"] > 0) != (sign > 0) or m["k"] in seen:
                continue
            if strength(w, m) * abs(m["f"]) < min_strength:
                continue
            seen.add(m["k"])
            entry = out.setdefault(m["k"], [0, m])
            entry[0] += 1
    return out


def tidy(w):
    """Weekly: forget what has faded to nothing, and the dead's memories go with them."""
    for p in w.people.values():
        if p.memories:
            p.memories = [m for m in p.memories if strength(w, m) >= 0.03]


def adults(w):
    return [p for p in w.people.values() if p.age(w.day) >= C.ADULT_AGE]
