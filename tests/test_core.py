import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hunter import catalog, hunt, messages, osm, phones, plan, score  # noqa: E402
from hunter.importer import guess_type, row_to_lead  # noqa: E402
from hunter.store import Store  # noqa: E402


class Phones(unittest.TestCase):
    def test_mobile_with_country_code(self):
        self.assertEqual(phones.normalize("+55 11 98537-6759"), "11985376759")
        self.assertTrue(phones.is_mobile("11985376759"))

    def test_landline(self):
        n = phones.normalize("(11) 3456-7890")
        self.assertEqual(n, "1134567890")
        self.assertFalse(phones.is_mobile(n))
        self.assertEqual(phones.wa_link(n, "oi"), "")

    def test_garbage(self):
        self.assertIsNone(phones.normalize("123"))

    def test_best_picks_mobile(self):
        nums, mobile = phones.best(["(11) 3456-7890; (11) 99999-0000"])
        self.assertEqual(mobile, "11999990000")
        self.assertEqual(len(nums), 2)

    def test_wa_link_encodes_text(self):
        url = phones.wa_link("11999990000", "Oi, tudo bem? É do Team Dario?")
        self.assertTrue(url.startswith("https://wa.me/5511999990000?text=Oi%2C"))


class Scoring(unittest.TestCase):
    def test_best_lead_is_tier_a(self):
        pts, tier, reasons = score.score({"website": "", "mobile": "11999990000", "phones": "11999990000",
                                          "instagram": "@x", "opening_hours": "Mo-Fr", "street": "Rua A 1"})
        self.assertEqual(tier, "A")
        self.assertGreaterEqual(pts, 75)
        self.assertTrue(any("sem site" in r for r in reasons))

    def test_working_site_is_capped(self):
        pts, tier, _ = score.score({"website": "https://x.com.br", "site_status": "alive", "mobile": "11999990000",
                                    "instagram": "@x", "street": "Rua"})
        self.assertLessEqual(pts, 30)
        self.assertEqual(tier, "D")

    def test_instagram_link_counts_as_no_site(self):
        self.assertEqual(score.site_state("https://instagram.com/foo", ""), "social")

    def test_no_contact_is_capped(self):
        pts, tier, _ = score.score({"website": "", "street": "Rua"})
        self.assertLessEqual(pts, 34)
        self.assertEqual(tier, "D")


class Messages(unittest.TestCase):
    def test_short_name(self):
        self.assertEqual(messages.short_name("CT Thai Team Dario"), "Thai Team Dario")
        self.assertEqual(messages.short_name("Academia Fit"), "Academia Fit")
        self.assertEqual(messages.short_name("CT X"), "CT X")  # too short to strip
        self.assertEqual(messages.short_name("Studio Pimenta | Próteses Capilares"), "Studio Pimenta")
        self.assertEqual(messages.short_name("Barbearia do Zé - Moema"), "Barbearia do Zé")

    def test_article_follows_the_name(self):
        self.assertEqual(messages.article_for("Barbearia Don Santi's"), "da")
        self.assertEqual(messages.article_for("Thai Team Dario"), "do")
        self.assertEqual(messages.article_for("A Casa do Bob"), "da")
        self.assertEqual(messages.greeting("A Casa do Bob", "da", 0), "Oi, tudo bem? É da Casa do Bob?")
        self.assertEqual(messages.greeting("Barbearia Don Santi's", "da", 0), "Oi, tudo bem? É da Barbearia Don Santi's?")

    def test_greetings_rotate_and_never_pitch(self):
        seen = {messages.greeting("Team Dario", "do", i) for i in range(4)}
        self.assertEqual(len(seen), 4)
        for g in seen:
            self.assertNotIn("site", g.lower())
            self.assertNotIn("pequeno", g.lower())

    def test_time_of_day_follows_the_clock(self):
        self.assertEqual(messages.greeting("Team Dario", "do", 3, hour=9), "Oi, bom dia! Tudo bem? É do Team Dario?")
        self.assertEqual(messages.greeting("Team Dario", "do", 3, hour=15), "Oi, boa tarde! Tudo bem? É do Team Dario?")
        self.assertEqual(messages.greeting("Team Dario", "do", 3, hour=20), "Oi, boa noite! Tudo bem? É do Team Dario?")

    def test_step2_rules(self):
        for i in range(4):
            s = messages.step2(True, i).lower()
            self.assertIn("graça", s.replace("sem custo", "graça"))
            self.assertNotIn("pequeno", s)


class OsmParsing(unittest.TestCase):
    def test_query_with_area(self):
        q = osm.build_query({"area_id": 3600298285, "bbox": (0, 0, 0, 0)}, catalog.get("academia")["filters"])
        self.assertIn("area(3600298285)", q)
        self.assertIn('nwr(area.a)["leisure"="fitness_centre"];', q)

    def test_query_with_bbox(self):
        q = osm.build_query({"area_id": None, "bbox": (-23.6, -46.7, -23.5, -46.6)}, [(("shop", "bakery"),)])
        self.assertIn('nwr(-23.6,-46.7,-23.5,-46.6)["shop"="bakery"];', q)

    def test_element_to_lead(self):
        el = {"type": "node", "id": 7, "lat": -23.5, "lon": -46.6, "tags": {
            "name": "Academia Fit", "phone": "+55 11 98888-7777", "website": "https://instagram.com/academiafit",
            "addr:street": "Rua A", "addr:housenumber": "10", "addr:suburb": "Moema"}}
        l = osm.to_lead(el, "São Paulo")
        self.assertEqual(l["source_id"], "node/7")
        self.assertEqual(l["mobile"], "11988887777")
        self.assertEqual(l["instagram"], "@academiafit")
        self.assertEqual(l["street"], "Rua A 10")
        self.assertEqual(l["neighborhood"], "Moema")

    def test_nameless_element_is_dropped(self):
        self.assertIsNone(osm.to_lead({"type": "node", "id": 1, "tags": {}}, "SP"))

    def test_instagram_handle(self):
        self.assertEqual(osm.instagram_handle("https://www.instagram.com/ct_thai_team/"), "@ct_thai_team")
        self.assertEqual(osm.instagram_handle("@foo.bar"), "@foo.bar")
        self.assertEqual(osm.instagram_handle("https://www.instagram.com/reel/Cabc123/"), "")
        self.assertEqual(osm.instagram_handle("https://www.instagram.com/p/xyz/", "https://instagram.com/avanti.barber"),
                         "@avanti.barber")


