"""Deterministic checks after the model (no tokens). Builds the form and its warnings."""
import re
import unicodedata

from app.schema import BillFields


def norm(s: str) -> str:
    """Compare-friendly text: no accents, upper case, letters and digits only."""
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[\W_]+", "", s.upper())


def digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def format_supply_number(raw: str) -> tuple[str, str | None]:
    """HEDNO format: 1 region digit + 8 digits + 2 digits + 1 check digit -> "1 00527419-03 6"."""
    d = digits(raw)
    if len(d) == 12:
        return f"{d[0]} {d[1:9]}-{d[9:11]} {d[11]}", None
    if len(d) == 11:
        return (f"{d[0]} {d[1:9]}-{d[9:11]}",
                "Ο λογαριασμός δεν δείχνει το τελευταίο ψηφίο ελέγχου (11 αντί για 12 ψηφία). Συμπλήρωσέ το αν το ξέρεις.")
    if not d:
        return "", "Δεν βρέθηκε αριθμός παροχής."
    return raw.strip(), f"Ο αριθμός παροχής έχει {len(d)} ψηφία, ενώ αναμένονται 12."


def format_postal_code(raw: str) -> tuple[str, str | None]:
    d = digits(raw)
    if len(d) == 5:
        return d, None
    if not d:
        return "", "Δεν βρέθηκε ΤΚ."
    return raw.strip(), "Ο ΤΚ πρέπει να έχει 5 ψηφία."


def build_form(f: BillFields) -> tuple[dict, list[dict]]:
    """Map model output to the 5 form fields. Supply address wins over mailing address."""
    warnings: list[dict] = []

    def warn(field: str, msg: str | None):
        if msg:
            warnings.append({"field": field, "message": msg})

    street = f.supply_street or f.mailing_street
    if not f.supply_street and f.mailing_street:
        warn("street", "Δεν βρέθηκε διεύθυνση παροχής. Μπήκε η διεύθυνση αλληλογραφίας: έλεγξέ την.")
    elif f.supply_street and f.mailing_street and norm(f.supply_street) != norm(f.mailing_street):
        warn("street", f"Η διεύθυνση παροχής ({f.supply_street}) διαφέρει από τη διεύθυνση "
                       f"αλληλογραφίας ({f.mailing_street}). Η σύμβαση γίνεται στη διεύθυνση παροχής.")

    city = f.supply_city or f.mailing_city
    if f.supply_city and f.mailing_city and norm(f.supply_city) != norm(f.mailing_city):
        warn("city", f"Η πόλη της παροχής ({f.supply_city}) διαφέρει από την πόλη αλληλογραφίας ({f.mailing_city}).")

    postal_code, msg = format_postal_code(f.supply_postal_code or f.mailing_postal_code)
    warn("postal_code", msg)
    supply_number, msg = format_supply_number(f.supply_number)
    warn("supply_number", msg)

    form = {
        "full_name": f.full_name.strip(),
        "street": street.strip(),
        "postal_code": postal_code,
        "city": city.strip(),
        "supply_number": supply_number,
    }
    for name, value in form.items():
        if not value and not any(w["field"] == name for w in warnings):
            warn(name, "Δεν βρέθηκε στον λογαριασμό.")
    return form, warnings


def missing_fields(form: dict) -> list[str]:
    return [k for k, v in form.items() if not v]
