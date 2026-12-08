"""Rest days, taverns, festivals and contests.

The last day of each week is a day off. People spend it in the way that
suits them: at the tavern, with family, practicing for the contests, or
making art (see arts.py).

Twice a year the president may pay for festivals: a harvest festival in
every region at the end of autumn, and a midwinter feast for the whole
nation. Festivals bring the contests: wrestling, footraces and archery.
"""
import math

from . import config as C
from .calendar import season, week_of_year
from .economy import drinks, labor_rate
from .model import note
from .memory import remember
from . import stories

SPORTS = {
    "wrestling": {"peak": 26, "width": 9, "max_age": 45, "name": "wrestling"},
    "footrace":  {"peak": 22, "width": 8, "max_age": 45, "name": "the footrace"},
    "archery":   {"peak": 34, "width": 14, "max_age": 60, "name": "archery"},
}
HARVEST_WEEK = 39     # last week of autumn
MIDWINTER_WEEK = 46   # the middle of winter


def ensure(w):
    sp = w.sports
    if not sp:
        sp.update({"regional": {s: {} for s in SPORTS}, "national": {s: None for s in SPORTS},
                   "titles": {}, "finals": {}})
    return sp


def rest_day(w, log):
    ensure(w)
    rng = w.rng
    day = w.day
    week = week_of_year(day)
    festival = None
    if week == HARVEST_WEEK:
        festival = "harvest"
    elif week == MIDWINTER_WEEK:
        festival = "midwinter"
    held = _festival(w, log, festival) if festival else set()
    if held:
        from . import community
        community.make_peace_at_festival(w, log, held)

    tavern_goers = {}
    for p in list(w.people.values()):
        age = p.age(day)
        if p.region in held:
            p.leisure = min(1.0, p.leisure + 0.45)
            continue
        if age < 6:
            continue
        t = p.traits
        options = {"family": 0.4 + t["warmth"]}
        if drinks(p, day):
            options["tavern"] = 0.3 + t["sociability"]
        if age >= C.ADULT_AGE and age < 55:
            options["practice"] = 0.1 + t["boldness"] * 0.7 + 0.3 * (_best_sport_skill(p) > 20)
        from . import arts
        if arts.wants_art(p, day):
            options["art"] = t["creativity"] * 1.3
        choice = max(options, key=lambda k: options[k] + rng.random() * 0.6)
        if choice == "tavern":
            tavern_goers.setdefault(p.region, []).append(p)
        elif choice == "family":
            p.leisure = min(1.0, p.leisure + 0.25)
        elif choice == "practice":
            sport = max(SPORTS, key=lambda s: p.skills.get(s, 0) + rng.random() * 15)
            p.skills[sport] = p.skills.get(sport, 0) + 1
            p.leisure = min(1.0, p.leisure + 0.25)
        elif choice == "art":
            from . import arts
            arts.work_on(w, log, p)
            p.leisure = min(1.0, p.leisure + 0.3)
    for region, goers in tavern_goers.items():
        _tavern(w, log, region, goers)


def daily(w):
    """Leisure fades through the working week."""
    for p in w.people.values():
        p.leisure = max(0.0, p.leisure - 0.025)


def _best_sport_skill(p):
    return max(p.skills.get(s, 0) for s in SPORTS)


# ---------------------------------------------------------------- taverns
def _tavern(w, log, region, goers):
    from .society import _meet
    rng = w.rng
    for p in goers:
        h = w.households[p.household]
        if h.inv.get("ale", 0.0) >= 1:
            h.inv["ale"] -= 1
            p.leisure = min(1.0, p.leisure + 0.4)
            drank = True
            if p.traits["sociability"] > 0.65 and h.inv.get("ale", 0.0) >= 1:
                h.inv["ale"] -= 1
                p.leisure = min(1.0, p.leisure + 0.1)
        else:
            p.leisure = min(1.0, p.leisure + 0.15)
            drank = False
        for _ in range(3):
            other = rng.choice(goers)
            if other.id == p.id:
                continue
            before = p.friends.get(str(other.id), 0.0)
            _meet(w, p, other)
            # opinions about the president rub off between friends
            if p.friends.get(str(other.id), 0.0) > 0.2:
                mid = (p.approval + other.approval) / 2
                p.approval += (mid - p.approval) * 0.05
                other.approval += (mid - other.approval) * 0.05
            # drink and old grudges make for quarrels
            chance = 0.12 if before <= -0.3 else 0.007
            if drank and before < 0.05 and rng.random() < chance:
                for x, y in ((p, other), (other, p)):
                    x.friends[str(y.id)] = max(-1.0, x.friends.get(str(y.id), 0.0) - 0.35)
                if p.friends[str(other.id)] <= -0.3:
                    imp = 2 if _notable(w, p) or _notable(w, other) else 1
                    eid = log.add(w.day, "tavern_quarrel", f"Words were exchanged at the tavern in "
                                  f"{w.regions[region].town} between {p.name} and {other.name}, and not kindly.",
                                  region=region, importance=imp, people=[p.id, other.id])
                    note(p, w.day, f"fell out with {other.name} at the tavern")
                    note(other, w.day, f"fell out with {p.name} at the tavern")
                    from . import community
                    community.quarrel(w, log, p, other, w.regions[region].town, eid)


