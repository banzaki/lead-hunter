"""Plan a day of contacts: "these kinds of business in this city, on that day, from H to H, N an hour".

If a kind of business was never hunted in that city, the hunt is started first and the seller is told
to wait; asking again after it finishes fills the day.
"""
from . import catalog, cities, hunt, messages, plan


def city_names(canonical):
    """A hunt may have stored the city as 'São Paulo, SP' or, in older hunts, as 'São Paulo'."""
    return [canonical, canonical.rsplit(",", 1)[0].strip()]


def schedule_day(store, city, btypes, day, start_hour, end_hour, per_hour, source="overture"):
    canonical, problem = cities.canonical(city)
    if problem:
        raise ValueError(problem)
    btypes = [b for b in btypes if b in catalog.CATALOG]
    if not btypes:
        raise ValueError("Marque ao menos um tipo de negócio.")
    if not (0 <= start_hour < end_hour <= 24) or not (1 <= per_hour <= 30):
        raise ValueError("Confira o horário e o ritmo.")
    names = city_names(canonical)
    missing = [b for b in btypes if not store.hunted(names, b)]
    if missing:
        ids = [hunt.start(store, canonical, "", b, True, source) for b in missing]
        labels = [catalog.CATALOG[b][0] for b in missing]
        return {"status": "hunting", "city": canonical, "hunts": ids,
                "text": f"Ainda não havia leads de {', '.join(labels)} em {canonical}. Caçando agora (cerca de um minuto "
                        f"cada); peça o plano de novo quando terminar."}
    hours = plan.slots(start_hour, end_hour, per_hour)
    already = len(store.scheduled(day))
    free = hours[already:] if already < len(hours) else []
    pool = plan.rank([l for l in store.leads_for(names, btypes) if plan.reachable(l)])
    # alternate the kinds of business so the day is not all one front
    by_type = {b: [l for l in pool if l.get("btype") == b] for b in btypes}
    mixed, i = [], 0
    while len(mixed) < len(free) and any(by_type.values()):
        b = btypes[i % len(btypes)]
        if by_type[b]:
            mixed.append(by_type[b].pop(0))
        i += 1
    start_pos = store.next_position(day)
    rows = [(l["id"], free[k], start_pos + k, (start_pos + k) % len(messages.GREETINGS)) for k, l in enumerate(mixed)]
    store.reserve(day, rows)
    return {"status": "ok", "city": canonical, "added": len(rows), "short": max(0, len(free) - len(rows)),
            **day_view(store, day)}


def day_view(store, day):
    items = []
    for l in store.scheduled(day):
        it = plan.item(l, l["slot_variant"], hour=l["slot_hour"])
        it["hour"] = l["slot_hour"]
        items.append(it)
    done = sum(1 for it in items if it["status"] not in ("novo", "na_fila"))
    return {"day": day, "count": len(items), "done": done, "batches": plan.batches_of(items)}
