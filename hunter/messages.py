"""OCTA first contact, as defined for OCTA.

Step 1 is a greeting alone; the offer only comes after a reply. Four variations, rotated,
so the day's messages are never identical. Every send is the seller's own tap.
"""
import re
from datetime import datetime

GREETINGS = (
    "Oi, tudo bem? É {art} {name}?",
    "Olá, tudo bem? Falo com {art_def} {name}?",
    "Oi! Tudo certo? Aqui é {art} {name}?",
    "Oi, {period}! Tudo bem? É {art} {name}?",
)

STEP2 = (
    "Aqui é o Bruno, da OCTA. Vi que o Instagram de vocês é muito ativo e bem cuidado, parabéns. "
    "Só senti falta de um site. Posso te mostrar, de graça, uma ideia de site que eu tive para vocês?",
    "Prazer, sou o Bruno, da OCTA. O Instagram de vocês é muito bem cuidado, dá gosto de ver. "
    "Só não achei o site de vocês. Posso te mostrar, sem custo, uma ideia que eu montei?",
    "Aqui é o Bruno, da OCTA. Acompanhei o Instagram de vocês: muito ativo, parabéns. "
    "Senti falta de um site. Posso te mandar, de graça, uma ideia de site que eu fiz pensando em vocês?",
    "Sou o Bruno, da OCTA. Vi o Instagram de vocês e gostei muito, é bem cuidado. "
    "Só ficou faltando o site. Posso te mostrar uma ideia que eu tive, de graça?",
)

STEP2_NO_IG = (
    "Aqui é o Bruno, da OCTA. Vi que vocês têm um trabalho bonito e um público fiel. "
    "Só senti falta de um site. Posso te mostrar, de graça, uma ideia de site que eu tive para vocês?",
)

# Only these are dropped from the name: nobody says "CT" when they call the place.
# for a business that has a site which does not work well on a phone
STEP2_WEAK = (
    "Aqui é o Bruno, da OCTA. Vi o site de vocês e acho que ele pode render bem mais no celular, "
    "que é por onde quase todo cliente chega. Posso te mostrar, de graça, uma ideia de como ficaria?",
    "Sou o Bruno, da OCTA. Dei uma olhada no site de vocês pelo celular e vi que dá para melhorar bastante. "
    "Posso te mandar, sem custo, uma ideia de como ele poderia ficar?",
)

FOLLOWUPS = (
    "Oi, pessoal! Passando só mais uma vez, sem pressa. Se quiserem ver a ideia, é só responder aqui. "
    "Se não for o momento, tudo bem: não volto a escrever.",
    "Oi! Só para não deixar no ar: se fizer sentido conversar sobre o site, me responde por aqui. "
    "Se não for a hora, sem problema, não insisto.",
)

_DROP = re.compile(r"^(ct|c\.t\.|centro de treinamento)\s+(de\s+|do\s+|da\s+)?", re.IGNORECASE)
_LEADING_ARTICLE = re.compile(r"^(a|o|as|os)\s+", re.IGNORECASE)

FEMININE = {"academia", "barbearia", "clínica", "clinica", "padaria", "escola", "lanchonete", "oficina", "confeitaria",
            "ótica", "otica", "floricultura", "loja", "casa", "pizzaria", "hamburgueria", "doceria", "cafeteria",
            "farmácia", "farmacia", "livraria", "boutique", "estética", "estetica", "arena", "panificadora", "cantina",
            "churrascaria", "sorveteria", "papelaria", "imobiliária", "imobiliaria", "auto", "box", "família", "familia",
            "equipe", "associação", "associacao", "fábrica", "fabrica", "cia", "companhia", "galeria", "vila", "dra", "dra."}


def _index(variant):
    try:
        return int(variant or 0)
    except (TypeError, ValueError):
        return 0


def short_name(name):
    """The name people actually use; the seller can edit it in the app."""
    n = re.sub(r"\s*\([^)]*\)", "", name or "").strip()  # drop notes in brackets
    n = re.split(r"\s+[|–—-]\s+|\s*\|\s*", n)[0].strip()  # "Studio Pimenta | Próteses Capilares" -> "Studio Pimenta"
    stripped = _DROP.sub("", n).strip()
    return stripped if len(stripped) >= 3 else n


def article_for(name):
    """'do' or 'da' for "É do/da <name>?", from the first word; the caller strips a leading article."""
    n = (name or "").strip().lower()
    m = _LEADING_ARTICLE.match(n)
    if m:
        return "da" if m.group(1) in ("a", "as") else "do"
    first = re.split(r"[\s\-]+", n)[0] if n else ""
    return "da" if first in FEMININE else "do"


def spoken_name(name):
    """Name as it follows the article: 'A Casa do Bob' -> 'Casa do Bob'."""
    return _LEADING_ARTICLE.sub("", (name or "").strip())


def greeting(name, article="do", variant=0, hour=None):
    art = article if article in ("do", "da") else "do"
    art_def = "o" if art == "do" else "a"
    template = GREETINGS[_index(variant) % len(GREETINGS)]
    return template.format(art=art, art_def=art_def, name=spoken_name(name), period=period(hour))


def period(hour=None):
    """'bom dia', 'boa tarde' or 'boa noite' for the hour the message is being prepared."""
    hour = datetime.now().hour if hour is None else hour
    return "bom dia" if hour < 12 else "boa tarde" if hour < 18 else "boa noite"


def step2(has_instagram, variant=0, weak_site=False):
    pool = STEP2_WEAK if weak_site else STEP2 if has_instagram else STEP2_NO_IG
    return pool[_index(variant) % len(pool)]


def followup(variant=0):
    """The one and only follow-up; after it, silence."""
    return FOLLOWUPS[_index(variant) % len(FOLLOWUPS)]
