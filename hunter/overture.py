"""Overture Maps as a lead source: open data, free, and far richer than OpenStreetMap for businesses.

Overture publishes a worldwide table of places (most of it contributed by Meta and Microsoft,
under the permissive CDLA licence) with phone, website and social links. Around São Paulo it
holds about 680 thousand places, against a few thousand with contact data in OpenStreetMap.

How it is used here: the official `overturemaps` tool downloads every place inside a box (one
city) to a file; this module loads the file into a local SQLite table once; hunts then read
from that table, with no request leaving the computer.

Setup, once:  python -m venv data/overture/venv
              data/overture/venv/Scripts/python -m pip install overturemaps
"""
import json
import os
import re
import sqlite3
import subprocess
import threading

from . import osm, phones
from .score import is_social

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(ROOT, "data", "overture")
DB_PATH = os.path.join(DIR, "places.db")
CLI = os.path.join(DIR, "venv", "Scripts" if os.name == "nt" else "bin", "overturemaps" + (".exe" if os.name == "nt" else ""))
ATTRIBUTION = "© OpenStreetMap contributors, Overture Maps Foundation"
MIN_CONFIDENCE = 0.5   # Overture's own score that the place exists
HUNT_LIMIT = 600       # best leads kept from one hunt

# business type -> (taxonomy names, basic categories); either one matching is enough
MAP = {
    "academia": (("gym", "sport_or_fitness_facility", "fitness_trainer"), ()),
    "luta": (("martial_arts_club",), ()),
    "pilates": (("pilates_studio", "yoga_studio"), ()),
    "salao": (("beauty_salon", "hair_salon", "nail_salon"), ()),
    "barbearia": (("barber",), ()),
    "estetica": (("spa", "medical_spa", "skin_care_and_makeup", "laser_hair_removal", "hair_removal"), ()),
    "dentista": ((), ("dental_clinic",)),
    "clinica": (("doctors_office", "pediatric_clinic"), ()),
    "fisioterapia": (("physical_therapy",), ()),
    "psicologia": (("psychology", "psychotherapy"), ()),
    "veterinario": (("veterinarian",), ()),
    "petshop": (("pet_store", "pet_groomer", "animal_or_pet_service"), ()),
    "padaria": (("bakery",), ()),
    "confeitaria": (("dessert_shop", "cupcake_shop"), ()),
    "restaurante": ((), ("restaurant",)),
    "cafe": (("coffee_shop", "cafe"), ()),
    "lanchonete": (("fast_food_restaurant", "burger_restaurant", "hot_dog_restaurant"), ()),
    "bar": ((), ("bar",)),
    "oficina": (("motorcycle_repair",), ("automotive_service",)),
    "lavarapido": (("car_wash",), ()),
    "escola": (("language_school", "music_school", "driving_school"), ()),
    "advocacia": ((), ("attorney_or_law_firm",)),
    "contabilidade": (("accountant",), ()),
    "imobiliaria": ((), ("real_estate_service",)),
    "otica": (("eyewear_store", "vision_or_eye_care_clinic"), ()),
    "floricultura": ((), ("flowers_and_gifts_store",)),
    "roupas": (("clothing_store", "womens_clothing_store", "mens_clothing_store", "childrens_clothing_store",
                "fashion_boutique"), ()),
    "tatuagem": (("tattoo_and_piercing",), ()),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS places (
  id TEXT PRIMARY KEY, name TEXT, basic TEXT, tax TEXT, phones TEXT, websites TEXT, socials TEXT, emails TEXT,
  street TEXT, locality TEXT, postcode TEXT, lat REAL, lon REAL, confidence REAL
);
CREATE INDEX IF NOT EXISTS places_tax ON places (tax);
CREATE INDEX IF NOT EXISTS places_basic ON places (basic);
CREATE TABLE IF NOT EXISTS regions (id INTEGER PRIMARY KEY, s REAL, w REAL, n REAL, e REAL, label TEXT, places INTEGER);
"""

_lock = threading.Lock()


def connect(path=None):
    path = path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def ready(path=None):
    """True when the local table has places, or the download tool is installed."""
    path = path or DB_PATH
    if os.path.exists(path):
        db = connect(path)
        try:
            if db.execute("SELECT 1 FROM regions LIMIT 1").fetchone():
                return True
        finally:
            db.close()
    return os.path.exists(CLI)


def count(path=None):
    path = path or DB_PATH
    if not os.path.exists(path):
        return 0
    db = connect(path)
    try:
        return db.execute("SELECT COALESCE(SUM(places), 0) FROM regions").fetchone()[0]
    finally:
        db.close()


def row_of(feature):
    """One GeoJSON feature from the Overture download, as a row of the local table."""
    p = feature.get("properties") or {}
    name = ((p.get("names") or {}).get("primary") or "").strip()
    coords = (feature.get("geometry") or {}).get("coordinates") or [None, None]
    if not name or coords[0] is None:
        return None
    addr = (p.get("addresses") or [{}])[0] or {}
    tax = (p.get("taxonomy") or {}).get("primary") or (p.get("categories") or {}).get("primary") or ""
    return (feature.get("id") or p.get("id"), name, p.get("basic_category") or "", tax,
            ";".join(p.get("phones") or []), ";".join(p.get("websites") or []), ";".join(p.get("socials") or []),
            ";".join(p.get("emails") or []), addr.get("freeform") or "", addr.get("locality") or "",
            addr.get("postcode") or "", coords[1], coords[0], p.get("confidence") or 0)


def load_file(file_path, bbox, label="", db_path=None):
    """Load a downloaded file (GeoJSON, one feature per line) into the local table. Returns how many places."""
    db = connect(db_path)
    n, batch = 0, []
    with _lock:
        with open(file_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip().lstrip("\x1e")
                if not line:
                    continue
                row = row_of(json.loads(line))
                if row and row[0]:
                    batch.append(row); n += 1
                if len(batch) >= 5000:
                    db.executemany("INSERT OR REPLACE INTO places VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
                    batch = []
        if batch:
            db.executemany("INSERT OR REPLACE INTO places VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
        s, w, nn, e = bbox
        db.execute("INSERT INTO regions (s, w, n, e, label, places) VALUES (?,?,?,?,?,?)", (s, w, nn, e, label, n))
        db.commit()
    db.close()
    return n


def covered(bbox, db_path=None):
    """Is the centre of this box inside a region already loaded?"""
    s, w, n, e = bbox
    lat, lon = (s + n) / 2, (w + e) / 2
    db = connect(db_path)
    try:
        return bool(db.execute("SELECT 1 FROM regions WHERE s<=? AND n>=? AND w<=? AND e>=? LIMIT 1",
                               (lat, lat, lon, lon)).fetchone())
    finally:
        db.close()


def download(bbox, label, db_path=None, run=subprocess.run):
    """Fetch every place in the box with the official tool and load it. One download per city."""
    if not os.path.exists(CLI):
        raise osm.SourceError("Falta instalar a ferramenta do Overture. O README explica, em 'Overture como fonte'.")
    s, w, n, e = bbox
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40] or "area"
    out = os.path.join(DIR, f"{slug}.geojsonl")
    done = run([CLI, "download", f"--bbox={w},{s},{e},{n}", "-f", "geojsonseq", "--type=place", "-o", out],
               capture_output=True, text=True, timeout=1800)
    if done.returncode != 0 or not os.path.exists(out):
        raise osm.SourceError(f"O download do Overture falhou: {(done.stderr or '')[-200:]}")
    return load_file(out, bbox, label, db_path)


def _first_real_site(websites):
    for w in websites:
        if w and not is_social(w):
            return w
    return ""


def to_lead(r, city, neighborhood=""):
    nums, mobile = phones.best([r["phones"]])
    websites = [w for w in (r["websites"] or "").split(";") if w]
    socials = [x for x in (r["socials"] or "").split(";") if x]
    site = _first_real_site(websites)
    links = websites + socials
    facebook = next((x for x in links if "facebook.com" in x.lower() and not x.lower().rstrip("/").endswith((".com", ".com.br"))), "")
    return {
        "source": "overture", "source_id": r["id"], "name": r["name"], "street": r["street"] or "",
        "neighborhood": neighborhood, "city": r["locality"] or city, "postcode": r["postcode"] or "",
        "phones": ";".join(nums), "mobile": mobile or "",
        "website": site or (websites[0] if websites else facebook),
        "instagram": osm.instagram_handle(*[x for x in links if "instagram.com" in x.lower()]),
        "facebook": facebook, "email": (r["emails"] or "").split(";")[0],
        "lat": r["lat"], "lon": r["lon"],
    }


def search(btype_key, bbox, city, neighborhood="", limit=HUNT_LIMIT, db_path=None):
    """Leads of one business type inside the box, the most promising first."""
    taxes, basics = MAP.get(btype_key, ((), ()))
    if not taxes and not basics:
        raise osm.SourceError(f"O Overture não tem categoria mapeada para: {btype_key}")
    s, w, n, e = bbox
    conds, args = [], []
    if taxes:
        conds.append("tax IN (%s)" % ",".join("?" for _ in taxes)); args += list(taxes)
    if basics:
        conds.append("basic IN (%s)" % ",".join("?" for _ in basics)); args += list(basics)
    sql = (f"SELECT * FROM places WHERE ({' OR '.join(conds)}) AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? "
           "AND confidence >= ?")
    db = connect(db_path)
    try:
        rows = db.execute(sql, args + [s, n, w, e, MIN_CONFIDENCE]).fetchall()
    finally:
        db.close()
    leads = [(to_lead(r, city, neighborhood), r["confidence"]) for r in rows]
    # who can be reached on WhatsApp and has no real site comes first
    leads.sort(key=lambda lc: (0 if lc[0]["mobile"] else 1, 0 if not _first_real_site([lc[0]["website"]]) else 1, -lc[1]))
    return [l for l, _ in leads[:limit]], len(leads)