def _notable(w, p):
    sp = ensure(w)
    return (p.id == w.president or p.reputation > 0.7 or str(p.id) in sp["titles"]
            or p.id in {s["id"] for s in (w.paper.get("staff") or {}).values()})


# ---------------------------------------------------------------- festivals
def _festival(w, log, kind):
    """Returns the set of regions holding a festival today.

    The president pays unless the treasury cannot cover it, or the president is
    tight-fisted enough to refuse. If the president will not pay, towns hold a
    smaller feast of their own, paid for by the households that can spare it.
    """
    pres = w.people.get(w.president)
    pop = len(w.people)
    cost = labor_rate(w) * (0.4 if kind == "harvest" else 0.6) * pop
    name = "harvest festival" if kind == "harvest" else "midwinter feast"
    reason = None
    if pres is None:
        reason = "no_president"
    elif w.treasury < cost * 1.3:
        reason = "treasury"
    else:
        t = pres.traits
        ratio = w.treasury / max(1.0, cost)
        refuse = max(0.02, 0.1 + 0.45 * t["greed"] - 0.3 * t["warmth"] - 0.1 * t["ambition"]
                     - 0.02 * min(ratio, 10))
        if any(pr["kind"] == "festival" for pr in w.gov.get("promises", [])):
            refuse *= 0.2   # it was a campaign promise
        if w.rng.random() < refuse:
            reason = "refused"
    if reason:
        treasury = round(w.treasury)
        if reason == "no_president":
            text = f"With no president to pay for it, there was no {name} from the government this year."
            hit = 0.0
        elif reason == "treasury":
            text = (f"There was no {name} from the government this year: the treasury held {treasury} coins, "
                    f"too little to spare the {cost:.0f} a festival costs.")
            hit = 0.02
        else:
            text = (f"President {pres.name} refused to pay for a {name} this year, though the treasury holds "
                    f"{treasury} coins and the festival would have cost {cost:.0f}.")
            hit = 0.12
        eid = log.add(w.day, "festival_skipped", text, importance=4 if reason == "refused" else 3,
                      people=[pres.id] if pres else [], cost=round(cost, 1), treasury=treasury, reason=reason,
                      kind=kind)
        before = sum(p.approval for p in w.people.values()) / max(1, len(w.people))
        for p in w.people.values():
            # the warm and sociable mind most of all
            p.approval = max(0.0, p.approval - hit * (0.6 + 0.4 * p.traits["sociability"]))
            if pres and reason == "refused":
                remember(w, p, "festival_refused", -0.9, f"the president refusing to pay for the {name}",
                         about=pres.id, weight=0.45 + 0.4 * p.traits["sociability"], event=eid)
            elif pres and reason == "treasury" and p.traits["sociability"] > 0.6:
                remember(w, p, "festival_unaffordable", -0.3, f"an empty treasury meaning no {name}",
                         about=pres.id, weight=0.2, event=eid)
        if reason == "refused":
            stories.open_story(w, f"festival:{w.day}", "festival_row", f"the cancelled {name}",
                               people=[pres.id], event=eid, approval_before=round(before, 3), festival=kind)
        return _village_feasts(w, log, kind, cost, cause=eid)
    w.treasury -= cost
    w.count("treasury_out", cost)
    from .government import _keep_promise
    _keep_promise(w, log, pres, "festival")
    for p in w.people.values():
        if p.traits["sociability"] > 0.55:
            remember(w, p, "festival", 0.6, f"the {name} the president paid for", about=pres.id,
                     weight=0.2 + 0.3 * p.traits["sociability"])
    # the feast itself: grain, meat and ale bought from the households with the most to spare
    from .economy import buy_from_households
    left = cost
    for good, per_head in (("grain", 1.0), ("meat", 0.3), ("ale", 0.5)):
        left -= buy_from_households(w, good, per_head * pop, left * 0.6)
    # the rest pays the people who cook, carry and play
    hhs = [h for h in w.households.values() if h.members]
    if left > 0 and hhs:
        for h in w.rng.sample(hhs, min(len(hhs), 25)):
            h.coins += left / min(len(hhs), 25)
    for p in w.people.values():
        p.approval = min(1.0, p.approval + 0.03)
    if kind == "harvest":
        log.add(w.day, "festival", f"Harvest festivals were held in every town, paid for by President {pres.name} "
                f"at a cost of {cost:.0f} coins.", importance=3, people=[pres.id], kind=kind, cost=round(cost, 1),
                treasury=round(w.treasury))
        for region in w.regions:
            _mingle(w, [p for p in w.people.values() if p.region == region])
            _contests(w, log, region, kind)
        _romance(w, log)
        return set(w.regions)
    capital = _capital(w)
    log.add(w.day, "festival", f"The midwinter feast was held in {w.regions[capital].town}, paid for by "
            f"President {pres.name} at a cost of {cost:.0f} coins. People came from every corner of "
            f"{w.nation_name}.", region=capital, importance=3, people=[pres.id], kind=kind, cost=round(cost, 1),
            treasury=round(w.treasury))
    _mingle(w, list(w.people.values()))
    _contests(w, log, None, kind)
    _romance(w, log)
    return set(w.regions)


