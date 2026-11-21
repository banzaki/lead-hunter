"""SQLite storage. One file in data/, never in Git: it holds business contact data (LGPD)."""
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta

from . import score as score_mod

STATUSES = ("novo", "na_fila", "oi_enviado", "retorno_enviado", "respondeu", "previa_enviada", "call", "fechado",
            "sem_resposta", "descartado")
REPLIED = ("respondeu", "previa_enviada", "call", "fechado")

# columns added after the first version; applied to an existing database on start
MIGRATIONS = (("leads", "contacted_at", "TEXT DEFAULT ''"), ("leads", "followup_at", "TEXT DEFAULT ''"),
              ("leads", "replied_at", "TEXT DEFAULT ''"), ("leads", "email", "TEXT DEFAULT ''"),
              ("leads", "rating", "REAL DEFAULT 0"), ("leads", "reviews", "INTEGER DEFAULT 0"),
              ("leads", "maps_url", "TEXT DEFAULT ''"), ("hunts", "source", "TEXT DEFAULT 'osm'"),
              ("leads", "audit", "TEXT DEFAULT ''"), ("leads", "deal_value", "REAL DEFAULT 0"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS hunts (
  id INTEGER PRIMARY KEY,
  city TEXT NOT NULL,
  neighborhood TEXT DEFAULT '',
  btype TEXT NOT NULL,
  place_label TEXT DEFAULT '',
  status TEXT DEFAULT 'queued',
  error TEXT DEFAULT '',
  found INTEGER DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY,
  source TEXT NOT NULL,
  source_id TEXT NOT NULL,
  btype TEXT DEFAULT '',
  name TEXT NOT NULL,
  short_name TEXT DEFAULT '',
  article TEXT DEFAULT 'do',
  street TEXT DEFAULT '',
  neighborhood TEXT DEFAULT '',
  city TEXT DEFAULT '',
  postcode TEXT DEFAULT '',
  phones TEXT DEFAULT '',
  mobile TEXT DEFAULT '',
  website TEXT DEFAULT '',
  site_status TEXT DEFAULT '',
  instagram TEXT DEFAULT '',
  facebook TEXT DEFAULT '',
  opening_hours TEXT DEFAULT '',
  lat REAL, lon REAL,
  score INTEGER DEFAULT 0,
  tier TEXT DEFAULT 'D',
  reasons TEXT DEFAULT '[]',
  status TEXT DEFAULT 'novo',
  notes TEXT DEFAULT '',
  variant INTEGER DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(source, source_id)
);
CREATE TABLE IF NOT EXISTS hunt_leads (
  hunt_id INTEGER NOT NULL,
  lead_id INTEGER NOT NULL,
  PRIMARY KEY (hunt_id, lead_id)
);
CREATE TABLE IF NOT EXISTS schedule (
  lead_id INTEGER PRIMARY KEY,
  day TEXT NOT NULL,
  hour INTEGER NOT NULL,
  position INTEGER NOT NULL,
  variant INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS schedule_day ON schedule (day);
CREATE TABLE IF NOT EXISTS suppressed (
  mobile TEXT PRIMARY KEY,
  at TEXT NOT NULL,
  why TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS usage (
  month TEXT NOT NULL,
  source TEXT NOT NULL,
  n INTEGER DEFAULT 0,
  PRIMARY KEY (month, source)
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  lead_id INTEGER NOT NULL,
  at TEXT NOT NULL,
  what TEXT NOT NULL
);
"""

EDITABLE = {"status", "notes", "short_name", "article", "mobile", "instagram", "website", "site_status", "variant", "email", "audit", "deal_value"}


def now():
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)
            for table, col, decl in MIGRATIONS:
                have = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
                if have and col not in have:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            self.db.commit()

    # hunts -------------------------------------------------------------
    def new_hunt(self, city, neighborhood, btype, status="queued", source="osm"):
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO hunts (city, neighborhood, btype, status, source, created_at) VALUES (?,?,?,?,?,?)",
                (city, neighborhood, btype, status, source, now()))
            self.db.commit()
            return cur.lastrowid

    def active_hunt(self, city, neighborhood, btype, source="osm"):
        """Id of a hunt for the same place, type and source that is still queued or running, if any."""
        with self.lock:
            r = self.db.execute("SELECT id FROM hunts WHERE city=? AND neighborhood=? AND btype=? AND source=? "
                                "AND status IN ('queued','running') ORDER BY id LIMIT 1",
                                (city, neighborhood, btype, source)).fetchone()
        return r["id"] if r else None

    # paid sources ------------------------------------------------------
    def spend(self, source, cap, month=None):
        """Count one request against this month's cap. False (and nothing counted) when the cap is reached."""
        month = month or datetime.now().strftime("%Y-%m")
        with self.lock:
            r = self.db.execute("SELECT n FROM usage WHERE month=? AND source=?", (month, source)).fetchone()
            used = r["n"] if r else 0
            if used >= cap:
                return False
            self.db.execute("INSERT INTO usage (month, source, n) VALUES (?,?,1) "
                            "ON CONFLICT(month, source) DO UPDATE SET n = n + 1", (month, source))
            self.db.commit()
        return True

    def used(self, source, month=None):
        month = month or datetime.now().strftime("%Y-%m")
        with self.lock:
            r = self.db.execute("SELECT n FROM usage WHERE month=? AND source=?", (month, source)).fetchone()
        return r["n"] if r else 0

    def clear_stale_hunts(self):
        """On start nothing can be queued or running: the queue lives in memory. Drop what a restart left behind."""
        with self.lock:
            ids = [r["id"] for r in self.db.execute("SELECT id FROM hunts WHERE status IN ('queued','running')")]
            for i in ids:
                self.db.execute("DELETE FROM hunt_leads WHERE hunt_id=?", (i,))
                self.db.execute("DELETE FROM hunts WHERE id=?", (i,))
            self.db.commit()
        return len(ids)

    def set_hunt_status(self, hunt_id, status):
        with self.lock:
            self.db.execute("UPDATE hunts SET status=? WHERE id=?", (status, hunt_id))
            self.db.commit()

    def finish_hunt(self, hunt_id, status, found=0, error="", place_label=""):
        with self.lock:
            self.db.execute("UPDATE hunts SET status=?, found=?, error=?, place_label=? WHERE id=?",
                            (status, found, error, place_label, hunt_id))
            self.db.commit()

    def hunts(self):
        with self.lock:
            rows = self.db.execute("""
              SELECT h.*, COUNT(hl.lead_id) AS total,
                     SUM(CASE WHEN l.tier='A' THEN 1 ELSE 0 END) AS tier_a,
                     SUM(CASE WHEN l.tier='B' THEN 1 ELSE 0 END) AS tier_b
              FROM hunts h LEFT JOIN hunt_leads hl ON hl.hunt_id=h.id
              LEFT JOIN leads l ON l.id=hl.lead_id
              GROUP BY h.id ORDER BY h.id DESC""").fetchall()
        return [dict(r) for r in rows]

    def hunt(self, hunt_id):
        with self.lock:
            r = self.db.execute("SELECT * FROM hunts WHERE id=?", (hunt_id,)).fetchone()
        return dict(r) if r else None

    # leads -------------------------------------------------------------
    def upsert_lead(self, lead, hunt_id=None):
        """Insert a new lead or refresh its public data; never overwrites the seller's status or notes."""
        fields = ("source", "source_id", "btype", "name", "short_name", "article", "street", "neighborhood",
                  "city", "postcode", "phones", "mobile", "website", "site_status", "instagram", "facebook",
                  "opening_hours", "lat", "lon", "score", "tier", "reasons", "variant", "email",
                  "rating", "reviews", "maps_url")
        defaults = {"lat": None, "lon": None, "score": 0, "variant": 0, "tier": "D", "article": "do",
                    "rating": 0, "reviews": 0}
        values = [lead.get(f, defaults.get(f, "")) for f in fields]
        values[fields.index("reasons")] = json.dumps(lead.get("reasons", []), ensure_ascii=False)
        refresh = ("name", "street", "neighborhood", "city", "postcode", "phones", "website", "facebook",
                   "opening_hours", "lat", "lon", "rating", "reviews", "maps_url")
        with self.lock:
            existing = self.db.execute("SELECT id, mobile, instagram FROM leads WHERE source=? AND source_id=?",
                                       (lead["source"], lead["source_id"])).fetchone()
            if existing:
                sets = ", ".join(f"{f}=?" for f in refresh)
                vals = [values[fields.index(f)] for f in refresh]
                self.db.execute(f"UPDATE leads SET {sets}, updated_at=? WHERE id=?", vals + [now(), existing["id"]])
                lead_id = existing["id"]
                # score again from the merged row: what the seller or the page reader filled in must keep counting
                merged = dict(self.db.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone())
                pts, tier, reasons = score_mod.score(merged)
                self.db.execute("UPDATE leads SET score=?, tier=?, reasons=? WHERE id=?",
                                (pts, tier, json.dumps(reasons, ensure_ascii=False), lead_id))
            else:
                cols = ", ".join(fields) + ", created_at, updated_at"
                qs = ", ".join("?" for _ in fields) + ", ?, ?"
                lead_id = self.db.execute(f"INSERT INTO leads ({cols}) VALUES ({qs})", values + [now(), now()]).lastrowid
                # someone who asked not to be contacted stays out, whatever source brings them back
                mobile = lead.get("mobile")
                if mobile and self.db.execute("SELECT 1 FROM suppressed WHERE mobile=?", (mobile,)).fetchone():
                    self.db.execute("UPDATE leads SET status='descartado', notes='pediu para não ser contatado' WHERE id=?",
                                    (lead_id,))
            if hunt_id:
                self.db.execute("INSERT OR IGNORE INTO hunt_leads (hunt_id, lead_id) VALUES (?,?)", (hunt_id, lead_id))
            self.db.commit()
        return lead_id

    def lead_with_mobile(self, mobile, other_than_source):
        """Id of a lead from another source that has this mobile number, or None."""
        with self.lock:
            r = self.db.execute("SELECT id FROM leads WHERE mobile=? AND source != ? LIMIT 1",
                                (mobile, other_than_source)).fetchone()
        return r["id"] if r else None

    def link(self, hunt_id, lead_id):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO hunt_leads (hunt_id, lead_id) VALUES (?,?)", (hunt_id, lead_id))
            self.db.commit()

    def lead(self, lead_id):
        with self.lock:
            r = self.db.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
        return self._row(r) if r else None

    def leads(self, hunt_id=None, tier=None, statuses=None, q=None, limit=2000):
        sql = "SELECT l.* FROM leads l"
        args, where = [], []
        if hunt_id:
            sql += " JOIN hunt_leads hl ON hl.lead_id=l.id"
            where.append("hl.hunt_id=?"); args.append(hunt_id)
        if tier:
            where.append("l.tier IN (%s)" % ",".join("?" for _ in tier)); args += list(tier)
        if statuses:
            where.append("l.status IN (%s)" % ",".join("?" for _ in statuses)); args += list(statuses)
        if q:
            where.append("(l.name LIKE ? OR l.neighborhood LIKE ? OR l.instagram LIKE ?)"); args += [f"%{q}%"] * 3
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY l.score DESC, l.name LIMIT ?"
        args.append(limit)
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        return [self._row(r) for r in rows]

    def update_lead(self, lead_id, changes, at=None):
        changes = {k: v for k, v in changes.items() if k in EDITABLE}
        if "status" in changes and changes["status"] not in STATUSES:
            raise ValueError(f"status inválido: {changes['status']}")
        if "variant" in changes:
            try:
                changes["variant"] = int(changes["variant"])
            except (TypeError, ValueError):
                raise ValueError("variação inválida")
        if not changes:
            return self.lead(lead_id)
        at = at or now()
        with self.lock:
            old = self.db.execute("SELECT status, contacted_at, replied_at FROM leads WHERE id=?", (lead_id,)).fetchone()
            if not old:
                return None
            new_status = changes.get("status")
            if new_status and new_status != old["status"]:
                # the dates behind the results panel and the follow-up list
                if new_status in ("oi_enviado", "retorno_enviado") + REPLIED and not old["contacted_at"]:
                    changes["contacted_at"] = at
                if new_status == "retorno_enviado":
                    changes["followup_at"] = at
                if new_status in REPLIED and not old["replied_at"]:
                    changes["replied_at"] = at
            sets = ", ".join(f"{k}=?" for k in changes)
            self.db.execute(f"UPDATE leads SET {sets}, updated_at=? WHERE id=?", list(changes.values()) + [at, lead_id])
            if new_status and new_status != old["status"]:
                self.db.execute("INSERT INTO events (lead_id, at, what) VALUES (?,?,?)",
                                (lead_id, at, f"status: {old['status']} → {new_status}"))
            self.db.commit()
        return self.lead(lead_id)

    def add_event(self, lead_id, what):
        with self.lock:
            self.db.execute("INSERT INTO events (lead_id, at, what) VALUES (?,?,?)", (lead_id, now(), what))
            self.db.commit()

    def to_enrich(self, hunt_id=None, limit=400):
        """Leads that have a web address but still miss a mobile number or an Instagram."""
        sql = "SELECT l.* FROM leads l"
        args = []
        if hunt_id:
            sql += " JOIN hunt_leads hl ON hl.lead_id=l.id AND hl.hunt_id=?"
            args.append(hunt_id)
        sql += (" WHERE l.website != '' AND (l.mobile = '' OR l.instagram = '') AND l.status = 'novo'"
                " ORDER BY l.score DESC LIMIT ?")
        args.append(limit)
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        return [self._row(r) for r in rows]

    def followups(self, today=None, wait_days=3, giveup_days=4):
        today = today or datetime.now()
        due_cut = (today - timedelta(days=wait_days)).isoformat(timespec="seconds")
        give_cut = (today - timedelta(days=giveup_days)).isoformat(timespec="seconds")
        with self.lock:
            due = self.db.execute("SELECT * FROM leads WHERE status='oi_enviado' AND contacted_at != '' "
                                  "AND contacted_at <= ? ORDER BY contacted_at", (due_cut,)).fetchall()
            give = self.db.execute("SELECT * FROM leads WHERE status='retorno_enviado' AND followup_at != '' "
                                   "AND followup_at <= ? ORDER BY followup_at", (give_cut,)).fetchall()
            waiting = self.db.execute("SELECT COUNT(*) FROM leads WHERE (status='oi_enviado' AND contacted_at > ?) "
                                      "OR (status='retorno_enviado' AND followup_at > ?)", (due_cut, give_cut)).fetchone()[0]
        return {"due": [self._row(r) for r in due], "give_up": [self._row(r) for r in give], "waiting": waiting}

    def dashboard(self):
        with self.lock:
            rows = self.db.execute("SELECT variant, btype, tier, status, contacted_at, replied_at FROM leads "
                                   "WHERE contacted_at != ''").fetchall()
            hot = self.db.execute("SELECT neighborhood, COUNT(*) n, SUM(tier='A') a FROM leads "
                                  "WHERE tier IN ('A','B') AND neighborhood != '' AND status='novo' "
                                  "GROUP BY neighborhood ORDER BY n DESC LIMIT 12").fetchall()
        by_variant, by_type, by_tier, by_day = {}, {}, {}, {}
        funnel = {"sent": 0, "replied": 0, "preview": 0, "call": 0, "closed": 0}
        for r in rows:
            replied = 1 if r["replied_at"] else 0
            for table, key in ((by_variant, int(r["variant"] or 0)), (by_type, r["btype"]), (by_tier, r["tier"]),
                               (by_day, r["contacted_at"][:10])):
                b = table.setdefault(key, {"sent": 0, "replied": 0})
                b["sent"] += 1
                b["replied"] += replied
            funnel["sent"] += 1
            funnel["replied"] += replied
            funnel["preview"] += r["status"] in ("previa_enviada", "call", "fechado")
            funnel["call"] += r["status"] in ("call", "fechado")
            funnel["closed"] += r["status"] == "fechado"

        def rows_of(table):
            out = [{"key": k, **v, "rate": round(100 * v["replied"] / v["sent"]) if v["sent"] else 0}
                   for k, v in table.items()]
            return sorted(out, key=lambda x: str(x["key"]))

        with self.lock:
            revenue = self.db.execute("SELECT COALESCE(SUM(deal_value), 0) FROM leads WHERE status='fechado'").fetchone()[0]
            # hours of operation: each distinct day-and-hour in which something was sent or answered
            hours = self.db.execute("SELECT COUNT(DISTINCT substr(at, 1, 13)) FROM events WHERE what LIKE 'status:%'").fetchone()[0]
            cut = (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")
            waiting = self.db.execute("SELECT id, name, status, updated_at FROM leads WHERE status IN ('respondeu','previa_enviada','call') "
                                      "AND updated_at <= ? ORDER BY updated_at", (cut,)).fetchall()
        money = {"revenue": revenue, "hours": hours, "per_hour": round(revenue / hours, 2) if hours else 0}
        return {"funnel": funnel, "money": money, "waiting": [dict(r) for r in waiting],
                "by_variant": rows_of(by_variant), "by_type": rows_of(by_type),
                "by_tier": rows_of(by_tier), "by_day": rows_of(by_day)[-14:],
                "hot": [{"neighborhood": r["neighborhood"], "n": r["n"], "a": r["a"] or 0} for r in hot]}

    def rescore(self, lead_id, points, tier, reasons):
        with self.lock:
            self.db.execute("UPDATE leads SET score=?, tier=?, reasons=?, updated_at=? WHERE id=?",
                            (points, tier, json.dumps(reasons, ensure_ascii=False), now(), lead_id))
            self.db.commit()

    def events(self, lead_id):
        with self.lock:
            rows = self.db.execute("SELECT at, what FROM events WHERE lead_id=? ORDER BY id DESC", (lead_id,)).fetchall()
        return [dict(r) for r in rows]

    # do not contact ---------------------------------------------------------
    def suppress(self, mobile, why=""):
        """Never contact this number again: every lead with it is closed, now and in future hunts."""
        if not mobile:
            return 0
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO suppressed (mobile, at, why) VALUES (?,?,?)", (mobile, now(), why))
            ids = [r["id"] for r in self.db.execute("SELECT id FROM leads WHERE mobile=? AND status != 'descartado'", (mobile,))]
            for i in ids:
                self.db.execute("UPDATE leads SET status='descartado', updated_at=? WHERE id=?", (now(), i))
                self.db.execute("INSERT INTO events (lead_id, at, what) VALUES (?,?,?)",
                                (i, now(), "pediu para não ser contatado: número bloqueado"))
            self.db.commit()
        return len(ids)

    def is_suppressed(self, mobile):
        with self.lock:
            return bool(mobile and self.db.execute("SELECT 1 FROM suppressed WHERE mobile=?", (mobile,)).fetchone())

    # fronts: one kind of business in one city -------------------------------
    def campaigns(self, today=None):
        today = today or datetime.now()
        fresh = (today - timedelta(hours=48)).isoformat(timespec="seconds")
        with self.lock:
            rows = self.db.execute("""
              SELECT h.city, h.btype,
                     COUNT(DISTINCT l.id) AS total,
                     COUNT(DISTINCT CASE WHEN l.tier='A' THEN l.id END) AS a,
                     COUNT(DISTINCT CASE WHEN l.contacted_at != '' THEN l.id END) AS sent,
                     COUNT(DISTINCT CASE WHEN l.replied_at != '' THEN l.id END) AS replied,
                     COUNT(DISTINCT CASE WHEN l.status='fechado' THEN l.id END) AS closed,
                     MAX(l.contacted_at) AS last_contact
              FROM hunts h JOIN hunt_leads hl ON hl.hunt_id=h.id JOIN leads l ON l.id=hl.lead_id
              WHERE h.status='done' GROUP BY h.city, h.btype
              ORDER BY sent DESC, a DESC""").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["active"] = bool(d["last_contact"]) and d["last_contact"] >= fresh
            out.append(d)
        return out

    def today(self, day=None):
        day = day or datetime.now().strftime("%Y-%m-%d")
        with self.lock:
            r = self.db.execute("SELECT COUNT(*) n, MAX(contacted_at) last FROM leads WHERE substr(contacted_at,1,10)=?",
                                (day,)).fetchone()
        return {"sent_today": r["n"], "last_sent_at": r["last"] or ""}

    # the schedule: leads reserved for a day and an hour ----------------------
    def leads_for(self, city_names, btypes, limit=5000):
        """Ready leads found by hunts in this city for these kinds of business, not yet scheduled."""
        sql = ("SELECT DISTINCT l.* FROM leads l JOIN hunt_leads hl ON hl.lead_id=l.id JOIN hunts h ON h.id=hl.hunt_id "
               "LEFT JOIN schedule s ON s.lead_id=l.id "
               "WHERE h.city IN (%s) AND h.btype IN (%s) AND l.status='novo' AND s.lead_id IS NULL "
               "ORDER BY l.score DESC LIMIT ?") % (",".join("?" for _ in city_names), ",".join("?" for _ in btypes))
        with self.lock:
            rows = self.db.execute(sql, list(city_names) + list(btypes) + [limit]).fetchall()
        return [self._row(r) for r in rows]

    def hunted(self, city_names, btype):
        with self.lock:
            return bool(self.db.execute("SELECT 1 FROM hunts WHERE city IN (%s) AND btype=? AND status='done' LIMIT 1"
                                        % ",".join("?" for _ in city_names), list(city_names) + [btype]).fetchone())

    def reserve(self, day, rows):
        """rows: [(lead_id, hour, position, variant)]. Marks each lead as queued for that day."""
        with self.lock:
            for lead_id, hour, pos, variant in rows:
                self.db.execute("INSERT OR REPLACE INTO schedule (lead_id, day, hour, position, variant) VALUES (?,?,?,?,?)",
                                (lead_id, day, hour, pos, variant))
                self.db.execute("UPDATE leads SET status='na_fila', variant=?, updated_at=? WHERE id=? AND status='novo'",
                                (variant, now(), lead_id))
            self.db.commit()

    def next_position(self, day):
        with self.lock:
            r = self.db.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM schedule WHERE day=?", (day,)).fetchone()
        return r[0]

    def scheduled(self, day):
        with self.lock:
            rows = self.db.execute("SELECT l.*, s.hour AS slot_hour, s.position AS slot_pos, s.variant AS slot_variant "
                                   "FROM schedule s JOIN leads l ON l.id=s.lead_id WHERE s.day=? ORDER BY s.position",
                                   (day,)).fetchall()
        return [self._row(r) for r in rows]

    def scheduled_days(self):
        with self.lock:
            rows = self.db.execute("SELECT day, COUNT(*) n, SUM(l.contacted_at != '') sent FROM schedule s "
                                   "JOIN leads l ON l.id=s.lead_id GROUP BY day ORDER BY day").fetchall()
        return [dict(r) for r in rows]

    def unschedule(self, day):
        """Free the day: leads not yet contacted go back to 'novo'. Returns how many were freed."""
        with self.lock:
            ids = [r[0] for r in self.db.execute("SELECT lead_id FROM schedule WHERE day=?", (day,))]
            for i in ids:
                self.db.execute("UPDATE leads SET status='novo' WHERE id=? AND status='na_fila'", (i,))
            self.db.execute("DELETE FROM schedule WHERE day=?", (day,))
            self.db.commit()
        return len(ids)

    def stats(self):
        with self.lock:
            rows = self.db.execute("SELECT status, COUNT(*) n FROM leads GROUP BY status").fetchall()
            tiers = self.db.execute("SELECT tier, COUNT(*) n FROM leads GROUP BY tier").fetchall()
        return {"status": {r["status"]: r["n"] for r in rows}, "tier": {r["tier"]: r["n"] for r in tiers}}

    @staticmethod
    def _row(r):
        d = dict(r)
        try:
            d["reasons"] = json.loads(d.get("reasons") or "[]")
        except ValueError:
            d["reasons"] = []
        return d
