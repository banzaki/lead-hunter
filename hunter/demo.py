"""Demonstration data: invented businesses, so the app can be shown without exposing real leads.

Everything here is made up. Phone numbers use the pattern (DDD) 90000-00NN, and the app turns
off every WhatsApp link in demonstration mode, so nobody can be contacted from it by accident.
"""
import random
from datetime import datetime, timedelta

from . import hunt, messages

FIRST = ("Aurora", "Vila Nova", "Bela Vista", "Ponto Certo", "Estrela", "Raiz", "Horizonte", "Jardim", "Central", "Prime",
         "Leve", "Norte", "Solar", "Viva", "Arte", "Origem", "Farol", "Atlas", "Zen", "Maré")
KINDS = {
    "barbearia": ("Barbearia {}", "Barber Shop {}"), "dentista": ("Odonto {}", "Clínica Dental {}"),
    "academia": ("Academia {}", "Studio {} Fit"), "salao": ("Salão {}", "Espaço {} Beleza"),
    "petshop": ("Pet {}", "Mundo Pet {}"), "restaurante": ("Cantina {}", "Restaurante {}"),
}
CITIES = (("São Paulo, SP", "11", ("Moema", "Tatuapé", "Pinheiros", "Santana"), (-23.56, -46.64)),
          ("Curitiba, PR", "41", ("Batel", "Água Verde", "Centro"), (-25.43, -49.27)),
          ("Recife, PE", "81", ("Boa Viagem", "Casa Forte", "Graças"), (-8.05, -34.90)))
FLOW = (("novo", 46), ("oi_enviado", 18), ("retorno_enviado", 8), ("respondeu", 10), ("previa_enviada", 7),
        ("call", 4), ("fechado", 3), ("sem_resposta", 6), ("descartado", 2))


def seed(store, n=132, today=None):
    """Fill an empty store with invented leads spread over the whole funnel."""
    rng = random.Random(8)
    today = today or datetime.now()
    statuses = [s for s, weight in FLOW for _ in range(weight)]
    hunts = {}
    for i in range(n):
        city, ddd, hoods, (lat, lon) = CITIES[i % len(CITIES)]
        btype = list(KINDS)[i % len(KINDS)]
        name = rng.choice(KINDS[btype]).format(rng.choice(FIRST)) + f" {i + 1}"
        has_site = rng.random() < 0.25
        lead = {
            "source": "demo", "source_id": f"demo/{i}", "name": name,
            "street": f"Rua {rng.choice(FIRST)}, {rng.randint(10, 990)}", "neighborhood": rng.choice(hoods), "city": city,
            "mobile": f"{ddd}90000{i:04d}" if rng.random() < 0.85 else "", "phones": "",
            "website": f"https://{name.lower().replace(' ', '')}.exemplo.com.br" if has_site else "",
            "site_status": rng.choice(("alive", "weak", "dead")) if has_site else "",
            "instagram": "@" + name.lower().replace(" ", "")[:20] if rng.random() < 0.7 else "",
            "facebook": "https://facebook.com/exemplo" if rng.random() < 0.6 else "",
            "lat": lat + rng.uniform(-0.06, 0.06), "lon": lon + rng.uniform(-0.06, 0.06),
            "variant": i % len(messages.GREETINGS),
        }
        key = (city, btype)
        if key not in hunts:
            hunts[key] = store.new_hunt(city, "", btype, status="done", source="overture")
        lead_id = store.upsert_lead(hunt.enrich(lead, btype), hunts[key])
        status = statuses[i % len(statuses)]
        if status == "novo":
            continue
        sent = today - timedelta(days=rng.randint(0, 9), hours=rng.randint(0, 6))
        stamp = lambda d: d.isoformat(timespec="seconds")
        store.update_lead(lead_id, {"status": "oi_enviado"}, at=stamp(sent))
        if status in ("retorno_enviado", "sem_resposta"):
            store.update_lead(lead_id, {"status": "retorno_enviado"}, at=stamp(sent + timedelta(days=3)))
        if status in ("respondeu", "previa_enviada", "call", "fechado"):
            store.update_lead(lead_id, {"status": "respondeu"}, at=stamp(sent + timedelta(hours=rng.randint(1, 30))))
        if status not in ("oi_enviado", "retorno_enviado", "respondeu"):
            store.update_lead(lead_id, {"status": status}, at=stamp(sent + timedelta(days=4)))
    for hid in hunts.values():
        store.finish_hunt(hid, "done", found=len(store.leads(hid, limit=10000)), place_label="dados fictícios")
    return n
