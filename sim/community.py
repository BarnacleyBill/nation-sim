"""People acting for themselves and for each other.

  - Feuds: a second bitter quarrel between the same two people turns into a feud.
    Feuds can grow (blows exchanged, families taking sides) and can end: at a
    festival, through a friend's good offices, or when one of them dies or moves.
  - Collections: when a parent dies leaving a widow or widower with children and
    little money, the neighbors take up a collection.
  - Sharing: when a region goes hungry, households with full larders share grain.
  - Recurring characters: each week the people worth following are marked:
    the president and past presidents, champions, famous artists, organizers,
    critics, feuding pairs, the wealthiest and the oldest.

Gifts always come from what households can spare: nothing is taken from those
with little.
"""
from . import config as C
from . import stories
from .memory import remember
from .model import note
from .economy import food_need, food_stock, labor_rate


def _pair(a, b):
    lo, hi = sorted((a.id, b.id))
    return f"feud:{lo}-{hi}"


# ---------------------------------------------------------------- feuds
def quarrel(w, log, a, b, town, eid):
    """Called after a bitter quarrel at the tavern."""
    for x, y in ((a, b), (b, a)):
        remember(w, x, "quarrel", -0.7, f"the quarrel with {y.name} at the tavern in {town}", about=y.id,
                 weight=0.5, event=eid)
    key = _pair(a, b)
    st = stories.get(w, key)
    if st and st["status"] == "open":
        level = st["data"].get("level", 1) + 1
        if level >= 3 and not st["data"].get("blows"):
            fid = log.add(w.day, "feud_blows", f"The feud between {a.name} and {b.name} came to blows at the "
                          f"tavern in {town}.", region=a.region, importance=3, people=[a.id, b.id], cause=eid)
            for x in (a, b):
                x.reputation = max(0.0, x.reputation - 0.05)
                note(x, w.day, f"came to blows with {(b if x is a else a).name} in {town}")
            _take_sides(w, a, b)
            stories.update(w, key, f"came to blows in {town}", event=fid, level=level, blows=True)
        else:
            stories.update(w, key, f"quarrelled again in {town}", event=eid, level=level)
        return
    # a second quarrel between the same two makes a feud
    prior = sum(m.get("n", 1) for m in a.memories if m["k"] == "quarrel" and m["a"] == str(b.id))
    if prior >= 2:
        imp = 3 if (w.president in (a.id, b.id) or max(a.reputation, b.reputation) > 0.7) else 2
        fid = log.add(w.day, "feud_begun", f"The bad blood between {a.name} and {b.name} of {town} has become a "
                      "feud; the two can hardly pass in the street.", region=a.region, importance=imp,
                      people=[a.id, b.id], cause=eid)
        for x, y in ((a, b), (b, a)):
            note(x, w.day, f"fell into a feud with {y.name}")
        stories.open_story(w, key, "feud", f"the feud between {a.name} and {b.name}", region=a.region,
                           people=[a.id, b.id], event=fid, level=1)


def _take_sides(w, a, b):
    """Families and close friends side with their own."""
    for x, y in ((a, b), (b, a)):
        side = [w.people[m] for m in w.households[x.household].members if m != x.id]
        side += [w.people[int(f)] for f, v in x.friends.items() if v > 0.6 and int(f) in w.people][:4]
        for s in side:
            if s.id == y.id:
                continue
            s.friends[str(y.id)] = max(-1.0, s.friends.get(str(y.id), 0.0) - 0.2)


def make_peace_at_festival(w, log, regions):
    """Festivals soften old grudges: some feuds end there."""
    for st in stories.open_stories(w, "feud"):
        a, b = (w.people.get(i) for i in st["people"])
        if not a or not b:
            continue
        if a.region not in regions or b.region not in regions:
            continue
        warmth = (a.traits["warmth"] + b.traits["warmth"]) / 2
        if w.rng.random() < 0.15 + 0.3 * warmth:
            _end_feud(w, log, st, a, b, "made peace at the festival")


