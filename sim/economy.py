"""Work, trade and eating.

Each day: people work and produce goods into their household's stores,
households trade at the nation's market, then everyone eats. Coins only
change hands, never appear or vanish, so the money supply stays fixed
until the government starts minting.
"""
import math

from . import config as C
from . import inventions
from .calendar import season

OUTDOOR = {"farmer", "fisher", "herder", "woodcutter", "quarrier", "builder"}


# ---------------------------------------------------------------- helpers
def is_child(p, day):
    return p.age(day) < C.WORK_AGE


def food_need(w, hh):
    return sum(C.FOOD_PER_CHILD if is_child(w.people[m], w.day) else C.FOOD_PER_ADULT
               for m in hh.members)


def food_stock(hh):
    return sum(hh.inv.get(g, 0.0) for g in C.FOODS)


def workers_of(w, hh):
    return [w.people[m] for m in hh.members if w.people[m].job]


def resource_mult(region, job, n_workers):
    res = C.JOBS[job]["resource"]
    if res is None:
        return 1.0
    r = region.resources.get(res, 0.0)
    if r <= 0:
        return 0.0
    cap = r * C.WORKERS_PER_RESOURCE
    crowd = 1.0 if n_workers <= cap else (cap / n_workers) ** 0.7
    return (0.6 + 0.4 * r) * crowd


def weather_mult(region, job):
    m = 1.0
    for eff in region.effects.values():
        mult = eff["mult"]
        if job in mult:
            m *= mult[job]
        elif "outdoor" in mult and job in OUTDOOR:
            m *= mult["outdoor"]
        elif "all" in mult:
            m *= mult["all"]
    return m


def skill_mult(p, job):
    return 0.75 + 0.5 * min(1.0, p.skills.get(job, 0) / 730)


def labor_mult(p, day):
    age = p.age(day)
    if age < C.ADULT_AGE:
        a = 0.5
    elif age >= C.ELDER_AGE:
        a = 0.7
    else:
        a = 1.0
    return a * (0.85 + 0.3 * p.traits["diligence"])


def season_mean(job):
    curve = C.SEASON_CURVES[C.JOBS[job]["season"]]
    return sum(curve.values()) / len(curve)


def sellable_share(w, hh, good, made):
    """Share of what was made that is actually worth something: either it sells,
    or (for food) the household eats it itself."""
    st = w.sell_through.get(good, 1.0)
    if good in C.FOODS and made > 0:
        n = max(1, len(workers_of(w, hh)))
        own = min(1.0, food_need(w, hh) / n / made)
        return max(st, own)
    return st


