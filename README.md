# Lead Hunter

**Finds local businesses that need a website, ranks them, and plans the day's first contacts.**
Built for OCTA, a small web studio in São Paulo, and used in real sales operations since November 2026.

![The lead list, scored A to D](docs/demo/1-leads.jpg)

> *Português abaixo.*

## What it does

1. **Hunt.** Pick a Brazilian city (autocomplete over IBGE's 5,571 municipalities) and one or more
   kinds of business. The app pulls every matching place from open map data (Overture Maps and
   OpenStreetMap): around 680,000 places in Greater São Paulo alone.
2. **Check.** For each business it checks whether the website opens, whether it is only an
   Instagram or booking link, and whether a real site works on a phone (HTTPS, viewport, WhatsApp
   button, title, speed, stale footer). It reads the business's own page once to fill in a
   missing WhatsApp, Instagram or e-mail.
3. **Score.** Every lead gets a 0–100 score in four blocks, with the reason for each point shown in
   plain words: need for a site (40), commercial potential of the kind of business (30), ease of
   contact (20), signs of activity (10). Tiers A to D.
4. **Plan.** Schedule a day ("gyms and salons in Curitiba, Saturday 12:00–18:00, 3 an hour"): leads
   are reserved per hour, kinds of business alternate, two days never share a lead.
5. **Operate.** One lead at a time on screen, with keyboard shortcuts. The greeting comes in four
   rotated variations and follows the time of day. The app only opens WhatsApp with the text
   written; **every message is sent by a person**, never by the program.
6. **Learn.** Follow-ups due after 3 days, a do-not-contact list that survives every future hunt,
   fronts (kind × city) with their own numbers, revenue per hour of operation, and a two-proportion
   z test that says in plain words whether one greeting really beats another.

| Operation | Day plan | Results |
|---|---|---|
| ![](docs/demo/2-operacao.jpg) | ![](docs/demo/3-plano-do-dia.jpg) | ![](docs/demo/5-painel.jpg) |

## Run it

Python 3.10+ and nothing else: no packages, no API key, no account.

```bash
DEMO=1 python server.py        # invented businesses, read-only: http://127.0.0.1:4391
python server.py               # your own data: http://127.0.0.1:4390
python -m unittest discover -s tests
```

For real hunts with the richest source, install the Overture tool once:

```bash
python -m venv data/overture/venv
data/overture/venv/Scripts/python -m pip install overturemaps   # bin/ on Linux and macOS
```

## How it is built

- **Standard library only** on the server: `http.server`, `sqlite3`, `urllib`, `concurrent.futures`.
  Vanilla JavaScript and CSS on the client; Leaflet for the map.
- `hunter/overture.py` and `hunter/osm.py`: sources. Overture is downloaded once per city into a
  local SQLite table, then every hunt is a local query.
- `hunter/score.py`: the score and its reasons. `hunter/pageread.py`: contact extraction and the
  five-point site check. `hunter/stats.py`: the greeting A/B verdict.
- `hunter/schedule.py` and `hunter/plan.py`: the day plan. `hunter/store.py`: SQLite with additive
  migrations, an event history per lead, and the do-not-contact list.
- **84 automated tests** cover parsing, scoring, scheduling, the queue of hunts, the API, the
  demo mode and the guards (refusing cross-site writes, refusing unknown cities).

## Choices worth noting

- **No scraping of Google.** Its terms forbid scraping and forbid keeping Places API data in your
  own database. The app uses open data only.
- **No automated messaging.** WhatsApp forbids automated and bulk messages; the app prepares,
  a person sends.
- **Contact data stays local.** The app binds to 127.0.0.1 and the database is never committed.

---

## Em português

Programa local que acha negócios que precisam de site, dá nota de A a D com o motivo de cada ponto,
agenda o dia de contatos por hora e acompanha o resultado. Feito para a OCTA, um estúdio de sites
em São Paulo, e usado em operação de venda real desde novembro de 2026. Nenhuma mensagem é enviada
pelo programa: ele só abre o WhatsApp com o texto escrito.

Autor: Bruno.
