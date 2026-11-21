import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hunter import cities, demo, hunt, messages, osm, overture, pageread, schedule, score, stats  # noqa: E402
from hunter.store import Store  # noqa: E402


def make(st, i, **extra):
    lead = {"source": "osm", "source_id": f"node/{i}", "name": f"Studio {i} Bem", "mobile": f"119888800{i:02d}",
            "instagram": "@s", "street": "R", "neighborhood": "Moema", **extra}
    return st.upsert_lead(hunt.enrich(lead, "pilates"))


class PageRead(unittest.TestCase):
    def test_extracts_whatsapp_instagram_email(self):
        html = '''<a href="https://wa.me/5511988887777?text=oi">Zap</a>
                  <a href="https://www.instagram.com/p/abc/">post</a>
                  <a href="https://instagram.com/studio.bem">ig</a>
                  <a href="mailto:Contato@Studio.com.br">mail</a>'''
        self.assertEqual(pageread.extract(html),
                         {"mobile": "11988887777", "instagram": "@studio.bem", "email": "contato@studio.com.br"})

    def test_tel_link_and_landline_ignored_as_mobile(self):
        self.assertEqual(pageread.extract('<a href="tel:+55 (11) 97777-6666">'), {"mobile": "11977776666"})
        self.assertEqual(pageread.extract('<a href="tel:(11) 3333-4444">'), {})

    def test_address_alone_answers_without_fetching(self):
        got = pageread.read_lead({"website": "https://wa.me/5511966665555", "mobile": "", "instagram": ""})
        self.assertEqual(got, {"mobile": "11966665555"})

    def test_only_missing_fields_returned(self):
        got = pageread.read_lead({"website": "https://instagram.com/novo", "instagram": "@antigo"})
        self.assertEqual(got, {})

    def test_reads_a_real_page(self):
        class Page(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'<html><a href="https://api.whatsapp.com/send?phone=5511955554444">w</a></html>'
                self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            got = pageread.read_lead({"website": f"http://127.0.0.1:{srv.server_address[1]}/", "mobile": ""})
            self.assertEqual((got["mobile"], got["site_status"]), ("11955554444", "weak"))  # no viewport tag
            report = json.loads(got["audit"])
            self.assertIn("não se ajusta à tela do celular", report["findings"])
            self.assertIn("não usa conexão segura (https)", report["findings"])
        finally:
            srv.shutdown()

    def test_job_reports_progress(self):
        job, applied = pageread.Job(), []
        leads = [{"id": i, "website": f"https://wa.me/55119666655{i:02d}", "mobile": ""} for i in range(5)]
        self.assertTrue(job.start(leads, lambda lead, changes: applied.append(lead["id"])))
        for _ in range(50):
            if not job.snapshot()["running"]:
                break
            time.sleep(0.05)
        snap = job.snapshot()
        self.assertEqual((snap["done"], snap["total"], snap["found"]), (5, 5, 5))
        self.assertEqual(sorted(applied), [0, 1, 2, 3, 4])


class FollowupsAndDashboard(unittest.TestCase):
    def setUp(self):
        self.st = Store(os.path.join(tempfile.mkdtemp(), "t.db"))

    def test_a_new_hunt_keeps_what_was_filled_in_later(self):
        bare = {"source": "osm", "source_id": "node/77", "name": "Salão Luz", "street": "R", "website": ""}
        lid = self.st.upsert_lead(hunt.enrich(dict(bare), "salao"))
        self.st.update_lead(lid, {"mobile": "11999990000", "instagram": "@luz"})
        self.st.upsert_lead(hunt.enrich(dict(bare), "salao"))  # the same business comes back in another hunt
        l = self.st.lead(lid)
        self.assertEqual((l["mobile"], l["instagram"]), ("11999990000", "@luz"))
        self.assertEqual(l["tier"], "A")
        self.assertTrue(any("celular" in r for r in l["reasons"]))

    def test_dates_are_stamped(self):
        a = make(self.st, 1)
        self.st.update_lead(a, {"status": "oi_enviado", "variant": 2})
        l = self.st.lead(a)
        self.assertTrue(l["contacted_at"])
        self.assertEqual(l["variant"], 2)
        self.st.update_lead(a, {"status": "respondeu"})
        self.assertTrue(self.st.lead(a)["replied_at"])

    def test_followup_after_three_days_then_give_up(self):
        now = datetime.now()
        old = (now - timedelta(days=4)).isoformat(timespec="seconds")
        a, b = make(self.st, 1), make(self.st, 2)
        self.st.update_lead(a, {"status": "oi_enviado"}, at=old)
        self.st.update_lead(b, {"status": "oi_enviado"})
        f = self.st.followups(now)
        self.assertEqual([l["id"] for l in f["due"]], [a])
        self.assertEqual(f["waiting"], 1)
        self.st.update_lead(a, {"status": "retorno_enviado"}, at=(now - timedelta(days=5)).isoformat(timespec="seconds"))
        f = self.st.followups(now)
        self.assertEqual(f["due"], [])
        self.assertEqual([l["id"] for l in f["give_up"]], [a])

    def test_dashboard_reply_rate_per_variant(self):
        for i in range(4):
            lid = make(self.st, i)
            self.st.update_lead(lid, {"status": "oi_enviado", "variant": i % 2})
        self.st.update_lead(1, {"status": "respondeu"})
        self.st.update_lead(1, {"status": "previa_enviada"})
        d = self.st.dashboard()
        self.assertEqual(d["funnel"], {"sent": 4, "replied": 1, "preview": 1, "call": 0, "closed": 0})
        by = {r["key"]: r for r in d["by_variant"]}
        self.assertEqual((by[0]["sent"], by[0]["replied"], by[0]["rate"]), (2, 1, 50))
        self.assertEqual((by[1]["sent"], by[1]["replied"], by[1]["rate"]), (2, 0, 0))

    def test_hot_neighborhoods_count_only_uncontacted(self):
        a = make(self.st, 1)
        make(self.st, 2)
        self.st.update_lead(a, {"status": "oi_enviado"})
        self.assertEqual(self.st.dashboard()["hot"], [{"neighborhood": "Moema", "n": 1, "a": 1}])  # pilates, mobile, IG: 85

    def test_migration_adds_columns_to_an_old_database(self):
        import sqlite3
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE leads (id INTEGER PRIMARY KEY, source TEXT, source_id TEXT, name TEXT, status TEXT DEFAULT 'novo')")
        db.commit(); db.close()
        st = Store(path)
        cols = {r[1] for r in st.db.execute("PRAGMA table_info(leads)")}
        self.assertTrue({"contacted_at", "followup_at", "replied_at", "email"} <= cols)

    def test_followup_text_never_pushes(self):
        for i in range(2):
            t = messages.followup(i).lower()
            self.assertTrue("não volto" in t or "não insisto" in t)


class Sweep(unittest.TestCase):
    def setUp(self):
        self.st = Store(os.path.join(tempfile.mkdtemp(), "t.db"))
        self.real_run, self.real_pause = hunt.run, hunt.PAUSE
        hunt.PAUSE = 0

    def tearDown(self):
        self.wait_all_done()  # nothing of this test may still be in the shared queue
        hunt.run, hunt.PAUSE = self.real_run, self.real_pause

    def wait_all_done(self):
        for _ in range(200):
            if all(h["status"] in ("done", "error") for h in self.st.hunts()):
                return
            time.sleep(0.02)
        self.fail("hunts did not finish")

    def test_sweep_queues_every_combination_and_runs_one_at_a_time(self):
        calls, running, peak = [], [0], [0]

        def fake_run(store, hunt_id, city, neighborhood, btype, check_sites=True, log=print, source="osm"):
            running[0] += 1
            peak[0] = max(peak[0], running[0])
            calls.append((neighborhood, btype))
            time.sleep(0.02)
            store.finish_hunt(hunt_id, "done", found=0)
            running[0] -= 1

        hunt.run = fake_run
        ids = hunt.sweep(self.st, "São Paulo", ["Moema", " Tatuapé ", ""], ["academia", "salao"])
        self.assertEqual(len(ids), 4)
        self.wait_all_done()
        self.assertEqual(sorted(calls), sorted([("Moema", "academia"), ("Moema", "salao"),
                                                ("Tatuapé", "academia"), ("Tatuapé", "salao")]))
        self.assertEqual(peak[0], 1)

    def test_no_neighbourhood_means_the_whole_city(self):
        seen = []
        hunt.run = lambda store, hid, city, n, bt, *a, **k: (seen.append(n), store.finish_hunt(hid, "done"))
        hunt.sweep(self.st, "SP", ["", "  "], ["academia"])
        self.wait_all_done()
        self.assertEqual(seen, [""])

    def test_second_click_does_not_queue_the_same_hunt_again(self):
        gate = threading.Event()
        hunt.run = lambda store, hid, *a, **k: (gate.wait(2), store.finish_hunt(hid, "done"))
        first = hunt.start(self.st, "São Paulo", "", "barbearia")
        again = hunt.start(self.st, " São Paulo ", "", "barbearia")
        other = hunt.start(self.st, "São Paulo", "", "salao")
        gate.set()
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertEqual(len(self.st.hunts()), 2)

    def test_restart_drops_hunts_left_half_done(self):
        self.st.new_hunt("SP", "", "academia")
        done = self.st.new_hunt("SP", "", "salao")
        self.st.finish_hunt(done, "done")
        self.assertEqual(self.st.clear_stale_hunts(), 1)
        self.assertEqual([h["id"] for h in self.st.hunts()], [done])

    def test_cap(self):
        hunt.run = lambda store, hid, *a, **k: store.finish_hunt(hid, "done")
        self.assertEqual(len(hunt.sweep(self.st, "SP", ["a", "b", "c"], ["academia", "salao"], cap=5)), 5)


def feature(i, tax="barber", basic="personal_or_beauty_service", phones=("+5511977771234",), websites=(), socials=(),
            lat=-23.55, lon=-46.63, confidence=0.9):
    return {"id": f"ov{i}", "type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"names": {"primary": f"Barbearia {i}"}, "basic_category": basic,
                           "taxonomy": {"primary": tax}, "phones": list(phones), "websites": list(websites),
                           "socials": list(socials), "emails": ["a@b.com"], "confidence": confidence,
                           "addresses": [{"freeform": "Rua A, 10", "locality": "São Paulo", "postcode": "01000-000"}]}}


