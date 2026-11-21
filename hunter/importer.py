"""Import the lead lists OCTA already researched by hand (CSV from the octa-site project).

Usage:  python -m hunter.importer path/to/leads.csv [more.csv ...]
"""
import csv
import hashlib
import os
import re
import sys

from . import hunt, osm, phones, store as store_mod

TYPE_GUESS = (
    (r"muay|jiu|boxe|luta|fight|martial|mma", "luta"),
    (r"pilates|yoga", "pilates"),
    (r"barb", "barbearia"),
    (r"sal[aã]o|hair|cabel", "salao"),
    (r"est[eé]tic|beauty|beleza|nail|unha|sobrancelha", "estetica"),
    (r"dent|odonto", "dentista"),
    (r"fisio|physio", "fisioterapia"),
    (r"cl[ií]nic", "clinica"),
    (r"pet|vet", "petshop"),
    (r"padaria|bakery|p[aã]o", "padaria"),
    (r"doce|confeit|bolo|cake", "confeitaria"),
    (r"restaur|bistr|cozinha", "restaurante"),
    (r"caf[eé]", "cafe"),
    (r"oficina|mec[aâ]nic|car", "oficina"),
    (r"gym|academia|fitness|crossfit|funcional", "academia"),
)


def guess_type(text):
    t = (text or "").lower()
    for pattern, key in TYPE_GUESS:
        if re.search(pattern, t):
            return key
    return "academia"


def row_to_lead(row, city="São Paulo"):
    name = (row.get("name") or "").strip()
    if not name:
        return None
    nums, mobile = phones.best([row.get("phone_whatsapp", "")])
    website = (row.get("website") or "").strip()
    if website.lower().startswith(("none", "não", "nao", "n/a", "-")):
        website = ""
    source_id = hashlib.sha1(f"{name}|{row.get('address','')}".lower().encode()).hexdigest()[:16]
    return {
        "source": "manual",
        "source_id": source_id,
        "name": name,
        "street": (row.get("address") or "").split(",")[0:2] and ", ".join((row.get("address") or "").split(",")[0:2]).strip(),
        "neighborhood": row.get("neighborhood", ""),
        "city": city,
        "phones": ";".join(nums),
        "mobile": mobile or "",
        "website": website,
        "instagram": osm.instagram_handle(row.get("instagram", "")),
        "notes": (row.get("notes") or "")[:500],
    }


def import_csv(st, path):
    n = 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            lead = row_to_lead(row)
            if not lead:
                continue
            btype = guess_type(f"{row.get('type','')} {lead['name']}")
            lead_id = st.upsert_lead(hunt.enrich(lead, btype))
            if lead.get("notes") and not st.lead(lead_id).get("notes"):
                st.update_lead(lead_id, {"notes": lead["notes"]})
            n += 1
    return n


def main(argv):
    db = os.environ.get("LEADS_DB", os.path.join(os.path.dirname(__file__), "..", "data", "leads.db"))
    st = store_mod.Store(db)
    for path in argv:
        print(f"{path}: {import_csv(st, path)} leads")


if __name__ == "__main__":
    main(sys.argv[1:])
