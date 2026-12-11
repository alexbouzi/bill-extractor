"""Cost of one call from the public price list in pricing.json (prices + date + source)."""
import json
from pathlib import Path

PRICES = json.loads((Path(__file__).parent / "pricing.json").read_text(encoding="utf-8"))


def cost(model: str, input_tokens: int, output_tokens: int) -> dict | None:
    """Return cost in USD and EUR plus the written calculation, or None if the price is unknown."""
    p = PRICES["models"].get(model)
    if not p:
        return None
    pin, pout = p["input_usd_per_mtok"], p["output_usd_per_mtok"]
    usd = input_tokens * pin / 1_000_000 + output_tokens * pout / 1_000_000
    calc = (f"{input_tokens} × ${pin}/1M + {output_tokens} × ${pout}/1M = ${usd:.6f}")
    rate = PRICES["usd_to_eur"]["rate"]
    eur = None
    if rate:
        eur = usd * rate
        calc += f" × {rate} €/$ = €{eur:.6f}"
    return {"usd": round(usd, 8), "eur": round(eur, 8) if eur is not None else None,
            "calculation": calc, "price_source": p["source"], "price_checked": p["checked"],
            "fx": PRICES["usd_to_eur"]}