BOX = (-24.0, -47.0, -23.0, -46.0)


class OvertureSource(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "places.db")
        self.file = os.path.join(self.dir, "sp.geojsonl")
        feats = [
            feature(1, websites=["https://barbearia1.com.br"]),                     # mobile, real site
            feature(2, websites=["http://www.facebook.com.br/"], socials=["https://www.facebook.com/123"]),
            feature(3, phones=["+551133334444"]),                                   # landline only
            feature(4, socials=["https://www.instagram.com/barba4/"]),
            feature(5, confidence=0.2),                                             # too doubtful
            feature(6, tax="dental_clinic", basic="dental_clinic"),
            feature(7, lat=-10.0),                                                  # outside the box
        ]
        with open(self.file, "w", encoding="utf-8") as f:
            for x in feats:
                f.write("\x1e" + json.dumps(x) + "\n")
        self.loaded = overture.load_file(self.file, BOX, "São Paulo", self.db)

    def test_file_is_loaded_and_region_is_remembered(self):
        self.assertEqual(self.loaded, 7)
        self.assertTrue(overture.covered((-23.6, -46.7, -23.5, -46.6), self.db))
        self.assertFalse(overture.covered((-25.5, -49.4, -25.3, -49.2), self.db))  # Curitiba is not loaded
        self.assertEqual(overture.count(self.db), 7)

    def test_search_ranks_reachable_and_siteless_first(self):
        leads, total = overture.search("barbearia", BOX, "São Paulo", db_path=self.db)
        self.assertEqual(total, 4)  # 5 is too doubtful, 6 is a dentist, 7 is outside
        names = [l["name"] for l in leads]
        self.assertEqual(names[-1], "Barbearia 3")           # landline goes last
        self.assertEqual(names[-2], "Barbearia 1")           # mobile but already has a real site
        self.assertEqual(set(names[:2]), {"Barbearia 2", "Barbearia 4"})

    def test_lead_fields(self):
        leads, _ = overture.search("barbearia", BOX, "São Paulo", "Moema", db_path=self.db)
        by = {l["name"]: l for l in leads}
        self.assertEqual(by["Barbearia 4"]["instagram"], "@barba4")
        self.assertEqual(by["Barbearia 4"]["mobile"], "11977771234")
        self.assertEqual(by["Barbearia 2"]["facebook"], "https://www.facebook.com/123")
        self.assertEqual(score.site_state(by["Barbearia 2"]["website"], ""), "social")
        self.assertEqual((by["Barbearia 2"]["neighborhood"], by["Barbearia 2"]["email"]), ("Moema", "a@b.com"))

    def test_basic_category_mapping(self):
        leads, total = overture.search("dentista", BOX, "São Paulo", db_path=self.db)
        self.assertEqual((total, leads[0]["name"]), (1, "Barbearia 6"))

    def test_missing_tool_is_said_plainly(self):
        real = overture.CLI
        overture.CLI = os.path.join(self.dir, "nope.exe")
        try:
            with self.assertRaises(osm.SourceError):
                overture.download(BOX, "Curitiba", self.db)
        finally:
            overture.CLI = real

    def test_hunt_skips_a_business_already_known_by_its_mobile(self):
        st = Store(os.path.join(self.dir, "leads.db"))
        known = make(st, 1, mobile="11977771234")
        real_geo, real_search, real_cov = osm.geocode, overture.search, overture.covered
        osm.geocode = lambda city, n="": {"label": city, "area_id": None, "bbox": BOX}
        overture.covered = lambda bbox, db_path=None: True
        overture.search = lambda key, bbox, city, n="", **k: real_search(key, bbox, city, n, db_path=self.db)
        try:
            hid = st.new_hunt("São Paulo", "", "barbearia", source="overture")
            hunt.run(st, hid, "São Paulo", "", "barbearia", check_sites=False, log=lambda *a: None, source="overture")
        finally:
            osm.geocode, overture.search, overture.covered = real_geo, real_search, real_cov
        h = st.hunt(hid)
        self.assertEqual(h["status"], "done")
        got = st.leads(hid, limit=50)
        self.assertIn(known, [l["id"] for l in got])                 # the known one is linked, not duplicated
        self.assertEqual(sum(1 for l in got if l["mobile"] == "11977771234"), 1)
        self.assertTrue(any(l["source"] == "overture" and l["name"] == "Barbearia 3" for l in got))