def labor_rate(w):
    """What a day of ordinary work is currently worth, in coins."""
    incomes = sorted(p.income_ema for p in w.people.values() if p.job and p.income_ema > 0)
    if not incomes:
        return 2.0
    return max(0.5, incomes[len(incomes) // 2])


def house_price(w, region=None):
    premium = builder_premium(w, region) if region else 1.3
    return (C.HOUSE_TIMBER * w.prices["timber"] + C.HOUSE_STONE * w.prices["stone"]
            + C.HOUSE_LABOR_DAYS * labor_rate(w) * premium)


def producer_counts(w):
    """How many workers in the whole nation make each good."""
    out = {}
    for p in w.people.values():
        if p.job:
            for g in C.JOBS[p.job]["outputs"]:
                out[g] = out.get(g, 0) + 1
    return out


def facility_bonus(w, region, job):
    m = 1.0
    for f in w.facilities.values():
        if f["status"] != "done" or f["region"] != region:
            continue
        if f["kind"] == "mill" and job == "farmer":
            m *= 1.12
        elif f["kind"] == "road" and job in ("farmer", "fisher", "herder", "woodcutter", "quarrier", "miner"):
            m *= 1.04
    return m


def has_facility(w, region, kind, include_building=True):
    return any(f["region"] == region and f["kind"] == kind
               and (include_building or f["status"] == "done")
               for f in w.facilities.values())


def customary_price(w, good):
    """The price people think is normal, which rises as more money circulates."""
    return C.START_PRICES[good] * w.gov.get("price_level", 1.0)


def job_counts(w):
    counts = {}
    for p in w.people.values():
        if p.job:
            k = (p.region, p.job)
            counts[k] = counts.get(k, 0) + 1
    return counts


# ---------------------------------------------------------------- production
def is_rest_day(day):
    return day % C.DAYS_PER_WEEK == C.REST_DAY


def produce(w, log):
    day = w.day
    if is_rest_day(day):
        return
    sname = season(day)
    counts = job_counts(w)
    producers = producer_counts(w)
    away = getattr(w, "on_works", set())
    for hh in w.households.values():
        region = w.regions[hh.region]
        for p in workers_of(w, hh):
            job = p.job
            if job == "builder":
                continue  # builders work on projects, see build()
            if p.id in away:
                continue  # working on a public work today, see works.py
            spec = C.JOBS[job]
            if slack_today(w, hh, p, producers):
                # what they make is not selling: no point making more today
                w.count("slack_days")
                p.leisure = min(1.0, p.leisure + 0.08)
                continue
            w.count("work_days")
            mult = (C.SEASON_CURVES[spec["season"]][sname]
                    * resource_mult(region, job, counts.get((hh.region, job), 1))
                    * weather_mult(region, job)
                    * facility_bonus(w, hh.region, job) * C.WORK_BOOST
                    * inventions.multiplier(w, hh.region, "output", job)
                    * skill_mult(p, job) * labor_mult(p, day))
            if hh.tool_days >= 1:
                mult *= C.TOOL_BONUS
                hh.tool_days -= 1
            # workshop trades need raw materials on hand
            frac = 1.0
            inputs = spec.get("inputs", {})
            for g, q in inputs.items():
                need = q * mult
                if need > 0:
                    frac = min(frac, hh.inv.get(g, 0.0) / need)
            frac = max(0.0, min(1.0, frac))
            value = 0.0
            for g, q in inputs.items():
                used = q * mult * frac
                hh.inv[g] -= used
                value -= used * w.prices[g]
            for g, q in spec["outputs"].items():
                made = q * mult * frac
                hh.inv[g] = hh.inv.get(g, 0.0) + made
                value += made * w.prices[g] * sellable_share(w, hh, g, made)
            p.income_ema = 0.97 * p.income_ema + 0.03 * value
            p.skills[job] = p.skills.get(job, 0) + 1


def slack_today(w, hh, p, producers):
    """True when there is no point in this worker making more today: the household
    already holds more of everything the job makes than it can use or sell soon,
    or a workshop trade has no materials to work with."""
    spec = C.JOBS[p.job]
    outs = spec["outputs"]
    if not outs:
        return False
    for g, q in spec.get("inputs", {}).items():
        if hh.inv.get(g, 0.0) < 0.1 * q:
            return True
    F = food_need(w, hh)
    if "grain" in outs:
        # grain keeps and must last until next harvest: ease off only once the stores are very full
        return hh.inv.get("grain", 0.0) >= 200 * F + 60 * outs["grain"]
    full = True
    for g, q in outs.items():
        # what one maker of this good can expect to sell in a day
        sells = w.demand.get(g, 0.0) / max(1, producers.get(g, 1))
        if g in ("fish", "meat"):
            cap = 3 * F + 5 * sells          # spoils within days
        else:
            cap = max(2 * q, 10 * sells)    # about ten days of sales
        if hh.inv.get(g, 0.0) < cap:
            full = False
    if full:
        return True
    # beyond what the household eats itself, only what sells is worth making:
    # when little of the good is selling, some days are not worth the effort
    own = sum(min(1.0, hh.inv.get(g, 0.0) / (3 * F)) for g in outs if g in C.FOODS)
    if any(g in C.FOODS for g in outs) and own < 1.0:
        return False
    selling = max(w.sell_through.get(g, 1.0) for g in outs)
    roll = ((p.id * 2654435761 + w.day * 40503) % 1000) / 1000   # the same answer all day for this worker
    return roll > selling


def builder_premium(w, region):
    """Builders charge more when many families are waiting for a house."""
    backlog = sum(1 for h in w.households.values()
                  if h.region == region and h.house is None and h.members)
    return 1.3 + 0.1 * min(10, backlog)


# ---------------------------------------------------------------- building
def build(w, log):
    day = w.day
    if is_rest_day(day):
        return
    away = getattr(w, "on_works", set())
    for p in list(w.people.values()):
        if p.job != "builder" or p.id in away:
            continue
        hh = w.households[p.household]
        proj = next((x for x in w.projects.values() if x.builder == p.id), None)
        if proj is None:
            proj = next((x for x in w.projects.values()
                         if x.region == p.region and x.builder is None), None)
            if proj:
                proj.builder = p.id
        if proj is None:
            proj = _start_project(w, p, hh)
        if proj is None:
            p.income_ema *= 0.97   # idle
            continue
        # move materials from the builder's stores onto the site
        for g, total in (("timber", C.HOUSE_TIMBER), ("stone", C.HOUSE_STONE)):
            have = getattr(proj, g)
            moved = min(hh.inv.get(g, 0.0), total - have)
            if moved > 0:
                hh.inv[g] -= moved
                setattr(proj, g, have + moved)
        mat = min(proj.timber / C.HOUSE_TIMBER, proj.stone / C.HOUSE_STONE)
        allowed = C.HOUSE_LABOR_DAYS * mat
        work = C.WORK_BOOST * (skill_mult(p, "builder") * labor_mult(p, day) * weather_mult(w.regions[p.region], "builder")
                * inventions.multiplier(w, p.region, "output", "builder"))
        if proj.progress < allowed:
            proj.progress = min(allowed, proj.progress + work)
            p.skills["builder"] = p.skills.get("builder", 0) + 1
        p.income_ema = (0.97 * p.income_ema
                        + 0.03 * labor_rate(w) * builder_premium(w, p.region) * min(1.0, work))
        if proj.progress >= C.HOUSE_LABOR_DAYS - 1e-6 and mat >= 1 - 1e-6:
            _finish_project(w, log, proj, p, hh)


def _start_project(w, builder, bhh):
    price = house_price(w)
    deposit = C.HOUSE_TIMBER * w.prices["timber"] + C.HOUSE_STONE * w.prices["stone"]
    targeted = {x.for_household for x in w.projects.values()}
    waiting = [h for h in w.households.values()
               if h.region == builder.region and h.house is None and h.id not in targeted
               and h.coins >= deposit and h.members]
    if not waiting:
        return None
    waiting.sort(key=lambda h: h.homeless_since or 0)
    client = waiting[0]
    client.coins -= deposit
    bhh.coins += deposit
    pid = w.new_id()
    from .model import Project
    proj = Project(id=pid, region=builder.region, builder=builder.id,
                   for_household=client.id, started=w.day)
    w.projects[pid] = proj
    return proj


def _finish_project(w, log, proj, builder, bhh):
    from .model import House
    hid = w.new_id()
    house = House(id=hid, region=proj.region, built_day=w.day)
    w.houses[hid] = house
    client = w.households.get(proj.for_household)
    if not client or client.house is not None or client.region != proj.region or not client.members:
        client = next((h for h in w.households.values()
                       if h.region == proj.region and h.house is None and h.members), None)
    price = house_price(w, proj.region)
    paid_already = C.HOUSE_TIMBER * w.prices["timber"] + C.HOUSE_STONE * w.prices["stone"]
    if client:
        due = max(0.0, price - paid_already)
        pay = min(due, client.coins * 0.85)
        client.coins -= pay
        bhh.coins += pay
        house.household = client.id
        client.house = hid
        client.homeless_since = None
        head = w.people[client.members[0]]
        from .model import note
        for m in client.members:
            note(w.people[m], w.day, f"moved into a new house built by {builder.name}")
        note(builder, w.day, f"built a house for the {head.family} household")
        log.add(w.day, "house_built",
                f"{builder.name} finished a new house in {w.regions[proj.region].town} for the {head.family} household.",
                region=proj.region, importance=2, people=[builder.id, head.id], price=round(price, 1))
    else:
        log.add(w.day, "house_built",
                f"{builder.name} finished a new house in {w.regions[proj.region].town}; it stands empty.",
                region=proj.region, importance=1, people=[builder.id])
    w.count("houses_built")
    del w.projects[proj.id]


# ---------------------------------------------------------------- market
def _unit_labor():
    """Worker-days and raw materials it takes to make one unit of each good, on an ordinary day."""
    labor, inputs = {}, {}
    for job, spec in C.JOBS.items():
        outs = spec["outputs"]
        if not outs:
            continue
        mult = season_mean(job) * C.TOOL_BONUS * C.WORK_BOOST
        total = sum(q * C.START_PRICES[g] for g, q in outs.items())
        for g, q in outs.items():
            share = q * C.START_PRICES[g] / total       # this good's share of the day's work
            labor[g] = share / (q * mult)
            inputs[g] = {i: iq * share / q for i, iq in spec.get("inputs", {}).items()}
    return labor, inputs


UNIT_LABOR, UNIT_INPUTS = _unit_labor()


def unit_cost(w, good):
    """What one unit costs to make: a fair day's wage for the labor, plus materials at today's prices."""
    wage = C.FAIR_WAGE * w.gov.get("price_level", 1.0)
    return wage * UNIT_LABOR[good] + sum(q * w.prices[i] for i, q in UNIT_INPUTS[good].items())


def willing_share(w, good):
    """Sellers hold back when the price is below what the goods cost to make.
    Fish and meat spoil, so their sellers will take a loss rather than throw them away."""
    r = w.prices[good] / max(0.01, unit_cost(w, good))
    if good in ("fish", "meat"):
        return min(1.0, max(0.4, 0.4 + 0.6 * (r - 0.7) / 0.5))
    return min(1.0, max(0.08, 0.08 + 0.92 * (r - 0.85) / 0.35))


def _clear(w, good, offers, requests):
    share = willing_share(w, good)
    if share < 1.0:
        offers = {k: v * share for k, v in offers.items()}
    total_o = sum(offers.values())
    total_r = sum(requests.values())
    traded = min(total_o, total_r)
    price = w.prices[good]
    tax = w.gov.get("sales_tax", 0.0)
    tax_week = w.gov.setdefault("tax_week", {})
    if traded > 1e-9:
        fo, fr = traded / total_o, traded / total_r
        for hid, q in offers.items():
            hh = w.households[hid]
            sold = q * fo
            hh.inv[good] -= sold
            hh.coins += sold * price * (1 - tax)
            if tax:
                w.treasury += sold * price * tax
                w.count("treasury_in", sold * price * tax)
                tax_week[str(hid)] = tax_week.get(str(hid), 0.0) + sold * price * tax
        for hid, q in requests.items():
            if hid == "works":
                # stone and timber ordered for public works; paid from their purses
                from . import works
                works.deliver(w, good, q * fr, price)
                continue
            hh = w.households[hid]
            got = q * fr
            hh.inv[good] = hh.inv.get(good, 0.0) + got
            hh.coins -= got * price
    # prices drift toward balancing supply and demand
    if total_o < 1e-9 and total_r < 1e-9:
        price += (w.avg_prices[good] - price) * 0.01
    else:
        ratio = (total_r + 0.5) / (total_o + 0.5)
        price *= min(1.03, max(0.97, ratio ** 0.08))
    base = customary_price(w, good)
    price = min(base * C.PRICE_CEILING, max(base * C.PRICE_FLOOR, price))
    cap = w.gov.get("price_cap")
    if cap and cap["good"] == good:
        price = min(price, cap["max"])
    w.prices[good] = price
    w.last_trade[good] = traded
    w.demand[good] = 0.97 * w.demand.get(good, total_r) + 0.03 * total_r
    st = traded / total_o if total_o > 1e-9 else 1.0
    w.sell_through[good] = 0.9 * w.sell_through.get(good, 1.0) + 0.1 * st
    if total_r > 1e-9:
        w.fill_rate[good] = 0.9 * w.fill_rate.get(good, 1.0) + 0.1 * (traded / total_r)
    return traded


def target_food_days(w):
    """Households store more food when it is cheap and less when it is dear."""
    cheapness = min(w.prices[g] / w.avg_prices[g] for g in C.FOODS)
    return min(160.0, max(20.0, 28.0 * (1.0 / cheapness) ** 1.5))


def market(w, log):
    hhs = [h for h in w.households.values() if h.members]
    need = {h.id: food_need(w, h) for h in hhs}
    target = target_food_days(w)
    spent = {h.id: 0.0 for h in hhs}

    # food, cheapest first
    for g in sorted(C.FOODS, key=lambda x: w.prices[x]):
        price = w.prices[g]
        offers, requests = {}, {}
        for h in hhs:
            F = need[h.id]
            stock = food_stock(h)
            perish = h.inv["fish"] + h.inv["meat"]
            if g in ("fish", "meat"):
                keep = 2 * F
            else:
                keep = max(0.0, target * F - perish)
            surplus = h.inv[g] - keep
            if surplus > 0.01:
                offers[h.id] = surplus
                continue
            deficit = max(0.0, target * F - stock)
            if g in ("fish", "meat"):
                deficit = min(deficit, max(0.0, 4 * F - perish))
                # comfortable families buy fish and meat for the table even with grain in store
                if (h.coins / max(1, len(h.members)) >= 15 and price <= 1.2 * customary_price(w, g)):
                    deficit = max(deficit, max(0.0, 3 * MEAT_SHARE * F - perish))
            share = 0.95 if stock < 5 * F else 0.6
            budget = max(0.0, h.coins * share - spent[h.id])
            q = min(deficit, budget / price)
            if q > 0.01:
                requests[h.id] = q
                spent[h.id] += q * price
        _clear(w, g, offers, requests)

    # raw materials, tools and cloth
    keep = {h.id: _material_keep(w, h) for h in hhs}
    for g in ("wool", "timber", "stone", "ore"):
        price = w.prices[g]
        offers, requests = {}, {}
        for h in hhs:
            k = keep[h.id].get(g, 0.0)
            have = h.inv.get(g, 0.0)
            if have > k + 0.01:
                offers[h.id] = have - k
            elif k > have + 0.01:
                q = min(k - have, max(0.0, h.coins * 0.5) / price)
                if q > 0.01:
                    requests[h.id] = q
        if g in ("stone", "timber"):
            from . import works
            q = works.ordered(w, g)
            if q > 0.01:
                requests["works"] = q
        _clear(w, g, offers, requests)

    # tools: buy when the household's tools are wearing out
    price = w.prices["tools"]
    offers, requests = {}, {}
    for h in hhs:
        n_work = len(workers_of(w, h))
        if h.inv.get("tools", 0) > 0.01:
            # smiths re-equip themselves first, then sell the rest
            if h.tool_days < n_work * 20 and h.inv["tools"] >= 1:
                h.inv["tools"] -= 1
                h.tool_days += C.TOOL_LIFE_DAYS
            if h.inv["tools"] > 0.01:
                offers[h.id] = h.inv["tools"]
            continue
        well_off = h.coins / max(1, len(h.members)) >= 60
        if n_work and h.tool_days < n_work * (45 if well_off else 20):
            want = math.ceil((n_work * (120 if well_off else 60) - h.tool_days) / C.TOOL_LIFE_DAYS)
            q = min(want, max(0.0, h.coins * 0.35) / price)
            if q > 0.05:
                requests[h.id] = q
    _clear(w, "tools", offers, requests)
    for hid in requests:
        h = w.households[hid]
        got = h.inv.get("tools", 0.0)
        h.tool_days += got * C.TOOL_LIFE_DAYS
        h.inv["tools"] = 0.0

    # cloth: replace worn-out clothes
    price = w.prices["cloth"]
    offers, requests = {}, {}
    ragged = {}
    for h in hhs:
        limit = 70 if h.coins / max(1, len(h.members)) >= 40 else 25
        r = [w.people[m] for m in h.members if w.people[m].clothing < limit]
        ragged[h.id] = r
        have = h.inv.get("cloth", 0.0)
        if have - len(r) > 0.01:
            offers[h.id] = have - len(r)
        elif r:
            q = min(len(r) - have, max(0.0, h.coins * 0.3) / price)
            if q > 0.05:
                requests[h.id] = q
    _clear(w, "cloth", offers, requests)
    for h in hhs:
        for p in sorted(ragged[h.id], key=lambda x: x.clothing):
            if h.inv.get("cloth", 0.0) >= 1:
                h.inv["cloth"] -= 1
                p.clothing += C.CLOTHING_LIFE

    # ale: a jug a week for everyone who likes the tavern
    price = w.prices["ale"]
    offers, requests = {}, {}
    for h in hhs:
        comfortable = h.coins / max(1, len(h.members)) >= 25
        want = sum((2 if comfortable and w.people[m].traits["sociability"] > 0.65 else 1)
                   for m in h.members if drinks(w.people[m], w.day))
        have = h.inv.get("ale", 0.0)
        if have - want > 0.01:
            offers[h.id] = have - want
        elif want and have < want:
            q = min(want - have, max(0.0, h.coins * 0.12) / price)
            if q > 0.05:
                requests[h.id] = q
    _clear(w, "ale", offers, requests)

    for g in C.GOODS:
        w.avg_prices[g] += (w.prices[g] - w.avg_prices[g]) / 120


def buy_from_households(w, good, qty, budget):
    """The government buys goods straight from the households holding the most to spare.
    Returns coins spent."""
    price = w.prices[good]
    spent = 0.0
    holders = []
    for h in w.households.values():
        if not h.members:
            continue
        keep = 30 * food_need(w, h) if good in C.FOODS else 0.0
        spare = h.inv.get(good, 0.0) - keep
        if spare > 0.5:
            holders.append((spare, h))
    holders.sort(key=lambda x: -x[0])
    for spare, h in holders:
        if qty <= 0 or spent >= budget:
            break
        take = min(spare, qty, (budget - spent) / price)
        h.inv[good] -= take
        h.coins += take * price
        spent += take * price
        qty -= take
    return spent


MEAT_SHARE = 0.3   # share of a normal day's food that is fish or meat


def drinks(p, day):
    return p.age(day) >= C.ADULT_AGE and p.traits["sociability"] > 0.4


def _material_keep(w, h):
    keep = {}
    for p in workers_of(w, h):
        for g, q in C.JOBS[p.job].get("inputs", {}).items():
            keep[g] = keep.get(g, 0.0) + q * 10
        if p.job == "builder":
            proj = next((x for x in w.projects.values() if x.builder == p.id), None)
            if proj:
                keep["timber"] = keep.get("timber", 0.0) + max(0.0, C.HOUSE_TIMBER - proj.timber)
                keep["stone"] = keep.get("stone", 0.0) + max(0.0, C.HOUSE_STONE - proj.stone)
    return keep


# ---------------------------------------------------------------- eating
def consume(w, log):
    for h in w.households.values():
        if not h.members:
            continue
        F = food_need(w, h)
        left = F
        # meals: some fish or meat, mostly bread; more fish and meat only if the bread runs out
        for g, cap in (("fish", MEAT_SHARE * F), ("meat", MEAT_SHARE * F), ("grain", F),
                       ("fish", F), ("meat", F)):
            take = min(left, cap, h.inv.get(g, 0.0))
            h.inv[g] -= take
            left -= take
        if left <= 0 and food_stock(h) >= 200 * F:
            # a full larder means bigger meals, meat and fish first
            extra = 0.2 * F
            for g in ("fish", "meat", "grain"):
                if g == "grain" and w.prices["grain"] > 0.6 * customary_price(w, "grain"):
                    break
                take = min(extra, h.inv.get(g, 0.0))
                h.inv[g] -= take
                extra -= take
        if left > 0:
            # with nothing in the larder, people forage, glean and snare what they can
            per_head = 0.12 if season(w.day) == "winter" else 0.3
            left = max(0.0, left - per_head * len(h.members))
        frac = 1.0 if F <= 0 else (F - left) / F
        for m in h.members:
            p = w.people[m]
            p.fed = 0.85 * p.fed + 0.15 * frac
            if frac < 0.6:
                p.hunger += 1
            else:
                p.hunger = max(0, p.hunger - 2)
            p.clothing = max(-1, p.clothing - 1)
        granary = has_facility(w, h.region, "granary", include_building=False)
        for g, rate in C.PERISHABLE.items():
            if g == "grain" and granary:
                rate *= 0.4
            rate *= inventions.multiplier(w, h.region, "spoil", g)
            h.inv[g] *= (1 - rate)
    _kin_support(w, log)


def kin_households(w, h):
    """Households of this household's parents, children, siblings and spouses."""
    out = set()
    for m in h.members:
        p = w.people[m]
        rel = [p.mother, p.father, p.spouse] + list(p.children)
        for parent_id in (p.mother, p.father):
            par = w.people.get(parent_id)
            if par:
                rel.extend(par.children)
        for r in rel:
            q = w.people.get(r)
            if q and q.household != h.id:
                out.add(q.household)
    return [w.households[x] for x in out if x in w.households]


def _kin_support(w, log):
    gp = w.prices["grain"]
    for h in w.households.values():
        if not h.members:
            continue
        F = food_need(w, h)
        if food_stock(h) >= 3 * F or h.coins >= 5 * F * gp:
            continue
        donors = kin_households(w, h)
        # good friends nearby help too
        for m in h.members:
            for fid, aff in w.people[m].friends.items():
                f = w.people.get(int(fid))
                if f and aff > 0.5 and f.region == h.region and f.household != h.id:
                    donors.append(w.households[f.household])
        for d in donors:
            adults = [w.people[x] for x in d.members if not is_child(w.people[x], w.day)]
            if not adults:
                continue
            warmth = sum(a.traits["warmth"] for a in adults) / len(adults)
            if w.rng.random() > warmth:
                continue
            dF = food_need(w, d)
            spare = d.inv["grain"] - 25 * dF
            if spare > 1:
                give = min(spare, 7 * F)
                d.inv["grain"] -= give
                h.inv["grain"] += give
                w.count("kin_help")
                break
            if d.coins > 80:
                give = min(40.0, d.coins * 0.1)
                d.coins -= give
                h.coins += give
                w.count("kin_help")
                break