def _capital(w):
    return max(w.regions, key=lambda r: sum(1 for p in w.people.values() if p.region == r))


def _village_feasts(w, log, kind, national_cost, cause=None):
    """Towns put on a feast themselves. Households give what they can spare: the better-off
    give more, the poor give nothing. Someone always steps up to organize it."""
    from .economy import buy_from_households
    regions = list(w.regions) if kind == "harvest" else [_capital(w)]
    held = set()
    for region in regions:
        people = [p for p in w.people.values() if p.region == region] if kind == "harvest" \
            else list(w.people.values())
        hhs = [h for h in w.households.values() if h.members and (kind != "harvest" or h.region == region)]
        if len(people) < 10 or not hhs:
            continue
        # gifts: a tenth of what each household holds beyond 10 coins a head
        gifts = {}
        for h in hhs:
            spare = h.coins - 10 * len(h.members)
            if spare > 0:
                gifts[h.id] = 0.1 * spare
        purse = sum(gifts.values())
        if purse < 0.05 * national_cost * len(people) / max(1, len(w.people)):
            continue   # too little to feast on
        for hid, gift in gifts.items():
            w.households[hid].coins -= gift
        givers = [w.households[hid] for hid in gifts]
        left = purse
        n = len(people)
        for good, per_head in (("grain", 0.5), ("meat", 0.15), ("ale", 0.3)):
            left -= buy_from_households(w, good, per_head * n, left * 0.6)
        if left > 0:   # what is left pays the cooks and players
            for h in w.rng.sample(hhs, min(len(hhs), 8)):
                h.coins += left / min(len(hhs), 8)
        giver_people = [w.people[m] for h in givers for m in h.members if w.people[m].age(w.day) >= 18]
        organizer = max(giver_people or people, key=lambda p: p.traits["sociability"] + p.traits["warmth"]
                        + p.traits["boldness"] * 0.5 + w.rng.random() * 0.3)
        place = w.regions[region].town
        feast = "harvest feast" if kind == "harvest" else "midwinter feast"
        note(organizer, w.day, f"organized the {feast} in {place} when the government would not pay")
        organizer.reputation = min(1.0, organizer.reputation + 0.05)
        eid = log.add(w.day, "village_feast", f"The people of {place} held their own {feast}, paid for by "
                      f"{len(givers)} households and organized by {organizer.name}.", region=region, importance=3,
                      people=[organizer.id], kind=kind, purse=round(purse, 1), givers=len(givers), cause=cause)
        for p in people:
            if p.id != organizer.id and p.age(w.day) >= C.ADULT_AGE:
                remember(w, p, "organized_feast", 0.7, f"organizing the {feast} in {place}", about=organizer.id,
                         weight=0.3, event=eid)
        stories.update(w, f"festival:{w.day}", f"{place} held its own feast, organized by {organizer.name}",
                       event=eid)
        _mingle(w, people)
        _contests(w, log, region if kind == "harvest" else None, kind)
        held.update(w.regions if kind != "harvest" else [region])
    if held:
        _romance(w, log)
    return held


def _romance(w, log):
    """Festivals are where many couples come together."""
    from .society import courtship
    for _ in range(3):
        courtship(w, log)


