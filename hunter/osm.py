"""OpenStreetMap as a lead source: Nominatim finds the place, Overpass lists the businesses.

Both services are free and allow this use under their policies: an identifying User-Agent,
at most one Nominatim request per second, cached results, and the ODbL credit shown in the app.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import phones

USER_AGENT = "octa-lead-hunter/0.1 (local single-user tool)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
ATTRIBUTION = "Dados © colaboradores do OpenStreetMap (ODbL)"

_nominatim_lock = threading.Lock()
_last_nominatim = [0.0]


class SourceError(Exception):
    pass


def _get_json(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "pt-BR"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def geocode(city, neighborhood=""):
    """Return {'label', 'area_id' or None, 'bbox' (s, w, n, e)} for the place."""
    q = ", ".join(p for p in (neighborhood.strip(), city.strip(), "Brasil") if p)
    params = urllib.parse.urlencode({"q": q, "format": "jsonv2", "limit": 1, "countrycodes": "br"})
    with _nominatim_lock:
        wait = 1.1 - (time.time() - _last_nominatim[0])
        if wait > 0:
            time.sleep(wait)
        try:
            data = _get_json(f"{NOMINATIM}?{params}")
        except (urllib.error.URLError, TimeoutError) as e:
            raise SourceError(f"Nominatim não respondeu: {e}") from e
        finally:
            _last_nominatim[0] = time.time()
    if not data:
        raise SourceError(f"Não encontrei o lugar: {q}")
    hit = data[0]
    s, n, w, e = (float(x) for x in hit["boundingbox"])
    area_id = 3600000000 + int(hit["osm_id"]) if hit.get("osm_type") == "relation" else None
    return {"label": hit.get("display_name", q), "area_id": area_id, "bbox": (s, w, n, e)}


def build_query(place, filters, timeout=90):
    if place.get("area_id"):
        head, scope = f"area({place['area_id']})->.a;", "(area.a)"
    else:
        s, w, n, e = place["bbox"]
        head, scope = "", f"({s},{w},{n},{e})"
    parts = []
    for f in filters:
        sel = "".join(f'["{k}"="{v}"]' for k, v in f)
        parts.append(f"nwr{scope}{sel};")
    return f"[out:json][timeout:{timeout}];{head}({''.join(parts)});out center tags;"


def run_query(query):
    body = urllib.parse.urlencode({"data": query}).encode()
    last = None
    for endpoint in OVERPASS_ENDPOINTS:
        req = urllib.request.Request(endpoint, data=body, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read().decode("utf-8")).get("elements", [])
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = e
            time.sleep(2)
    raise SourceError(f"Overpass não respondeu: {last}")


_IG = re.compile(r"(?:instagram\.com/|^@)([A-Za-z0-9_.]{2,30})", re.IGNORECASE)


_IG_NOT_PROFILE = {"p", "reel", "reels", "explore", "accounts", "stories", "tv", "share", "about"}


def instagram_handle(*values):
    for v in values:
        if not v:
            continue
        v = v.strip()
        m = next((x for x in _IG.finditer(v) if x.group(1).lower().rstrip(".") not in _IG_NOT_PROFILE), None)
        if m:
            return "@" + m.group(1).rstrip(".")
        if "instagram.com/" in v.lower():
            continue  # a link to a post or a reel, not to a profile
        if re.fullmatch(r"[A-Za-z0-9_.]{3,30}", v):
            return "@" + v
    return ""


def to_lead(el, city, neighborhood=""):
    t = el.get("tags", {})
    name = (t.get("name") or "").strip()
    if not name:
        return None
    lat = el.get("lat") or (el.get("center") or {}).get("lat")
    lon = el.get("lon") or (el.get("center") or {}).get("lon")
    raw_phones = [t.get(k) for k in ("phone", "contact:phone", "contact:mobile", "mobile", "contact:whatsapp")]
    nums, mobile = phones.best(raw_phones)
    website = t.get("website") or t.get("contact:website") or t.get("url") or ""
    ig = instagram_handle(t.get("contact:instagram"), website if "instagram" in website.lower() else "")
    return {
        "source": "osm",
        "source_id": f"{el['type']}/{el['id']}",
        "name": name,
        "street": " ".join(x for x in (t.get("addr:street", ""), t.get("addr:housenumber", "")) if x),
        "neighborhood": t.get("addr:suburb") or t.get("addr:neighbourhood") or t.get("addr:quarter") or neighborhood,
        "city": t.get("addr:city") or city,
        "postcode": t.get("addr:postcode", ""),
        "phones": ";".join(nums),
        "mobile": mobile or "",
        "website": website,
        "instagram": ig,
        "facebook": t.get("contact:facebook", ""),
        "opening_hours": t.get("opening_hours", ""),
        "lat": lat,
        "lon": lon,
    }