class StoreAndPlan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.st = Store(os.path.join(self.tmp, "t.db"))

    def _lead(self, i, mobile=True, ig=True):
        l = {"source": "osm", "source_id": f"node/{i}", "name": f"Academia {i:02d} Forte",
             "mobile": f"1199999{i:04d}" if mobile else "", "phones": "", "instagram": "@a" if ig else "",
             "street": "Rua", "website": ""}
        return hunt.enrich(l, "academia")

    def test_upsert_keeps_status(self):
        lid = self.st.upsert_lead(self._lead(1))
        self.st.update_lead(lid, {"status": "respondeu", "notes": "quer ver"})
        self.st.upsert_lead(self._lead(1))
        l = self.st.lead(lid)
        self.assertEqual(l["status"], "respondeu")
        self.assertEqual(l["notes"], "quer ver")
        self.assertEqual(len(self.st.events(lid)), 1)

    def test_bad_status_rejected(self):
        lid = self.st.upsert_lead(self._lead(2))
        with self.assertRaises(ValueError):
            self.st.update_lead(lid, {"status": "enviado_por_robo"})

    def test_plan_three_per_hour(self):
        for i in range(25):
            self.st.upsert_lead(self._lead(i))
        p = plan.build(self.st.leads(), per_hour=3, start_hour=12, end_hour=18)
        self.assertEqual(p["count"], 18)
        self.assertEqual([b["label"] for b in p["batches"]], ["12h", "13h", "14h", "15h", "16h", "17h"])
        self.assertTrue(all(len(b["leads"]) == 3 for b in p["batches"]))
        first = p["batches"][0]["leads"]
        self.assertEqual(len({x["greeting"].split()[0] for x in first} | {x["greeting"] for x in first}) > 1, True)
        self.assertTrue(first[0]["wa_greeting"].startswith("https://wa.me/55"))

    def test_plan_skips_contacted_and_unreachable(self):
        a = self.st.upsert_lead(self._lead(1))
        self.st.upsert_lead(self._lead(2, mobile=False, ig=False))
        self.st.update_lead(a, {"status": "oi_enviado"})
        p = plan.build(self.st.leads(statuses=["novo", "na_fila"]))
        self.assertEqual(p["count"], 0)


class Importer(unittest.TestCase):
    def test_row(self):
        row = {"name": "CT Thai Team Dario", "type": "fight (Muay Thai/BJJ)", "neighborhood": "Jardim da Conquista",
               "address": "Tv. Somos Todos Iguais, 629", "phone_whatsapp": "(11) 98537-6759",
               "instagram": "@ct_thai_team", "website": "none found (no site)"}
        l = row_to_lead(row)
        self.assertEqual(l["mobile"], "11985376759")
        self.assertEqual(l["website"], "")
        self.assertEqual(l["source"], "manual")
        self.assertEqual(guess_type(row["type"]), "luta")


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server
        cls.tmp = tempfile.mkdtemp()
        server.store = Store(os.path.join(cls.tmp, "api.db"))
        for i in range(5):
            server.store.upsert_lead(hunt.enrich({"source": "osm", "source_id": f"node/{i}", "name": f"Studio {i} Bem",
                                                  "mobile": f"119888800{i:02d}", "instagram": "@s", "street": "R"}, "pilates"))
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.srv.server_address[1]
        server.PORT = cls.port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}") as r:
            return r.status, r.read()

    def test_meta_and_leads(self):
        s, body = self.get("/api/meta")
        self.assertEqual(s, 200)
        self.assertIn("academia", [t["key"] for t in json.loads(body)["types"]])
        s, body = self.get("/api/leads")
        leads = json.loads(body)
        self.assertEqual(len(leads), 5)
        self.assertTrue(leads[0]["wa_greeting"].startswith("https://wa.me/55"))

    def test_patch_status(self):
        lid = json.loads(self.get("/api/leads")[1])[0]["id"]
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/leads/{lid}", method="PATCH",
                                     data=json.dumps({"status": "oi_enviado"}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            self.assertEqual(json.loads(r.read())["status"], "oi_enviado")

    def test_foreign_origin_refused(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/hunts", method="POST",
                                     data=b"{}", headers={"Origin": "https://evil.example", "Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 403)

    def test_index_served(self):
        s, body = self.get("/")
        self.assertEqual(s, 200)
        self.assertIn(b"Ca\xc3\xa7ador de Leads", body)

    def test_export_csv(self):
        s, body = self.get("/api/export.csv")
        self.assertEqual(s, 200)
        self.assertIn("Studio", body.decode("utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
