"""Does the business's own website open? A dead site is a strong lead for OCTA."""
import concurrent.futures
import urllib.error
import urllib.request

from .score import is_social

USER_AGENT = "Mozilla/5.0 (compatible; octa-lead-hunter/0.1; site check)"


def check(url, timeout=8):
    """Return 'alive', 'dead' or 'social' (or '' when there is no URL)."""
    if not url:
        return ""
    if is_social(url):
        return "social"
    if not url.lower().startswith(("http://", "https://")):
        url = "http://" + url
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if r.status < 400:
                    return "alive"
        except urllib.error.HTTPError as e:
            if e.code in (403, 405, 429) and method == "HEAD":
                continue  # some servers refuse HEAD; try GET
            if e.code in (401, 403, 429):
                return "alive"  # it exists, it just blocks robots
        except Exception:
            pass
    return "dead"


def check_many(urls, workers=8):
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(check, u): u for u in set(u for u in urls if u)}
        for f in concurrent.futures.as_completed(futures):
            out[futures[f]] = f.result()
    return out
