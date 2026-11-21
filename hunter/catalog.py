"""Business types OCTA hunts, mapped to OpenStreetMap tags.

Each entry: key -> (label in Portuguese, article used in greetings, list of OSM tag filters).
A tag filter is a tuple of (key, value) pairs that must all match one element.
"""

CATALOG = {
    "academia": ("Academia", "da", [(("leisure", "fitness_centre"),)]),
    "luta": ("Artes marciais e luta", "do", [
        (("sport", "martial_arts"),),
        (("sport", "boxing"),),
        (("sport", "muay_thai"),),
        (("sport", "judo"),),
        (("sport", "karate"),),
        (("sport", "taekwondo"),),
        (("leisure", "sports_centre"), ("sport", "martial_arts")),
    ]),
    "pilates": ("Pilates e estúdio", "do", [
        (("sport", "pilates"),),
        (("leisure", "fitness_centre"), ("sport", "pilates")),
        (("sport", "yoga"),),
    ]),
    "salao": ("Salão de beleza", "do", [(("shop", "hairdresser"),)]),
    "barbearia": ("Barbearia", "da", [
        (("shop", "hairdresser"), ("male", "yes")),
        (("shop", "barber"),),
        (("hairdresser", "barber"),),
    ]),
    "estetica": ("Estética", "da", [(("shop", "beauty"),), (("shop", "cosmetics"),)]),
    "dentista": ("Dentista", "do", [(("amenity", "dentist"),), (("healthcare", "dentist"),)]),
    "clinica": ("Clínica", "da", [(("amenity", "clinic"),), (("healthcare", "clinic"),)]),
    "fisioterapia": ("Fisioterapia", "da", [(("healthcare", "physiotherapist"),)]),
    "psicologia": ("Psicologia", "do", [(("healthcare", "psychotherapist"),)]),
    "veterinario": ("Veterinário", "do", [(("amenity", "veterinary"),)]),
    "petshop": ("Pet shop", "do", [(("shop", "pet"),), (("shop", "pet_grooming"),)]),
    "padaria": ("Padaria", "da", [(("shop", "bakery"),), (("shop", "pastry"),)]),
    "confeitaria": ("Confeitaria e doces", "da", [(("shop", "confectionery"),), (("shop", "pastry"),)]),
    "restaurante": ("Restaurante", "do", [(("amenity", "restaurant"),)]),
    "cafe": ("Café", "do", [(("amenity", "cafe"),)]),
    "lanchonete": ("Lanchonete e fast food", "da", [(("amenity", "fast_food"),)]),
    "bar": ("Bar", "do", [(("amenity", "bar"),), (("amenity", "pub"),)]),
    "oficina": ("Oficina mecânica", "da", [(("shop", "car_repair"),), (("shop", "motorcycle_repair"),)]),
    "lavarapido": ("Lava-rápido", "do", [(("amenity", "car_wash"),)]),
    "escola": ("Escola e cursos", "da", [(("amenity", "language_school"),), (("amenity", "music_school"),), (("amenity", "driving_school"),)]),
    "advocacia": ("Advocacia", "do", [(("office", "lawyer"),)]),
    "contabilidade": ("Contabilidade", "da", [(("office", "accountant"),)]),
    "imobiliaria": ("Imobiliária", "da", [(("office", "estate_agent"),)]),
    "otica": ("Ótica", "da", [(("shop", "optician"),)]),
    "floricultura": ("Floricultura", "da", [(("shop", "florist"),)]),
    "roupas": ("Loja de roupas", "da", [(("shop", "clothes"),), (("shop", "boutique"),)]),
    "tatuagem": ("Estúdio de tatuagem", "do", [(("shop", "tattoo"),)]),
}


def get(key):
    if key not in CATALOG:
        raise KeyError(f"unknown business type: {key}")
    label, article, filters = CATALOG[key]
    return {"key": key, "label": label, "article": article, "filters": filters}


def listing():
    return [{"key": k, "label": v[0]} for k, v in sorted(CATALOG.items(), key=lambda kv: kv[1][0])]
