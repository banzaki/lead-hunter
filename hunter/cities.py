"""Brazilian cities, from IBGE's official list (web/cidades.json, "Name, UF").

People type a city by ear: without accents, in lower case, sometimes without the state. This
turns what he typed into the official name, or says plainly that it has to be picked from the list.
"""
import json
import os
import unicodedata

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "cidades.json")
_cache = {}


def plain(text):
    """Lower case, no accents, single spaces: 'São  Paulo' -> 'sao paulo'."""
    t = unicodedata.normalize("NFD", text or "")
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(t.lower().replace(",", " , ").split()).replace(" ,", ",")


def load(path=None):
    path = path or FILE
    if path not in _cache:
        with open(path, encoding="utf-8") as f:
            names = json.load(f)
        full = {plain(n): n for n in names}
        by_name = {}
        for n in names:
            by_name.setdefault(plain(n.rsplit(",", 1)[0]), []).append(n)
        _cache[path] = (full, by_name)
    return _cache[path]


def canonical(text, path=None):
    """Return ('Name, UF', None), or (None, reason) when the city is unknown or exists in several states."""
    full, by_name = load(path)
    key = plain(text)
    if not key:
        return None, "Escreva a cidade."
    if key in full:
        return full[key], None
    key = key.replace(" - ", ", ").replace("/", ", ")
    if key in full:
        return full[key], None
    hits = by_name.get(key.split(",")[0].strip(), [])
    if len(hits) == 1:
        return hits[0], None
    if len(hits) > 1:
        return None, "Existe mais de uma cidade com esse nome: escolha na lista (" + "; ".join(hits[:6]) + ")."
    return None, f"Não achei a cidade '{text.strip()}'. Escolha uma da lista que aparece ao digitar."
