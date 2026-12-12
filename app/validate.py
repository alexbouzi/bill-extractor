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
    """5 digits, spaces allowed ("135 61"); letters or another length are an error. Keeps leading zeros."""
    compact = re.sub(r"\s", "", raw or "")
    if re.fullmatch(r"\d{5}", compact):
        return compact, None
    if not compact:
        return "", "Δεν βρέθηκε ΤΚ."
    return raw.strip(), "Ο ΤΚ πρέπει να έχει ακριβώς 5 ψηφία."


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


# Words that mark the property/supply address on Greek bills (compared after norm()).
SUPPLY_LABEL_WORDS = ("ΠΑΡΟΧ", "ΑΚΙΝΗΤ", "ΕΓΚΑΤΑΣΤΑΣ", "ΜΕΤΡΗΤ", "ΚΑΤΑΝΑΛΩΣ")
NOT_ELECTRICITY = "Δεν φαίνεται λογαριασμός ρεύματος (π.χ. αερίου ή νερού). Ανέβασε λογαριασμό ρεύματος."


def supply_label_ok(f: BillFields) -> bool:
    """False when the model says (prompt v5) the supply address was not read next to a supply/property label."""
    label = getattr(f, "supply_address_label", None)
    if label is None or not f.supply_street:  # older prompt, or no supply address at all (warned elsewhere)
        return True
    return any(w in norm(label) for w in SUPPLY_LABEL_WORDS)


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
    elif not supply_label_ok(f):
        # The two addresses match, so nothing above fires; but the model did not read it next to a supply label.
        warn("street", "Δίπλα σε αυτή τη διεύθυνση δεν βρέθηκε ένδειξη «παροχής» ή «ακινήτου». "
                       "Έλεγξε ότι είναι η διεύθυνση του ακινήτου και όχι μόνο της αλληλογραφίας.")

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

    doc = getattr(f, "document_type", None)  # prompt v5
    if doc == "other":
        warn("document", NOT_ELECTRICITY)
    elif doc == "unknown":
        warn("document", "Δεν είναι σίγουρο ότι πρόκειται για λογαριασμό ρεύματος. Έλεγξε το έγγραφο.")
    return form, warnings


def missing_fields(form: dict) -> list[str]:
    return [k for k, v in form.items() if not v]


# Errors here mean the wrong meter, property or person on the contract.
CRITICAL_FIELDS = frozenset({"full_name", "street", "postal_code", "supply_number"})
ESCALATE_ON = CRITICAL_FIELDS | {"document"}  # a doubtful document type is worth a second look too


def _same(field: str, a: str, b: str) -> bool:
    key = digits if field in ("supply_number", "postal_code") else norm
    return key(a or "") == key(b or "")


def needs_escalation(form: dict, warnings: list[dict], check_form: dict | None = None) -> list[str]:
    """Reasons to ask a stronger model; empty list = the cheap answer is good enough.

    Triggers: a warning on a critical field, an empty field, or (when a second cheap model ran)
    disagreement on a critical field. Disagreement catches errors that raise no warning.
    """
    reasons = [f"⚠ {w['field']}" for w in warnings if w["field"] in ESCALATE_ON]
    reasons += [f"κενό {f}" for f in missing_fields(form)]
    if check_form is not None:
        reasons += [f"διαφωνία {f}" for f in sorted(CRITICAL_FIELDS) if not _same(f, form.get(f), check_form.get(f))]
    return sorted(set(reasons))


def merge_escalation(cheap: dict, strong_form: dict, strong_warnings: list[dict]) -> tuple[dict, list[dict]]:
    """Keep both readings of the critical fields visible, instead of letting the second silently replace the first.

    The strong model's value stays in the form (also when it is empty: e.g. a gas bill has no electricity
    supply number, and the cheap model may have invented one). Where the cheap model read something
    else, a ⚠ shows that reading, so the user confirms which one is on the bill.
    """
    form, warnings = dict(strong_form), list(strong_warnings)
    for f in sorted(CRITICAL_FIELDS):
        mine, other = form.get(f, ""), cheap.get(f, "")
        if not other or _same(f, mine, other):
            continue
        warnings.append({"field": f, "message": f"Η πρώτη ανάγνωση έδωσε «{other}». Έλεγξε στον λογαριασμό ποιο ισχύει."})
    return form, warnings


def check_submission(form: dict, confirmed: list[str]) -> tuple[dict, list[str], str | None, str | None]:
    """Server-side rules for a submitted form (the page's own checks can be bypassed).

    Returns (cleaned form, bad fields, message, field the user must confirm). No bad fields = accept.
    """
    clean = {k: (v or "").strip() for k, v in form.items()}
    empty = [k for k, v in clean.items() if not v]
    if empty:
        return clean, empty, "Συμπλήρωσε όλα τα πεδία.", None
    clean["postal_code"], msg = format_postal_code(clean["postal_code"])
    if msg:
        return clean, ["postal_code"], msg, None
    if not re.fullmatch(r"[\d\s\-/.]+", clean["supply_number"]):
        return clean, ["supply_number"], "Ο αριθμός παροχής έχει μόνο ψηφία.", None
    n = len(digits(clean["supply_number"]))
    if n == 11 and "supply_number" not in confirmed:
        # Some bills (NRG) print 11 digits. We never invent the 12th, and a length check is not a check-digit check.
        return clean, ["supply_number"], ("Ο αριθμός παροχής έχει 11 ψηφία αντί για 12. "
                                          "Επιβεβαίωσε ότι είναι γραμμένος όπως στον λογαριασμό."), "supply_number"
    if n not in (11, 12):
        return clean, ["supply_number"], f"Ο αριθμός παροχής έχει {n} ψηφία, ενώ αναμένονται 12.", None
    clean["supply_number"] = format_supply_number(clean["supply_number"])[0]
    return clean, [], None, None
