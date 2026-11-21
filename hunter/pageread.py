"""Read a business's own public page to find what the map does not have: WhatsApp, Instagram, e-mail.

One plain request per business, to the address the business itself published. Social networks
are never fetched (they forbid it and block it); when the "website" is itself a wa.me or
Instagram link, the answer is read straight from the address.
"""
import json
import re
import threading
import time
from datetime import datetime
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import phones

USER_AGENT = "Mozilla/5.0 (compatible; octa-lead-hunter/0.1; reads the business's own page once)"
NEVER_FETCH = ("instagram.com", "facebook.com", "fb.com", "tiktok.com", "wa.me", "whatsapp.com", "x.com", "twitter.com")
MAX_BYTES = 400_000

_WA = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send/?\?phone=|web\.whatsapp\.com/send\?phone=|whatsapp://send\?phone=)\+?(\d{10,13})", re.I)
_IG = re.compile(r"instagram\.com/([A-Za-z0-9_.]{2,30})", re.I)
_TEL = re.compile(r"""href=["']tel:([^"']+)""", re.I)
_MAIL = re.compile(r"mailto:([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", re.I)
_IG_NOT_PROFILE = {"p", "reel", "reels", "explore", "accounts", "stories", "tv", "share", "about", "developer", "legal"}


def extract(text):
    """Pull contact details out of a page's HTML or out of a bare address."""
    found = {}
    numbers = [phones.normalize(n) for n in _WA.findall(text)] + [phones.normalize(t) for t in _TEL.findall(text)]
    mobile = next((n for n in numbers if n and phones.is_mobile(n)), None)
    if mobile:
        found["mobile"] = mobile
    for handle in _IG.findall(text):
        handle = handle.rstrip(".")
        if handle.lower() not in _IG_NOT_PROFILE:
            found["instagram"] = "@" + handle
            break
    mail = _MAIL.search(text)
    if mail:
        found["email"] = mail.group(1).lower()
    return found


def mobile_ready(html):
    """A page without a viewport tag is drawn as a shrunken desktop page on a phone."""
    return bool(re.search(r"<meta[^>]+name=[\"']viewport[\"']", html, re.I))


def audit(html, final_url, seconds, year=None):
    """What a visitor on a phone would notice. Returns a grade from 0 to 100 and the findings in plain words."""
    year = year or datetime.now().year
    low = html.lower()
    checks = (
        (final_url.lower().startswith("https://"), "não usa conexão segura (https)"),
        (mobile_ready(html), "não se ajusta à tela do celular"),
        (bool(_WA.search(html)) or "whatsapp" in low, "não tem botão de WhatsApp"),
        (bool(re.search(r"<title[^>]*>\s*\S", html, re.I)), "não tem título para aparecer no Google"),
        (seconds < 3, f"demorou {seconds:.1f} segundos para abrir".replace(".", ",")),
    )
    findings = [text for ok, text in checks if not ok]
    stamps = [int(y) for y in re.findall(r"(?:©|&copy;|copyright)\D{0,12}(20\d{2})", low)]
    if stamps and max(stamps) <= year - 2:
        findings.append(f"o rodapé parou em {max(stamps)}")
    grade = round(100 * sum(1 for ok, _ in checks if ok) / len(checks))
    return {"grade": grade, "findings": findings}


def fetch(url, timeout=8):
    """Return (html, final address, seconds it took)."""
    if not url.lower().startswith(("http://", "https://")):
        url = "http://" + url
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "pt-BR"})
    start = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if "html" not in (r.headers.get("Content-Type") or "html"):
            return "", r.geturl(), time.time() - start
        html = r.read(MAX_BYTES).decode("utf-8", errors="replace")
        return html, r.geturl(), time.time() - start


def read_lead(lead):
    """Return only the fields this lead was missing and the page provided."""
    url = (lead.get("website") or "").strip()
    if not url:
        return {}
    found = extract(url)  # a wa.me or instagram.com address already answers
    weak, report = False, ""
    if not any(h in url.lower() for h in NEVER_FETCH):
        try:
            html, final_url, seconds = fetch(url)
            found = {**extract(html), **found}
            weak = bool(html) and not mobile_ready(html)
            if html:
                report = json.dumps(audit(html, final_url, seconds), ensure_ascii=False)
        except Exception:
            pass
    changes = {k: v for k, v in found.items() if not lead.get(k)}
    if report:
        changes["audit"] = report
    if weak and lead.get("site_status") in ("alive", "", None):
        changes["site_status"] = "weak"  # a real site, but not built for phones: still a lead
    return changes


class Job:
    """Background run over many leads, with progress the app can poll."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"running": False, "done": 0, "total": 0, "found": 0}

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def start(self, leads, apply):
        with self.lock:
            if self.state["running"]:
                return False
            self.state = {"running": True, "done": 0, "total": len(leads), "found": 0}
        threading.Thread(target=self._run, args=(leads, apply), daemon=True).start()
        return True

    def _run(self, leads, apply):
        def one(lead):
            changes = read_lead(lead)
            if changes:
                apply(lead, changes)
            with self.lock:
                self.state["done"] += 1
                self.state["found"] += 1 if changes else 0

        try:
            with ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(one, leads))
        finally:
            with self.lock:
                self.state["running"] = False
