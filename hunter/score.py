"""Lead score for OCTA, in four blocks:

  need for a site (40) + commercial potential (30) + ease of contact (20) + signs of activity (10)

Every point comes with a reason in Portuguese, shown in the app. An "A" should mean a strong
commercial chance, not merely "no site and a mobile number".
"""

SOCIAL_HOSTS = ("instagram.com", "facebook.com", "fb.com", "linktr.ee", "linktree", "wa.me",
                "whatsapp.com", "tiktok.com", "booksy.com", "bio.site", "beacons.ai", "taplink")

TIERS = (("A", 75), ("B", 55), ("C", 35), ("D", 0))

# Commercial potential by kind of business: how much one new client is worth to them, so how
# easily a site pays for itself. This table is a first judgment, meant to be corrected with
# what the sales actually show.
POTENTIAL = {
    30: ("dentista", "clinica", "estetica", "advocacia", "imobiliaria", "fisioterapia", "psicologia",
         "veterinario", "contabilidade", "escola", "otica"),
    20: ("academia", "luta", "pilates", "salao", "barbearia", "petshop", "restaurante", "oficina", "tatuagem"),
    10: ("padaria", "cafe", "lanchonete", "bar", "confeitaria", "floricultura", "roupas", "lavarapido"),
}
POTENTIAL_LABEL = {30: "cliente novo vale muito para esse ramo", 20: "ramo de valor médio por cliente",
                   10: "ramo de valor baixo por cliente"}


def is_social(url):
    u = (url or "").lower()
    return any(h in u for h in SOCIAL_HOSTS)


def site_state(website, site_status):
    """none | social | dead | weak | unknown | alive"""
    if not website:
        return "none"
    if is_social(website):
        return "social"
    if site_status in ("dead", "alive", "weak"):
        return site_status
    return "unknown"


def potential(btype):
    for points, kinds in POTENTIAL.items():
        if btype in kinds:
            return points
    return 20


def score(lead):
    points, reasons = 0, []

    # 1. need for a site (40)
    state = site_state(lead.get("website"), lead.get("site_status"))
    need = {"none": (40, "sem site"), "social": (40, "o 'site' é só rede social ou link de agenda"),
            "dead": (40, "o site não abre"), "weak": (30, "tem site, mas ele não é adaptado ao celular"),
            "unknown": (10, "tem site, ainda não conferido"), "alive": (0, "já tem site funcionando")}[state]
    points += need[0]; reasons.append(f"+{need[0]} necessidade: {need[1]}")

    # 2. commercial potential (30)
    pot = potential(lead.get("btype"))
    points += pot; reasons.append(f"+{pot} potencial: {POTENTIAL_LABEL[pot]}")

    # 3. ease of contact (20)
    if lead.get("mobile"):
        points += 20; reasons.append("+20 contato: celular (dá para WhatsApp)")
    elif lead.get("instagram"):
        points += 10; reasons.append("+10 contato: só pelo Instagram")
    elif lead.get("phones"):
        points += 8; reasons.append("+8 contato: só telefone fixo")
    else:
        reasons.append("+0 contato: nenhum público")

    # 4. signs of activity (10)
    activity = []
    if lead.get("instagram"):
        activity.append((5, "Instagram"))
    if lead.get("facebook"):
        activity.append((3, "Facebook"))
    if lead.get("email"):
        activity.append((2, "e-mail"))
    if activity:
        got = min(10, sum(a for a, _ in activity))
        points += got; reasons.append(f"+{got} atividade: tem " + ", ".join(n for _, n in activity))

    if state == "alive":
        points = min(points, 30)
        reasons.append("teto de 30: já tem site")
    if not lead.get("mobile") and not lead.get("phones") and not lead.get("instagram"):
        points = min(points, 34)
        reasons.append("teto de 34: sem contato")

    tier = next(t for t, floor in TIERS if points >= floor)
    return points, tier, reasons
