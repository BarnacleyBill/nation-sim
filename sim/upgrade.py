"""Bring an older saved nation up to date with newer rules."""
import random
from . import config as C
from .model import note


def ensure_current(w):
    for g in C.GOODS:
        w.prices.setdefault(g, C.START_PRICES[g])
        w.avg_prices.setdefault(g, C.START_PRICES[g])
        w.week_start_prices.setdefault(g, w.prices[g])
    for h in w.households.values():
        for g in C.GOODS:
            h.inv.setdefault(g, 0.0)
    for f in w.facilities.values():
        # works begun before stone, timber and real labor were needed: count what was paid as done
        if f["status"] == "building" and "labor_done" not in f:
            spec = C.FACILITIES[f["kind"]]
            share = f.get("weeks_done", 0) / max(1, f["weeks"])
            f["labor_done"] = spec["labor_days"] * share
            for g in ("stone", "timber"):
                f[g] = spec.get(g, 0) * share
            f["purse"] = 0.0
    for p in w.people.values():
        # filled from the person's own id, not the world's dice, so that how often the
        # nation is advanced never changes what happens in it
        prng = random.Random(p.id * 7919 + 17)
        if "creativity" not in p.traits:
            p.traits["creativity"] = round(min(1.0, max(0.0, prng.gauss(0.5, 0.18))), 2)
        for j in C.JOBS:
            if j not in p.job_pref:
                p.job_pref[j] = round(prng.uniform(0.85, 1.15), 2)
        p.needs.setdefault("leisure", 0.5)
        if not p.life:
            note(p, p.birth_day, f"born in {w.regions[p.region].town}")
