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


def _words(s: str) -> list[str]:
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").upper()
    return [w for w in re.split(r"[\s.\-]+", s) if w]


def same_place(a: str, b: str) -> bool:
    """True for spellings of one name, incl. abbreviations: "ΑΓ.ΑΝΑΡΓΥΡΟΙ" == "Άγιοι Ανάργυροι"."""
    wa, wb = _words(a), _words(b)
    return bool(wa) and len(wa) == len(wb) and all(x.startswith(y) or y.startswith(x) for x, y in zip(wa, wb))


def format_city(city: str, area: str) -> str:
    """Form field is "Πόλη / Περιοχή": "ΘΕΣΣΑΛΟΝΙΚΗ / ΚΑΛΑΜΑΡΙΑ" when both are printed, else the one there is."""
    city, area = city.strip(), area.strip()
    if city and area:
        # Same place spelled twice (abbreviation, genitive): keep `city`, which the model normalizes.
        return city if same_place(city, area) else f"{city} / {area}"
    return area or city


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

    city = format_city(f.supply_city, f.supply_area)
    if not city and f.mailing_city:
        city = f.mailing_city
        warn("city", "Δεν βρέθηκε περιοχή παροχής. Μπήκε η περιοχή αλληλογραφίας: έλεγξέ την.")
    names = [p.strip() for p in city.split("/")]
    if city and f.mailing_city and not any(same_place(n, f.mailing_city) for n in names):
        same_address = (norm(f.supply_street) == norm(f.mailing_street)
                        and digits(f.supply_postal_code) == digits(f.mailing_postal_code))
        if same_address and len(names) == 1:
            # Same street and ΤΚ printed twice with two place names: both describe the supply.
            city = format_city(city, f.mailing_city)
        else:
            warn("city", f"Η περιοχή της παροχής ({city}) διαφέρει από την περιοχή αλληλογραφίας ({f.mailing_city}).")

    postal_code, msg = format_postal_code(f.supply_postal_code or f.mailing_postal_code)
    if not msg and not f.supply_postal_code.strip():
        msg = "Δεν βρέθηκε ΤΚ παροχής. Μπήκε ο ΤΚ αλληλογραφίας: έλεγξέ τον."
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


# Errors here mean the wrong meter, property or person on the contract.
CRITICAL_FIELDS = frozenset({"full_name", "street", "postal_code", "supply_number"})


def _same(field: str, a: str, b: str) -> bool:
    key = digits if field in ("supply_number", "postal_code") else norm
    return key(a or "") == key(b or "")


def needs_escalation(form: dict, warnings: list[dict], check_form: dict | None = None) -> list[str]:
    """Reasons to ask a stronger model; empty list = the cheap answer is good enough.

    Triggers: a warning on a critical field, an empty field, or (when a second cheap model ran)
    disagreement on a critical field. Disagreement catches errors that raise no warning.
    """
    reasons = [f"⚠ {w['field']}" for w in warnings if w["field"] in CRITICAL_FIELDS]
    reasons += [f"κενό {f}" for f in missing_fields(form)]
    if check_form is not None:
        reasons += [f"διαφωνία {f}" for f in sorted(CRITICAL_FIELDS) if not _same(f, form.get(f), check_form.get(f))]
    return sorted(set(reasons))
