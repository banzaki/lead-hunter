"""OCTA lead hunter: local web app. Run:  python server.py   then open http://127.0.0.1:4390

Local only on purpose: the database holds business contact data, so the app binds to 127.0.0.1
and is never deployed.
"""
import csv
from datetime import datetime
import io
import json
import os
import re
import sys
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from hunter import catalog, cities, demo, hunt, messages, osm, overture, pageread, phones, plan, schedule, score, sitecheck, stats
from hunter.store import STATUSES, Store

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "web")
# DEMO=1 shows the app with invented businesses, read-only, on its own database and port.
DEMO = os.environ.get("DEMO") == "1"
DB_PATH = os.environ.get("LEADS_DB", os.path.join(ROOT, "data", "demo.db" if DEMO else "leads.db"))
PORT = int(os.environ.get("PORT", "4391" if DEMO else "4390"))

store = None  # set in main() or by tests
enrich_job = pageread.Job()


def lead_view(l):
    """A lead as the app shows it: public data, contact links and the messages ready to send."""
    name = l.get("short_name") or l["name"]
    oi = messages.greeting(name, l.get("article", "do"), l.get("variant", 0))
    q = quote(f"{l['name']} {l.get('neighborhood','')} {l.get('city','')}".strip())
    out = dict(l)
    out.update({
        "phone_pretty": phones.pretty(l.get("mobile") or (l.get("phones") or "").split(";")[0]),
        "greeting": oi,
        "wa_greeting": phones.wa_link(l.get("mobile", ""), oi),
        "step2": messages.step2(bool(l.get("instagram")), l.get("variant", 0),
                                weak_site=score.site_state(l.get("website"), l.get("site_status")) == "weak"),
        "instagram_url": f"https://www.instagram.com/{l['instagram'].lstrip('@')}/" if l.get("instagram") else "",
        "maps_url": l.get("maps_url") or f"https://www.google.com/maps/search/?api=1&query={q}",
        "search_url": f"https://www.google.com/search?q={q}+instagram",
        "osm_url": f"https://www.openstreetmap.org/{l['source_id']}" if l.get("source") == "osm" else "",
        "site_state": score.site_state(l.get("website"), l.get("site_status")),
    })
    back = messages.followup(l.get("variant", 0))
    out["followup"] = back
    out["wa_followup"] = phones.wa_link(l.get("mobile", ""), back)
    out["wa_step2"] = phones.wa_link(l.get("mobile", ""), out["step2"])
    out["brief"] = preview_brief(l)
    try:
        out["audit"] = json.loads(l.get("audit") or "null")
    except ValueError:
        out["audit"] = None
    if DEMO:  # invented numbers must never open a real chat
        out["wa_greeting"] = out["wa_step2"] = out["wa_followup"] = ""
    return out


def preview_brief(l):
    """What the preview generator needs, as text to paste into the preview generator."""
    label = catalog.CATALOG.get(l.get("btype"), ("",))[0]
    lines = [
        "Lead respondeu SIM. Gerar a prévia no nível da versão Clube, só com dado público.",
        f"Nome: {l['name']}",
        f"Nome curto: {l.get('short_name') or l['name']}",
        f"Ramo: {label or l.get('btype', '')}",
        f"Bairro e cidade: {', '.join(x for x in (l.get('neighborhood'), l.get('city')) if x)}",
        f"Endereço: {l.get('street') or 'a confirmar com o dono'}",
        f"WhatsApp: {phones.pretty(l.get('mobile', '')) or 'a confirmar com o dono'}",
        f"Instagram: {l.get('instagram') or 'não encontrado'}",
        f"Horário: {l.get('opening_hours') or 'a confirmar com o dono'}",
        f"Site atual: {l.get('website') or 'não tem'}",
    ]
    if l.get("notes"):
        lines.append(f"Anotações: {l['notes']}")
    return "\n".join(lines)


def apply_enrichment(lead, changes):
    """Save what the business's own page gave us, then score again."""
    store.update_lead(lead["id"], changes)
    fresh = store.lead(lead["id"])
    pts, tier, reasons = score.score(fresh)
    store.rescore(lead["id"], pts, tier, reasons)
    store.add_event(lead["id"], "página lida: achou " + ", ".join(sorted(changes)))