def weekly(w, log):
    for st in stories.open_stories(w, "feud"):
        a, b = (w.people.get(i) for i in st["people"])
        if not a or not b:
            gone = a or b
            stories.close(w, st["key"], "ended with a death" if gone else "ended")
            continue
        if a.region != b.region and w.day - st["updates"][-1][0] > 182:
            stories.close(w, st["key"], "faded with distance")
            continue
        # a friend of both may bring them round
        mutual = [w.people[int(f)] for f, v in a.friends.items()
                  if v > 0.5 and int(f) in w.people and b.friends.get(f, 0.0) > 0.5]
        if mutual and w.rng.random() < 0.02 * len(mutual):
            go_between = max(mutual, key=lambda p: p.traits["warmth"])
            _end_feud(w, log, st, a, b, f"made peace, with {go_between.name}'s help", go_between)
        elif w.day - st["updates"][-1][0] > 364:
            stories.close(w, st["key"], "cooled over the years")


def _end_feud(w, log, st, a, b, how, helper=None):
    for x, y in ((a, b), (b, a)):
        x.friends[str(y.id)] = max(x.friends.get(str(y.id), 0.0), 0.0)
        x.memories = [m for m in x.memories if not (m["k"] == "quarrel" and m["a"] == str(y.id))]
        note(x, w.day, f"{how.replace('made peace', 'made peace with ' + y.name, 1)}")
    if helper:
        for x in (a, b):
            remember(w, x, "peacemaker", 0.7, "making peace in the feud", about=helper.id, weight=0.5)
        helper.reputation = min(1.0, helper.reputation + 0.04)
        _tag(helper, "peacemaker", w.day)
    eid = log.add(w.day, "feud_ended", f"{a.name} and {b.name} have {how}, ending their feud.", region=a.region,
                  importance=2, people=[a.id, b.id] + ([helper.id] if helper else []))
    stories.close(w, st["key"], how, event=eid)


# ---------------------------------------------------------------- collections and sharing
def _givers(w, region, per_head=10.0, share=0.05):
    out = {}
    for h in w.households.values():
        if h.members and h.region == region:
            spare = h.coins - per_head * len(h.members)
            if spare > 0:
                out[h.id] = share * spare
    return out


def _organizer(w, region, givers, exclude=()):
    pool = [w.people[m] for hid in givers for m in w.households[hid].members
            if w.people[m].age(w.day) >= C.ADULT_AGE and m not in exclude]
    if not pool:
        return None
    return max(pool, key=lambda p: p.traits["warmth"] + 0.5 * p.traits["sociability"] + w.rng.random() * 0.3)


def after_death(w, log, dead_id, spouse, death_event):
    """A widow or widower left with children and little money: the neighbors take up a collection."""
    if spouse is None:
        return
    h = w.households.get(spouse.household)
    if not h:
        return
    kids = [m for m in h.members if m in w.people and w.people[m].age(w.day) < C.ADULT_AGE]
    if not kids or h.coins > 8 * len(h.members):
        return
    givers = _givers(w, h.region, share=0.02)
    givers.pop(h.id, None)
    total = sum(givers.values())
    cap = 30 * labor_rate(w)   # a season's help, not a fortune
    if total > cap:
        givers = {k: v * cap / total for k, v in givers.items()}
        total = cap
    if total < 3:
        return
    organizer = _organizer(w, h.region, givers, exclude=h.members)
    for hid, gift in givers.items():
        w.households[hid].coins -= gift
    h.coins += total
    town = w.regions[h.region].town
    dead = w.dead.get(dead_id, {})
    dname = f"{dead.get('given', '')} {dead.get('family', '')}".strip()
    eid = log.add(w.day, "collection", f"Neighbors in {town} gathered {total:.0f} coins for {spouse.name}, "
                  f"left with {len(kids)} {'child' if len(kids) == 1 else 'children'} after {dname} died"
                  + (f"; {organizer.name} went door to door." if organizer else "."), region=h.region,
                  importance=2, people=[spouse.id] + ([organizer.id] if organizer else []), coins=round(total, 1),
                  givers=len(givers), cause=death_event)
    if organizer:
        remember(w, spouse, "collection", 0.9, f"the collection taken up after {dname} died", about=organizer.id,
                 weight=0.8, event=eid)
        note(organizer, w.day, f"took up a collection for {spouse.name}")
        organizer.reputation = min(1.0, organizer.reputation + 0.04)
        _tag(organizer, "organizer", w.day)