class SiteAudit(unittest.TestCase):
    GOOD = ('<html><head><title>Studio Bem</title><meta name="viewport" content="width=device-width"></head>'
            '<body><a href="https://wa.me/5511999990000">WhatsApp</a>© 2026</body></html>')

    def test_a_good_page_gets_full_marks(self):
        self.assertEqual(pageread.audit(self.GOOD, "https://studiobem.com.br/", 0.8, year=2026), {"grade": 100, "findings": []})

    def test_every_problem_is_named_in_plain_words(self):
        r = pageread.audit("<html><body>Copyright 2019</body></html>", "http://velho.com.br/", 4.2, year=2026)
        self.assertEqual(r["grade"], 0)
        self.assertEqual(len(r["findings"]), 6)
        self.assertIn("o rodapé parou em 2019", r["findings"])
        self.assertIn("demorou 4,2 segundos para abrir", r["findings"])


class AbVerdict(unittest.TestCase):
    def test_too_early(self):
        v = stats.verdict([{"key": 0, "sent": 12, "replied": 6}, {"key": 1, "sent": 40, "replied": 4}])
        self.assertEqual((v["level"], v["winner"]), ("early", None))

    def test_real_difference(self):
        v = stats.verdict([{"key": 0, "sent": 100, "replied": 40}, {"key": 1, "sent": 100, "replied": 15}])
        self.assertEqual((v["level"], v["winner"]), ("strong", 0))

    def test_tie(self):
        v = stats.verdict([{"key": 0, "sent": 100, "replied": 21}, {"key": 1, "sent": 100, "replied": 20}])
        self.assertEqual((v["level"], v["winner"]), ("tie", None))

    def test_one_variation_only(self):
        self.assertEqual(stats.verdict([{"key": 0, "sent": 50, "replied": 5}])["level"], "none")


