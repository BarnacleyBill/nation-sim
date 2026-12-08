"""Public works done by real hands with real stone and timber, and the mending of them.

People whose goods are not selling have slack days. Those days go first to any
public work being built in their region (paid a day's wage from the work's purse),
and to mending worn works (unpaid, as a village duty; the treasury pays for the
stone and timber). Stone and timber are ordered at market like anyone else's
purchases, so the demand shows in prices and draws people into quarrying and
woodcutting. Finished wells, granaries, mills and roads wear out over about two
years. A work left fully worn falls into disrepair and stops helping until mended.
"""
import math

from . import config as C
from .economy import workers_of, slack_today, producer_counts, labor_rate, labor_mult, is_rest_day
from . import stories

MATERIALS = ("stone", "timber")


# ---------------------------------------------------------------- ordering stone and timber
def ordered(w, good):
    """How much of a good the public works want to buy today, within what they can pay."""
    price = w.prices[good]
    total = 0.0
    for o in getattr(w, "works_orders", []):
        if o["good"] == good:
            o["qty"] = min(o["qty"], max(0.0, _funds(w, o)) / price)
            total += o["qty"]
    return total


def deliver(w, good, got, price):
    """Share out what the market sold to the works, and pay for it."""
    orders = [o for o in getattr(w, "works_orders", []) if o["good"] == good and o["qty"] > 0]
    want = sum(o["qty"] for o in orders)
    if want <= 0 or got <= 0:
        return
    for o in orders:
        q = got * o["qty"] / want
        f = w.facilities.get(o["fid"])
        if f is None:
            continue
        cost = q * price
        if o["payer"] == "purse":
            f["purse"] = f.get("purse", 0.0) - cost
            f[good] = f.get(good, 0.0) + q
        else:
            w.treasury -= cost
            w.count("treasury_out", cost)
            f["m" + good] = f.get("m" + good, 0.0) + q


def _funds(w, o):
    f = w.facilities.get(o["fid"])
    if f is None:
        return 0.0
    if o["payer"] == "purse":
        return o["budget"]
    return min(o["budget"], w.treasury)


# ---------------------------------------------------------------- the day's work
def daily(w, log):
    w.on_works = set()
    w.works_orders = []
    for f in w.facilities.values():
        if f["kind"] in C.WEARS and f["status"] in ("done", "disrepair"):
            _wear(w, log, f)
    if is_rest_day(w.day):
        return
    crews = None
    for fid, f in list(w.facilities.items()):
        if f["status"] == "building":
            if crews is None:
                crews = _hands(w)
            _build_day(w, log, fid, f, crews)
        elif f["kind"] in C.WEARS and f["status"] in ("done", "disrepair") and f.get("mending"):
            if crews is None:
                crews = _hands(w)
            _mend_day(w, log, fid, f, crews)


def _hands(w):
    """Workers in each region: those with nothing worth doing today, and others who can be spared."""
    producers = producer_counts(w)
    idle, others = {}, {}
    for hh in w.households.values():
        if not hh.members:
            continue
        for p in workers_of(w, hh):
            if p.job == "builder":
                others.setdefault(hh.region, []).append(p)
            elif slack_today(w, hh, p, producers):
                idle.setdefault(hh.region, []).append(p)
            elif p.job not in ("farmer", "fisher", "herder"):
                others.setdefault(hh.region, []).append(p)
    for lst in list(idle.values()) + list(others.values()):
        w.rng.shuffle(lst)
    return {"idle": idle, "others": others}


def _take(w, crews, region, n, include_others):
    out = []
    for pool in ("idle", "others") if include_others else ("idle",):
        lst = crews[pool].get(region, [])
        while lst and len(out) < n:
            p = lst.pop()
            if p.id not in w.on_works:
                out.append(p)
    for p in out:
        w.on_works.add(p.id)
    return out


def _labor(w, p):
    return C.WORK_BOOST * labor_mult(p, w.day) * (1.2 if p.job == "builder" else 1.0)


