"""Ongoing stories: things that unfold over weeks.

A public work being built, a petition gathering names, an election race, a
shortage in a region, a feud between two people. The simulation opens a story
when such a thing begins, adds updates as it goes, and closes it when it ends.
The paper reads these to follow a story from week to week, and the stats site
lists what is going on.

Stories are kept in w.stories, keyed by a short key such as "works:123" or
"petition:5". Closed stories are kept for a year, then dropped.
"""

KEEP_CLOSED = 364
MAX_UPDATES = 12


def open_story(w, key, kind, title, day=None, region=None, people=(), event=None, **data):
    day = w.day if day is None else day
    st = w.stories.get(key)
    if st and st["status"] == "open":
        return st
    st = {"key": key, "kind": kind, "title": title, "began": day, "status": "open", "region": region,
          "people": list(people), "updates": [], "data": data, "ended": None, "outcome": None}
    w.stories[key] = st
    if event is not None:
        st["updates"].append([day, event, "began"])
    return st


def update(w, key, text, event=None, day=None, **data):
    st = w.stories.get(key)
    if not st or st["status"] != "open":
        return None
    st["updates"].append([w.day if day is None else day, event, text])
    if len(st["updates"]) > MAX_UPDATES:
        # keep how it began, and the latest news
        st["updates"] = st["updates"][:1] + st["updates"][-(MAX_UPDATES - 1):]
    st["data"].update(data)
    return st


def close(w, key, outcome, event=None, day=None, **data):
    st = w.stories.get(key)
    if not st or st["status"] != "open":
        return None
    day = w.day if day is None else day
    st["status"] = "closed"
    st["ended"] = day
    st["outcome"] = outcome
    st["updates"].append([day, event, outcome])
    st["data"].update(data)
    return st


def get(w, key):
    return w.stories.get(key)


def open_stories(w, kind=None):
    return [s for s in w.stories.values() if s["status"] == "open" and (kind is None or s["kind"] == kind)]


def tidy(w):
    for key in [k for k, s in w.stories.items()
                if s["status"] == "closed" and w.day - (s["ended"] or 0) > KEEP_CLOSED]:
        del w.stories[key]
