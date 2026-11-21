"""One hunt: a city (and optional neighbourhood) plus a business type, turned into scored leads."""
import queue
import threading
import time
import traceback

from . import catalog, messages, osm, overture, pageread, score, sitecheck


def enrich(lead, btype_key):
    lead["btype"] = btype_key
    lead["short_name"] = lead.get("short_name") or messages.short_name(lead["name"])
    lead["article"] = messages.article_for(lead["short_name"])
    points, tier, reasons = score.score(lead)
    lead["score"], lead["tier"], lead["reasons"] = points, tier, reasons
    return lead


def collect(store, source, bt, city, neighborhood):
    """Raw leads and a label for the place, from the chosen source."""
    if source == "overture":
        town = osm.geocode(city)
        if not overture.covered(town["bbox"]):  # first hunt in a new city: one download, then it is local
            overture.download(town["bbox"], city)
        place = osm.geocode(city, neighborhood) if neighborhood else town
        leads, total = overture.search(bt["key"], place["bbox"], city, neighborhood)
        return leads, f"{place['label']} (Overture: {total} encontrados, {len(leads)} melhores)"
    place = osm.geocode(city, neighborhood)
    elements = osm.run_query(osm.build_query(place, bt["filters"]))
    return [l for l in (osm.to_lead(e, city, neighborhood) for e in elements) if l], place["label"]


def read_pages(leads, workers=6):
    """Read each business's own page once: fills in missing contacts and flags sites that are weak on phones."""
    from concurrent.futures import ThreadPoolExecutor
    todo = [l for l in leads if l.get("website") and l.get("site_status") != "dead"]

    def one(lead):
        lead.update(pageread.read_lead(lead))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(one, todo))


def run(store, hunt_id, city, neighborhood, btype_key, check_sites=True, log=print, source="osm"):
    try:
        bt = catalog.get(btype_key)
        leads, label = collect(store, source, bt, city, neighborhood)
        log(f"hunt {hunt_id}: {label}")
        # one lead per business: a map sometimes lists the same place twice
        seen, unique = set(), []
        for l in leads:
            key = (l["name"].lower(), l["mobile"] or l["street"].lower())
            if key not in seen:
                seen.add(key); unique.append(l)
        if check_sites:
            status = sitecheck.check_many([l["website"] for l in unique])
            for l in unique:
                l["site_status"] = status.get(l["website"], "")
            read_pages(unique)
        kept = 0
        for l in unique:
            # the same business may already be here from another source: its mobile number tells
            twin = store.lead_with_mobile(l["mobile"], l["source"]) if l.get("mobile") else None
            if twin:
                store.link(hunt_id, twin)
                continue
            l["variant"] = kept % len(messages.GREETINGS)
            store.upsert_lead(enrich(l, btype_key), hunt_id)
            kept += 1
        store.finish_hunt(hunt_id, "done", found=len(unique), place_label=label)
        log(f"hunt {hunt_id}: {len(unique)} leads")
    except Exception as e:  # the hunt reports its own failure in the app
        store.finish_hunt(hunt_id, "error", error=str(e)[:300])
        log(traceback.format_exc())


PAUSE = 2  # seconds between hunts: be gentle with the free map servers
_jobs = queue.Queue()
_worker = [None]
_worker_lock = threading.Lock()


def _loop():
    while True:
        store, hunt_id, city, neighborhood, btype_key, check_sites, source = _jobs.get()
        store.set_hunt_status(hunt_id, "running")
        run(store, hunt_id, city, neighborhood, btype_key, check_sites, source=source)
        time.sleep(PAUSE)


def start(store, city, neighborhood, btype_key, check_sites=True, source="osm"):
    """Queue a hunt. Hunts run one at a time, so a sweep of many types does not hammer the source."""
    catalog.get(btype_key)  # fail fast on an unknown type
    city, neighborhood = city.strip(), neighborhood.strip()
    same = store.active_hunt(city, neighborhood, btype_key, source)
    if same:  # a second click on the button must not queue the same hunt again
        return same
    hunt_id = store.new_hunt(city, neighborhood, btype_key, source=source)
    _jobs.put((store, hunt_id, city, neighborhood, btype_key, check_sites, source))
    with _worker_lock:
        if _worker[0] is None or not _worker[0].is_alive():
            _worker[0] = threading.Thread(target=_loop, daemon=True)
            _worker[0].start()
    return hunt_id


def sweep(store, city, neighborhoods, btype_keys, check_sites=True, cap=40, source="osm"):
    """Several neighbourhoods times several business types, queued in order."""
    places = [n.strip() for n in neighborhoods if n and n.strip()] or [""]
    ids = []
    for n in places:
        for key in btype_keys:
            if len(ids) >= cap:
                return ids
            ids.append(start(store, city, n, key, check_sites, source))
    return ids