class SuppressionAndFronts(unittest.TestCase):
    def setUp(self):
        self.st = Store(os.path.join(tempfile.mkdtemp(), "t.db"))

    def test_a_blocked_number_stays_out_even_from_a_new_source(self):
        a = make(self.st, 1, mobile="11977770001")
        self.assertEqual(self.st.suppress("11977770001", "pediu"), 1)
        self.assertEqual(self.st.lead(a)["status"], "descartado")
        again = self.st.upsert_lead(hunt.enrich({"source": "overture", "source_id": "ov9", "name": "Outro Nome",
                                                 "mobile": "11977770001", "street": "R"}, "salao"))
        self.assertEqual(self.st.lead(again)["status"], "descartado")
        self.assertTrue(self.st.is_suppressed("11977770001"))
        self.assertFalse(self.st.is_suppressed("11977770002"))

    def test_fronts_and_today(self):
        h1 = self.st.new_hunt("Curitiba, PR", "", "pilates", status="done")
        ids = [self.st.upsert_lead(hunt.enrich({"source": "osm", "source_id": f"n{i}", "name": f"S {i}",
                                                "mobile": f"419888800{i:02d}", "instagram": "@s", "street": "R"}, "pilates"), h1)
               for i in range(3)]
        self.st.update_lead(ids[0], {"status": "oi_enviado"})
        self.st.update_lead(ids[0], {"status": "respondeu"})
        self.st.update_lead(ids[1], {"status": "oi_enviado"})
        fronts = self.st.campaigns()
        self.assertEqual(len(fronts), 1)
        f = fronts[0]
        self.assertEqual((f["city"], f["btype"], f["total"], f["sent"], f["replied"], f["closed"], f["active"]),
                         ("Curitiba, PR", "pilates", 3, 2, 1, 0, True))
        self.assertEqual(self.st.today()["sent_today"], 2)

    def test_a_front_goes_quiet_after_two_days(self):
        h1 = self.st.new_hunt("Recife, PE", "", "salao", status="done")
        lid = self.st.upsert_lead(hunt.enrich({"source": "osm", "source_id": "n1", "name": "S", "mobile": "81988880001"}, "salao"), h1)
        old = (datetime.now() - timedelta(days=3)).isoformat(timespec="seconds")
        self.st.update_lead(lid, {"status": "oi_enviado"}, at=old)
        self.assertFalse(self.st.campaigns()[0]["active"])