def _mingle(w, crowd):
    from .society import _meet
    rng = w.rng
    crowd = [p for p in crowd if p.age(w.day) >= 6]
    if len(crowd) < 2:
        return
    for p in crowd:
        for _ in range(4):
            q = rng.choice(crowd)
            if q.id != p.id:
                _meet(w, p, q)


# ---------------------------------------------------------------- contests
def ability(w, p, sport):
    spec = SPORTS[sport]
    age = p.age(w.day)
    age_f = math.exp(-((age - spec["peak"]) / spec["width"]) ** 2)
    t = p.traits
    if sport == "wrestling":
        base = 0.55 + 0.3 * t["boldness"] + 0.15 * t["diligence"]
    elif sport == "footrace":
        base = 0.6 + 0.25 * t["diligence"] + 0.15 * t["boldness"]
    else:
        base = 0.5 + 0.35 * t["diligence"] + 0.15 * (1 - t["boldness"])
    practice = min(0.35, p.skills.get(sport, 0) / 120)
    return age_f * base + practice + w.rng.gauss(0, 0.12)


def _contests(w, log, region, kind):
    sp = ensure(w)
    rng = w.rng
    for sport, spec in SPORTS.items():
        if region:
            pool = [p for p in w.people.values() if p.region == region
                    and C.ADULT_AGE <= p.age(w.day) <= spec["max_age"]]
            pool.sort(key=lambda p: p.traits["boldness"] + p.traits["ambition"] * 0.5
                      + p.skills.get(sport, 0) / 40 + rng.random() * 0.5, reverse=True)
            entrants = pool[:8]
        else:
            ids = {pid for pid in sp["regional"][sport].values()}
            entrants = [w.people[i] for i in ids if i in w.people
                        and w.people[i].age(w.day) <= spec["max_age"]]
            if len(entrants) < 2:
                continue
        if len(entrants) < 2:
            continue
        scores = sorted(((ability(w, p, sport), p) for p in entrants), key=lambda x: -x[0])
        winner, runner = scores[0][1], scores[1][1]
        where = w.regions[region].name if region else "the nation"
        if region:
            prev = sp["regional"][sport].get(region)
            sp["regional"][sport][region] = winner.id
        else:
            prev = sp["national"].get(sport)
            sp["national"][sport] = winner.id
        defended = prev == winner.id
        dethroned = prev is not None and prev != winner.id and prev in (runner.id,)
        key = "-".join(str(x) for x in sorted((winner.id, runner.id))) + ":" + sport
        sp["finals"][key] = sp["finals"].get(key, 0) + 1
        rivalry = sp["finals"][key] >= 2
        sp["titles"][str(winner.id)] = sp["titles"].get(str(winner.id), 0) + 1
        winner.reputation = min(1.0, winner.reputation + (0.08 if region else 0.15))
        title = f"{'national' if not region else w.regions[region].name} {spec['name'].replace('the ', '')} champion"
        note(winner, w.day, f"won {spec['name']} at the {'midwinter feast' if not region else 'harvest festival'}"
             + (" and the national title" if not region else ""))
        bits = []
        if defended:
            bits.append("keeping the title")
        elif dethroned:
            bits.append("taking the title from the old champion")
        if rivalry:
            bits.append(f"the {sp['finals'][key]}{_th(sp['finals'][key])} time these two have met in a final")
        extra = (" (" + "; ".join(bits) + ")") if bits else ""
        sport_name = spec["name"].replace("the ", "")
        if region:
            text = (f"{winner.name}, {int(winner.age(w.day))}, of {w.regions[winner.region].town}, took the "
                    f"{sport_name} title in {where}, beating {runner.name} in the final{extra}.")
        else:
            text = (f"{winner.name}, {int(winner.age(w.day))}, of {w.regions[winner.region].town}, is the national "
                    f"{sport_name} champion, beating {runner.name} in the final{extra}.")
        log.add(w.day, "contest", text,
                region=region or winner.region, importance=3 if not region else 2,
                people=[winner.id, runner.id], sport=sport, national=not region,
                defended=defended, rivalry=rivalry, entrants=len(entrants))


def _th(n):
    return "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def champions(w):
    sp = ensure(w)
    out = {}
    for sport in SPORTS:
        nat = sp["national"].get(sport)
        out[sport] = {"national": _pname(w, nat),
                      "regional": {w.regions[r].name: _pname(w, pid) for r, pid in sp["regional"][sport].items()}}
    return out


def _pname(w, pid):
    if pid is None:
        return None
    p = w.people.get(pid)
    if p:
        return p.name
    d = w.dead.get(pid)
    return f"{d['given']} {d['family']} (late)" if d else None