def _build_day(w, log, fid, f, crews):
    spec = C.FACILITIES[f["kind"]]
    wage = labor_rate(w)
    need_labor = spec["labor_days"]
    done = f.get("labor_done", 0.0)
    mat = min([f.get(g, 0.0) / spec[g] for g in MATERIALS if spec.get(g, 0) > 0] or [1.0])
    allowed = need_labor * min(1.0, mat + 1e-9)
    purse = f.get("purse", 0.0)
    if done < allowed - 1e-6:
        days_left = max(1.0, (f["weeks"] * 7 - (w.day - f["started"])) * 6 / 7)
        n = math.ceil((need_labor - done) / days_left / C.WORK_BOOST)
        n = min(C.WORKS_CREW, max(1, n), int(purse // max(0.01, wage)),
                math.ceil((allowed - done) / C.WORK_BOOST))
        crew = _take(w, crews, f["region"], n, include_others=True) if n > 0 else []
        for p in crew:
            w.households[p.household].coins += wage
            purse -= wage
            done += _labor(w, p)
            p.skills["builder"] = p.skills.get("builder", 0) + 1
        w.count("works_days", len(crew))
    f["purse"] = purse
    f["labor_done"] = min(need_labor, done)
    if f["labor_done"] >= need_labor - 1e-6 and mat >= 1 - 1e-6:
        from .government import _finish_facility
        if f["purse"] > 0:
            w.treasury += f["purse"]   # what was left over goes back
            f["purse"] = 0.0
        _finish_facility(w, log, fid, f)
        return
    # order the stone and timber still missing, keeping back wages for the work they already allow
    reserve = max(0.0, allowed - f["labor_done"]) / C.WORK_BOOST * wage
    budget = max(0.0, purse - reserve)
    wants = {g: spec.get(g, 0) - f.get(g, 0.0) for g in MATERIALS}
    cost = sum(max(0.0, q) * w.prices[g] for g, q in wants.items())
    for g, q in wants.items():
        if q > 1e-6 and budget > 0:
            share = budget * (q * w.prices[g] / cost) if cost > 0 else budget
            w.works_orders.append({"fid": fid, "good": g, "qty": q, "budget": share, "payer": "purse"})


def _wear(w, log, f):
    f["wear"] = min(1.0, f.get("wear", 0.0) + C.WEAR_PER_DAY)
    region = w.regions[f["region"]]
    name = C.FACILITIES[f["kind"]]["name"]
    key = f"mend:{f.get('event', f['region'] + f['kind'])}"
    if f["wear"] >= C.MEND_AT and not f.get("mending"):
        f["mending"] = True
        eid = log.add(w.day, "works_mending", f"People in {region.name} have begun mending {_the(name)} on their "
                      "slack days.", region=f["region"], importance=2, kind=f["kind"])
        stories.open_story(w, key, "mending", f"mending {_the(name)} in {region.name}", region=f["region"],
                           event=eid, work=f["kind"])
    if f["wear"] >= 1.0 and f["status"] == "done":
        f["status"] = "disrepair"
        eid = log.add(w.day, "works_disrepair", f"{_the(name).capitalize()} in {region.name} has fallen into "
                      "disrepair and is no longer much use.", region=f["region"], importance=3, kind=f["kind"])
        stories.update(w, key, "fell into disrepair", event=eid)


def _mend_day(w, log, fid, f, crews):
    spec = C.FACILITIES[f["kind"]]
    mend_labor = max(1.0, C.MEND_SHARE * spec["labor_days"])
    per_wear = {g: C.MEND_SHARE * spec.get(g, 0) for g in MATERIALS}
    # mending can only go as far as the stone and timber on site allow
    can_fix = min([f.get("m" + g, 0.0) / per_wear[g] for g in MATERIALS if per_wear[g] > 0] or [f["wear"]])
    can_fix = min(can_fix, f["wear"])
    if can_fix > 1e-6:
        crew_size = min(C.MEND_CREW, math.ceil(can_fix * mend_labor / C.WORK_BOOST))
        crew = _take(w, crews, f["region"], crew_size, include_others=False)
        if crew:
            fixed = min(can_fix, sum(_labor(w, p) for p in crew) / mend_labor)
            for g in MATERIALS:
                f["m" + g] = max(0.0, f.get("m" + g, 0.0) - per_wear[g] * fixed)
            f["wear"] = max(0.0, f["wear"] - fixed)
            w.count("mend_days", len(crew))
            region = w.regions[f["region"]]
            name = C.FACILITIES[f["kind"]]["name"]
            key = f"mend:{f.get('event', f['region'] + f['kind'])}"
            if f["status"] == "disrepair" and f["wear"] < C.MEND_AT:
                f["status"] = "done"
                eid = log.add(w.day, "works_restored", f"{_the(name).capitalize()} in {region.name} is in use again "
                              "after mending.", region=f["region"], importance=2, kind=f["kind"])
                stories.update(w, key, "in use again", event=eid)
            if f["wear"] <= 0.02:
                f["mending"] = False
                eid = log.add(w.day, "works_mended", f"People in {region.name} have finished mending {_the(name)}.",
                              region=f["region"], importance=2, kind=f["kind"])
                stories.close(w, key, "mended", event=eid)
                return
    # the treasury orders what the rest of the mending needs, a little at a time
    for g in MATERIALS:
        q = per_wear[g] * max(0.0, f["wear"] - 0.02) - f.get("m" + g, 0.0)
        if q > 1e-6:
            w.works_orders.append({"fid": fid, "good": g, "qty": q, "budget": 0.05 * max(0.0, w.treasury),
                                   "payer": "treasury"})


def _the(name):
    """'a grain mill' -> 'the grain mill'."""
    for art in ("a ", "an "):
        if name.startswith(art):
            return "the " + name[len(art):]
    return name