class Demo(unittest.TestCase):
    def test_seed_fills_the_whole_funnel_with_invented_data(self):
        st = Store(os.path.join(tempfile.mkdtemp(), "demo.db"))
        self.assertEqual(demo.seed(st, n=132), 132)
        leads = st.leads(limit=1000)
        self.assertEqual(len(leads), 132)
        self.assertTrue(all(l["source"] == "demo" for l in leads))
        self.assertTrue(all(l["mobile"] == "" or l["mobile"][2:7] == "90000" for l in leads))
        d = st.dashboard()
        self.assertGreater(d["funnel"]["sent"], 40)
        self.assertGreater(d["funnel"]["closed"], 0)
        self.assertGreaterEqual(len(st.campaigns()), 6)


class Schedule(unittest.TestCase):
    def setUp(self):
        self.st = Store(os.path.join(tempfile.mkdtemp(), "t.db"))
        for btype, n in (("barbearia", 10), ("dentista", 10)):
            hid = self.st.new_hunt("São Paulo, SP", "", btype, status="done")
            for i in range(n):
                self.st.upsert_lead(hunt.enrich({"source": "osm", "source_id": f"{btype}{i}", "name": f"{btype} {i}",
                                                 "mobile": f"1198{abs(hash(btype)) % 1000:03d}{i:04d}", "street": "R"}, btype), hid)
            self.st.finish_hunt(hid, "done")

    def test_a_day_is_reserved_with_the_kinds_alternating(self):
        r = schedule.schedule_day(self.st, "sao paulo", ["barbearia", "dentista"], "2026-11-22", 12, 18, 3)
        self.assertEqual((r["status"], r["added"], r["short"], r["count"]), ("ok", 18, 0, 18))
        self.assertEqual([b["label"] for b in r["batches"]], ["12h", "13h", "14h", "15h", "16h", "17h"])
        kinds = [self.st.lead(l["id"])["btype"] for b in r["batches"] for l in b["leads"]][:4]
        self.assertEqual(kinds, ["barbearia", "dentista", "barbearia", "dentista"])
        self.assertTrue(all(self.st.lead(l["id"])["status"] == "na_fila" for b in r["batches"] for l in b["leads"]))

    def test_two_days_never_share_a_lead(self):
        a = schedule.schedule_day(self.st, "São Paulo", ["barbearia"], "2026-11-22", 12, 14, 3)
        b = schedule.schedule_day(self.st, "São Paulo", ["barbearia"], "2026-11-23", 12, 14, 3)
        ids_a = {l["id"] for x in a["batches"] for l in x["leads"]}
        ids_b = {l["id"] for x in b["batches"] for l in x["leads"]}
        self.assertEqual((len(ids_a), len(ids_b)), (6, 4))  # only 10 barbers exist
        self.assertFalse(ids_a & ids_b)
        self.assertEqual(b["short"], 2)

    def test_greeting_follows_the_scheduled_hour(self):
        r = schedule.schedule_day(self.st, "São Paulo", ["barbearia"], "2026-11-22", 9, 10, 4)
        g = [l["greeting"] for l in r["batches"][0]["leads"]]
        self.assertIn("bom dia", g[3])

    def test_freeing_a_day_returns_leads_to_new(self):
        r = schedule.schedule_day(self.st, "São Paulo", ["dentista"], "2026-11-22", 12, 13, 3)
        first = r["batches"][0]["leads"][0]["id"]
        self.st.update_lead(first, {"status": "oi_enviado"})
        self.assertEqual(self.st.unschedule("2026-11-22"), 3)
        self.assertEqual(self.st.lead(first)["status"], "oi_enviado")  # what was done stays done
        self.assertEqual(sum(1 for l in self.st.leads(limit=100) if l["status"] == "na_fila"), 0)

    def test_an_unhunted_kind_starts_a_hunt_first(self):
        started = []
        real = hunt.start
        hunt.start = lambda store, city, n, b, check=True, source="osm": started.append((city, b, source)) or 99
        try:
            r = schedule.schedule_day(self.st, "São Paulo", ["barbearia", "pilates"], "2026-11-22", 12, 18, 3)
        finally:
            hunt.start = real
        self.assertEqual(r["status"], "hunting")
        self.assertEqual(started, [("São Paulo, SP", "pilates", "overture")])

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            schedule.schedule_day(self.st, "Sao Paulho", ["barbearia"], "2026-11-22", 12, 18, 3)
        with self.assertRaises(ValueError):
            schedule.schedule_day(self.st, "São Paulo", ["barbearia"], "2026-11-22", 18, 12, 3)


