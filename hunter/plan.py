"""The day plan: the best leads not contacted yet, in batches per hour, each with its greeting ready.

Two ways to get one:
- build(): a plan of the moment from any list of leads (the "Plano do dia" tab);
- the schedule (Store.schedule_day): the seller says "barbearias and dentists in São Paulo, on
  Saturday from 12 to 18, 3 an hour", and the leads are reserved for that day and hour, so the
  Operation tab follows them and two days never share a lead.

Only leads with a mobile number get a WhatsApp link; the rest show the Instagram to write there.
"""
from . import messages, phones

READY = ("novo", "na_fila")


def reachable(lead):
    return lead.get("status") in READY and bool(lead.get("mobile") or lead.get("instagram"))


def rank(leads):
    return sorted(leads, key=lambda l: (-int(l.get("score") or 0), 0 if l.get("mobile") else 1, l.get("name", "")))


def item(lead, variant, hour=None):
    """One lead as the plan shows it, with the greeting for that variation and hour of the day."""
    name = lead.get("short_name") or lead["name"]
    oi = messages.greeting(name, lead.get("article", "do"), variant, hour=hour)
    return {
        "id": lead["id"], "name": lead["name"], "short_name": name, "tier": lead.get("tier"),
        "score": lead.get("score"), "neighborhood": lead.get("neighborhood", ""), "city": lead.get("city", ""),
        "instagram": lead.get("instagram", ""), "phone": phones.pretty(lead.get("mobile", "")),
        "greeting": oi, "wa_greeting": phones.wa_link(lead.get("mobile", ""), oi),
        "step2": messages.step2(bool(lead.get("instagram")), variant),
        "channel": "WhatsApp" if lead.get("mobile") else "Instagram (direct)",
        "variant": variant, "status": lead.get("status"),
    }


def batches_of(items):
    out = []
    for it in items:
        hour = it["hour"]
        if not out or out[-1]["hour"] != hour:
            out.append({"hour": hour, "label": f"{hour:02d}h", "leads": []})
        out[-1]["leads"].append(it)
    return out


def slots(start_hour, end_hour, per_hour):
    return [start_hour + i // per_hour for i in range(max(0, end_hour - start_hour) * per_hour)]


def build(leads, per_hour=3, start_hour=12, end_hour=18, total=None):
    pool = rank([l for l in leads if reachable(l)])
    hours = slots(start_hour, end_hour, per_hour)
    pool = pool[: (total or len(hours))]
    items = []
    for i, lead in enumerate(pool):
        it = item(lead, i % len(messages.GREETINGS), hour=hours[i])
        it["hour"] = hours[i]
        items.append(it)
    return {"per_hour": per_hour, "start_hour": start_hour, "end_hour": end_hour,
            "count": len(items), "batches": batches_of(items)}