class Handler(SimpleHTTPRequestHandler):
    server_version = "octa-lead-hunter"

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            sys.stderr.write("%s\n" % (fmt % args))

    # helpers -------------------------------------------------------------
    def send_json(self, data, status=HTTPStatus.OK):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError:
            return None

    def fail(self, msg, status=HTTPStatus.BAD_REQUEST):
        self.send_json({"error": msg}, status)

    def same_origin(self):
        """Reject writes from other sites (a page elsewhere cannot drive this local app)."""
        origin = self.headers.get("Origin")
        return origin is None or origin in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")

    # routes ----------------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        qs = {k: v[0] for k, v in parse_qs(u.query).items()}
        p = u.path
        if not p.startswith("/api/"):
            return super().do_GET()
        if p == "/api/meta":
            return self.send_json({"types": catalog.listing(), "statuses": STATUSES,
                                   "attribution": osm.ATTRIBUTION + " · " + overture.ATTRIBUTION, "stats": store.stats(), "demo": DEMO, "sources": [
                {"key": "overture", "label": "Overture Maps (grátis, a mais completa)", "ready": overture.ready(),
                 "places": overture.count()},
                {"key": "osm", "label": "OpenStreetMap (grátis)", "ready": True}]})
        if p == "/api/hunts":
            return self.send_json(store.hunts())
        m = re.fullmatch(r"/api/hunts/(\d+)", p)
        if m:
            h = store.hunt(int(m.group(1)))
            return self.send_json(h) if h else self.fail("caçada não existe", HTTPStatus.NOT_FOUND)
        if p == "/api/leads":
            tiers = qs.get("tier", "").split(",") if qs.get("tier") else None
            statuses = qs.get("status", "").split(",") if qs.get("status") else None
            rows = store.leads(int(qs["hunt"]) if qs.get("hunt") else None, tiers, statuses, qs.get("q"))
            return self.send_json([lead_view(l) for l in rows])
        m = re.fullmatch(r"/api/leads/(\d+)", p)
        if m:
            l = store.lead(int(m.group(1)))
            if not l:
                return self.fail("lead não existe", HTTPStatus.NOT_FOUND)
            v = lead_view(l); v["events"] = store.events(l["id"])
            return self.send_json(v)
        if p == "/api/plan":
            rows = store.leads(int(qs["hunt"]) if qs.get("hunt") else None, statuses=["novo", "na_fila"])
            return self.send_json(plan.build(rows, per_hour=int(qs.get("per_hour", 3)),
                                             start_hour=int(qs.get("start", 12)), end_hour=int(qs.get("end", 18))))
        if p == "/api/schedule":
            day = qs.get("day") or datetime.now().strftime("%Y-%m-%d")
            return self.send_json({**schedule.day_view(store, day), "days": store.scheduled_days()})
        if p == "/api/campaigns":
            labels = {k: v[0] for k, v in catalog.CATALOG.items()}
            rows = store.campaigns()
            for r in rows:
                r["label"] = labels.get(r["btype"], r["btype"])
            return self.send_json(rows)
        if p == "/api/today":
            return self.send_json(store.today())
        if p == "/api/followups":
            f = store.followups()
            return self.send_json({"due": [lead_view(l) for l in f["due"]],
                                   "give_up": [lead_view(l) for l in f["give_up"]], "waiting": f["waiting"]})
        if p == "/api/dashboard":
            d = store.dashboard()
            for row in d["by_variant"]:
                row["text"] = messages.GREETINGS[row["key"] % len(messages.GREETINGS)].format(
                    art="do", art_def="o", name="…", period="bom dia / boa tarde")
            labels = {k: v[0] for k, v in catalog.CATALOG.items()}
            for row in d["by_type"]:
                row["label"] = labels.get(row["key"], row["key"])
            d["ab"] = stats.verdict(d["by_variant"])
            return self.send_json(d)
        if p == "/api/enrich":
            return self.send_json(enrich_job.snapshot())
        if p == "/api/export.csv":
            rows = store.leads(int(qs["hunt"]) if qs.get("hunt") else None)
            buf = io.StringIO()
            cols = ["tier", "score", "name", "short_name", "btype", "neighborhood", "street", "city", "phone_pretty",
                    "instagram", "website", "site_state", "status", "notes", "greeting", "wa_greeting", "maps_url"]
            w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for l in rows:
                w.writerow(lead_view(l))
            body = ("﻿" + buf.getvalue()).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="leads-octa.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        return self.fail("rota não existe", HTTPStatus.NOT_FOUND)

    def do_POST(self):
        if DEMO:
            return self.fail("Demonstração com dados fictícios: somente leitura.", HTTPStatus.FORBIDDEN)
        if not self.same_origin():
            return self.fail("origem recusada", HTTPStatus.FORBIDDEN)
        p = urlparse(self.path).path
        data = self.read_json()
        if data is None:
            return self.fail("JSON inválido")
        if p == "/api/hunts":
            city = (data.get("city") or "").strip()
            btype = data.get("type") or ""
            if not city or btype not in catalog.CATALOG:
                return self.fail("informe a cidade e um tipo de negócio da lista")
            hid = hunt.start(store, city, data.get("neighborhood") or "", btype, bool(data.get("check_sites", True)))
            return self.send_json({"id": hid}, HTTPStatus.ACCEPTED)
        if p == "/api/schedule":
            try:
                out = schedule.schedule_day(store, data.get("city") or "", data.get("types") or [], data.get("day") or "",
                                            int(data.get("start", 12)), int(data.get("end", 18)), int(data.get("per_hour", 3)))
            except (ValueError, TypeError) as e:
                return self.fail(str(e))
            return self.send_json(out)
        if p == "/api/schedule/clear":
            day = data.get("day") or ""
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                return self.fail("Dia inválido.")
            return self.send_json({"freed": store.unschedule(day)})
        if p == "/api/sweeps":
            city = (data.get("city") or "").strip()
            types = [t for t in (data.get("types") or []) if t in catalog.CATALOG]
            if not types:
                return self.fail("Marque ao menos um tipo de negócio.")
            city, problem = cities.canonical(city)
            if problem:
                return self.fail(problem)
            source = "overture" if data.get("source") == "overture" else "osm"
            if source == "overture" and not overture.ready():
                return self.fail("Falta instalar a ferramenta do Overture. O README explica, em 'Overture como fonte'.")
            ids = hunt.sweep(store, city, data.get("neighborhoods") or [], types, bool(data.get("check_sites", True)),
                             source=source)
            return self.send_json({"ids": ids}, HTTPStatus.ACCEPTED)
        if p == "/api/enrich":
            leads = store.to_enrich(int(data["hunt"]) if data.get("hunt") else None)
            if not leads:
                return self.send_json({"started": False, "total": 0})
            started = enrich_job.start(leads, apply_enrichment)
            return self.send_json({"started": started, "total": len(leads)}, HTTPStatus.ACCEPTED)
        m = re.fullmatch(r"/api/leads/(\d+)/suppress", p)
        if m:
            l = store.lead(int(m.group(1)))
            if not l:
                return self.fail("lead não existe", HTTPStatus.NOT_FOUND)
            if l.get("mobile"):
                store.suppress(l["mobile"], "pediu para não ser contatado")
            else:
                store.update_lead(l["id"], {"status": "descartado"})
            v = lead_view(store.lead(l["id"]))
            v["events"] = store.events(l["id"])
            return self.send_json(v)
        m = re.fullmatch(r"/api/leads/(\d+)/enrich", p)
        if m:
            l = store.lead(int(m.group(1)))
            if not l:
                return self.fail("lead não existe", HTTPStatus.NOT_FOUND)
            changes = pageread.read_lead(l)
            if changes:
                apply_enrichment(l, changes)
            v = lead_view(store.lead(l["id"]))
            v["events"] = store.events(l["id"])
            v["enriched"] = sorted(changes)
            return self.send_json(v)
        m = re.fullmatch(r"/api/leads/(\d+)/check-site", p)
        if m:
            l = store.lead(int(m.group(1)))
            if not l:
                return self.fail("lead não existe", HTTPStatus.NOT_FOUND)
            store.update_lead(l["id"], {"site_status": sitecheck.check(l.get("website"))})
            return self.send_json(lead_view(self._rescore(l["id"])))
        return self.fail("rota não existe", HTTPStatus.NOT_FOUND)

    def do_PATCH(self):
        if DEMO:
            return self.fail("Demonstração com dados fictícios: somente leitura.", HTTPStatus.FORBIDDEN)
        if not self.same_origin():
            return self.fail("origem recusada", HTTPStatus.FORBIDDEN)
        m = re.fullmatch(r"/api/leads/(\d+)", urlparse(self.path).path)
        data = self.read_json()
        if not m or data is None:
            return self.fail("pedido inválido")
        try:
            l = store.update_lead(int(m.group(1)), data)
        except ValueError as e:
            return self.fail(str(e))
        if not l:
            return self.fail("lead não existe", HTTPStatus.NOT_FOUND)
        if {"mobile", "instagram", "website", "site_status"} & set(data):
            if "mobile" in data:
                n = phones.normalize(data["mobile"]) or ""
                store.update_lead(l["id"], {"mobile": n})
            l = self._rescore(l["id"])
        v = lead_view(l); v["events"] = store.events(l["id"])
        return self.send_json(v)

    def _rescore(self, lead_id):
        l = store.lead(lead_id)
        pts, tier, reasons = score.score(l)
        store.rescore(lead_id, pts, tier, reasons)
        return store.lead(lead_id)


def main():
    global store
    store = Store(DB_PATH)
    store.clear_stale_hunts()
    if DEMO and not store.leads(limit=1):
        demo.seed(store)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"OCTA lead hunter: http://127.0.0.1:{PORT}  (database: {DB_PATH})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