class MoneyFirst(unittest.TestCase):
    def test_revenue_per_hour_and_waiting(self):
        st = Store(os.path.join(tempfile.mkdtemp(), "t.db"))
        a, b = make(st, 1), make(st, 2)
        two_days_ago = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
        st.update_lead(a, {"status": "oi_enviado"}, at=two_days_ago)
        st.update_lead(a, {"status": "fechado", "deal_value": 600})
        st.update_lead(b, {"status": "oi_enviado"}, at=two_days_ago)
        st.update_lead(b, {"status": "respondeu"}, at=two_days_ago)
        d = st.dashboard()
        self.assertEqual(d["money"]["revenue"], 600)
        self.assertEqual(d["money"]["hours"], 2)
        self.assertEqual(d["money"]["per_hour"], 300)
        self.assertEqual([w["id"] for w in d["waiting"]], [b])


class Cities(unittest.TestCase):
    def test_typed_by_ear(self):
        self.assertEqual(cities.canonical("sao paulo"), ("São Paulo, SP", None))
        self.assertEqual(cities.canonical("  SÃO PAULO , sp "), ("São Paulo, SP", None))
        self.assertEqual(cities.canonical("curitiba"), ("Curitiba, PR", None))
        self.assertEqual(cities.canonical("Belo Horizonte - MG"), ("Belo Horizonte, MG", None))
        self.assertEqual(cities.canonical("florianopolis/sc"), ("Florianópolis, SC", None))

    def test_same_name_in_several_states_must_be_picked(self):
        name, problem = cities.canonical("bom jesus")
        self.assertIsNone(name)
        self.assertIn("mais de uma", problem)
        self.assertEqual(cities.canonical("Bom Jesus, PI")[0], "Bom Jesus, PI")

    def test_unknown_city(self):
        name, problem = cities.canonical("Sao Paulho")
        self.assertIsNone(name)
        self.assertIn("Não achei", problem)

    def test_the_list_is_the_whole_country(self):
        full, _ = cities.load()
        self.assertGreater(len(full), 5500)