def share_food(w, log, region, hunger_event):
    """Households with full larders share grain with the hungry of their region."""
    hungry_hh = [h for h in w.households.values() if h.members and h.region == region
                 and any(w.people[m].hunger >= 3 for m in h.members)]
    if not hungry_hh:
        return
    rich = []
    for h in w.households.values():
        if h.members and h.region == region and h not in hungry_hh:
            F = food_need(w, h)
            spare = h.inv.get("grain", 0.0) - 60 * F
            if spare > 0:
                rich.append((h, 0.15 * spare))
    total = sum(q for _, q in rich)
    if total < 5:
        return
    for h, q in rich:
        h.inv["grain"] -= q
    need = {h.id: food_need(w, h) * 14 for h in hungry_hh}
    want = sum(need.values())
    for h in hungry_hh:
        h.inv["grain"] = h.inv.get("grain", 0.0) + total * need[h.id] / want
    givers = {h.id: q for h, q in rich}
    organizer = _organizer(w, region, givers)
    town = w.regions[region].town
    eid = log.add(w.day, "food_shared", f"Families in {w.regions[region].name} with grain to spare shared "
                  f"{total:.0f} measures with {len(hungry_hh)} hungry households"
                  + (f", gathered by {organizer.name} of {town}." if organizer else "."), region=region,
                  importance=3, people=[organizer.id] if organizer else [], grain=round(total, 1),
                  households=len(hungry_hh), cause=hunger_event)
    stories.update(w, f"hunger:{region}", f"neighbors shared {total:.0f} measures of grain", event=eid)
    if organizer:
        for h in hungry_hh:
            for m in h.members:
                remember(w, w.people[m], "food_shared", 0.8, "grain shared by the neighbors when the larder was bare",
                         about=organizer.id, weight=0.6, event=eid)
        note(organizer, w.day, f"gathered grain for the hungry of {w.regions[region].name}")
        organizer.reputation = min(1.0, organizer.reputation + 0.03)
        _tag(organizer, "organizer", w.day)


# ---------------------------------------------------------------- recurring characters
def _tag(p, tag, day):
    p.tags[tag] = day


ROLE_WORDS = {
    "president": "the president", "former_president": "a former president", "champion": "a champion",
    "artist": "a well-known artist", "organizer": "known for organizing help for neighbors",
    "peacemaker": "known as a peacemaker", "critic": "an outspoken critic of the president",
    "feuding": "in a feud", "wealthy": "head of the wealthiest household", "eldest": "the eldest in the nation",
    "candidate": "standing for president",
}


def mark_characters(w):
    """Weekly: who is worth following, and why. Kept in w.characters as {id: [roles]}."""
    out = {}

    def add(pid, role):
        if pid in w.people:
            out.setdefault(pid, [])
            if role not in out[pid]:
                out[pid].append(role)

    if w.president:
        add(w.president, "president")
    for h in w.gov.get("history", []):
        if h["id"] != w.president:
            add(h["id"], "former_president")
    sp = w.sports or {}
    for sport, holder in (sp.get("national") or {}).items():
        if holder is not None:
            add(holder, f"champion:{sport}")
    for work in (w.arts or {}).get("works", {}).values():
        if work.get("famous"):
            add(work.get("artist"), "artist")
    for p in w.people.values():
        for tag in ("organizer", "peacemaker", "critic"):
            if w.day - p.tags.get(tag, -9999) < C.DAYS_PER_YEAR:
                add(p.id, tag)
    for st in stories.open_stories(w, "feud"):
        for pid in st["people"]:
            add(pid, "feuding")
    for c in w.gov.get("candidates", []):
        add(c["id"], "candidate")
    hhs = [h for h in w.households.values() if h.members]
    if hhs:
        rich = max(hhs, key=lambda h: h.coins)
        head = max((w.people[m] for m in rich.members), key=lambda p: p.age(w.day))
        add(head.id, "wealthy")
    if w.people:
        add(max(w.people.values(), key=lambda p: p.age(w.day)).id, "eldest")
    w.characters = {str(k): v for k, v in out.items()}


SPORT_WORDS = {"wrestling": "the wrestling champion", "footrace": "the footrace champion",
               "archery": "the archery champion"}


def describe(w, pid, skip=()):
    """'the wrestling champion and known for organizing help for neighbors', or ''."""
    roles = [r for r in w.characters.get(str(pid), []) if r not in skip]
    words = []
    for r in roles:
        if r.startswith("champion:"):
            words.append(SPORT_WORDS.get(r.split(":", 1)[1], "a champion"))
        elif r in ROLE_WORDS:
            words.append(ROLE_WORDS[r])
    if not words:
        return ""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
