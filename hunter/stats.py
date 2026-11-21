"""Is one greeting really better than another, or is it chance?

A two-proportion z test on the reply rates of the best and the second-best variation. Plain
words for the verdict, because the reader is deciding what to send, not reading statistics.
"""
import math

MIN_SENT = 30  # under this, per variation, any difference is noise


def z_two_proportions(a_hits, a_n, b_hits, b_n):
    if not a_n or not b_n:
        return 0.0
    p = (a_hits + b_hits) / (a_n + b_n)
    se = math.sqrt(p * (1 - p) * (1 / a_n + 1 / b_n))
    return ((a_hits / a_n) - (b_hits / b_n)) / se if se else 0.0


def verdict(rows):
    """rows: [{'key', 'sent', 'replied'}]. Returns {'level', 'text', 'winner'}."""
    rows = [r for r in rows if r["sent"]]
    if len(rows) < 2:
        return {"level": "none", "winner": None, "text": "Ainda não há duas variações enviadas para comparar."}
    short = min(r["sent"] for r in rows)
    ranked = sorted(rows, key=lambda r: r["replied"] / r["sent"], reverse=True)
    best, second = ranked[0], ranked[1]
    if short < MIN_SENT:
        return {"level": "early", "winner": None,
                "text": f"Cedo para concluir: a variação menos usada tem {short} envios, e o mínimo para comparar é {MIN_SENT}."}
    z = abs(z_two_proportions(best["replied"], best["sent"], second["replied"], second["sent"]))
    if z >= 1.96:
        return {"level": "strong", "winner": best["key"],
                "text": "Diferença real: a variação da frente ganha com folga. Vale usar só ela."}
    if z >= 1.28:
        return {"level": "likely", "winner": best["key"],
                "text": "Provável vantagem da variação da frente, mas ainda pode ser acaso. Continue medindo."}
    return {"level": "tie", "winner": None, "text": "Empate: a diferença entre as variações cabe no acaso."}