class ScoreBlocks(unittest.TestCase):
    def test_four_blocks_add_up(self):
        lead = {"btype": "dentista", "website": "", "mobile": "11999990000", "instagram": "@x", "facebook": "f", "email": "e"}
        pts, tier, reasons = score.score(lead)
        self.assertEqual((pts, tier), (100, "A"))
        self.assertEqual(len([r for r in reasons if r.startswith("+")]), 4)

    def test_potential_changes_the_tier(self):
        base = {"website": "", "mobile": "11999990000"}
        self.assertEqual(score.score({**base, "btype": "dentista"})[0], 90)
        self.assertEqual(score.score({**base, "btype": "padaria"})[0], 70)
        self.assertEqual(score.score({**base, "btype": "padaria"})[1], "B")

    def test_checked_by_hand_gives_no_points(self):
        a = score.score({"btype": "salao", "website": "", "mobile": "11999990000", "source": "manual"})
        b = score.score({"btype": "salao", "website": "", "mobile": "11999990000", "source": "osm"})
        self.assertEqual(a[0], b[0])


class WeakSite(unittest.TestCase):
    def test_viewport_detection(self):
        self.assertTrue(pageread.mobile_ready('<meta name="viewport" content="width=device-width">'))
        self.assertTrue(pageread.mobile_ready("<META content='x' NAME='viewport'>"))
        self.assertFalse(pageread.mobile_ready("<html><head><title>x</title></head></html>"))

    def test_weak_site_scores_as_a_lead_and_changes_the_pitch(self):
        lead = {"website": "http://x.com.br", "site_status": "weak", "mobile": "11999990000", "instagram": "@x", "street": "R"}
        pts, tier, reasons = score.score(lead)
        self.assertGreaterEqual(pts, 55)
        self.assertTrue(any("celular" in r for r in reasons))
        self.assertIn("celular", messages.step2(True, 0, weak_site=True))
        self.assertNotIn("senti falta de um site", messages.step2(True, 0, weak_site=True))

    def test_dead_site_is_not_relabelled(self):
        self.assertNotIn("site_status", pageread.read_lead({"website": "https://wa.me/5511999990000", "site_status": "dead", "mobile": "x"}))


class NewApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server
        server.store = Store(os.path.join(tempfile.mkdtemp(), "api.db"))
        cls.a = make(server.store, 1, website="https://wa.me/5511944443333", mobile="")
        make(server.store, 2)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.srv.server_address[1]
        server.PORT = cls.port
        cls.server = server
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def call(self, path, data=None, method=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                     data=json.dumps(data).encode() if data is not None else None,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def test_enrich_one_lead_fills_mobile_and_rescores(self):
        before = self.call(f"/api/leads/{self.a}")
        after = self.call(f"/api/leads/{self.a}/enrich", {}, "POST")
        self.assertEqual(after["enriched"], ["mobile"])
        self.assertEqual(after["mobile"], "11944443333")
        self.assertGreater(after["score"], before["score"])
        self.assertTrue(any("página lida" in e["what"] for e in after["events"]))

    def test_dashboard_followups_and_brief(self):
        self.assertIn("funnel", self.call("/api/dashboard"))
        self.assertEqual(set(self.call("/api/followups")), {"due", "give_up", "waiting"})
        lead = self.call("/api/leads")[0]
        self.assertIn("Gerar a prévia", lead["brief"])
        self.assertIn(lead["name"], lead["brief"])
        self.assertIn("não", lead["followup"])

    def test_sweep_needs_a_type(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.call("/api/sweeps", {"city": "São Paulo", "types": []}, "POST")
        self.assertEqual(cm.exception.code, 400)

    def test_sweep_refuses_an_unknown_city(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.call("/api/sweeps", {"city": "Sao Paulho", "types": ["academia"]}, "POST")
        self.assertEqual(cm.exception.code, 400)
        self.assertIn("Não achei", json.loads(cm.exception.read())["error"])


if __name__ == "__main__":
    unittest.main()
