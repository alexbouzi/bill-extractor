"""Rules after the model (app/validate.py): field formats, supply vs mailing address, escalation triggers."""
import pytest

from app.validate import build_form, format_city, format_supply_number, needs_escalation
from tests.fakes import CLEAN, NRG


@pytest.mark.parametrize("raw,expected,has_warning", [
    ("1 00527419-03 6", "1 00527419-03 6", False),
    ("221849307-02 5", "2 21849307-02 5", False),
    ("1-07214837-09", "1 07214837-09", True),   # check digit not printed
    ("", "", True),
    ("12345", "12345", True),
])
def test_supply_number(raw, expected, has_warning):
    value, warning = format_supply_number(raw)
    assert value == expected
    assert (warning is not None) == has_warning


def test_supply_address_wins_and_difference_is_flagged():
    form, warnings = build_form(NRG)
    assert form["street"] == "ΣΜΥΡΝΗΣ 22"
    assert any(w["field"] == "street" for w in warnings)


def test_mailing_used_when_supply_missing():
    f = NRG.model_copy(update={"supply_street": "", "supply_area": "", "supply_postal_code": ""})
    form, warnings = build_form(f)
    assert form["street"] == "ΣΜΥΡΝΗΣ 14"
    assert any("Δεν βρέθηκε διεύθυνση παροχής" in w["message"] for w in warnings)


def test_postal_code_from_mailing_is_flagged_and_escalates():
    f = CLEAN.model_copy(update={"supply_postal_code": "", "mailing_postal_code": "11361"})
    form, warnings = build_form(f)
    assert form["postal_code"] == "11361"
    assert any(w["field"] == "postal_code" and "αλληλογραφίας" in w["message"] for w in warnings)
    assert "⚠ postal_code" in needs_escalation(form, warnings)


def test_city_from_mailing_is_flagged():
    f = CLEAN.model_copy(update={"supply_city": "", "supply_area": ""})
    form, warnings = build_form(f)
    assert form["city"] == "ΑΘΗΝΑ"
    assert any(w["field"] == "city" and "αλληλογραφίας" in w["message"] for w in warnings)


def test_clean_bill_has_no_warnings():
    assert build_form(CLEAN)[1] == []


@pytest.mark.parametrize("city,area,expected", [
    ("ΘΕΣΣΑΛΟΝΙΚΗ", "ΚΑΛΑΜΑΡΙΑ", "ΘΕΣΣΑΛΟΝΙΚΗ / ΚΑΛΑΜΑΡΙΑ"),
    ("", "ΑΘΗΝΑ", "ΑΘΗΝΑ"),
    ("ΑΘΗΝΑ", "Αθήνα", "ΑΘΗΝΑ"),   # same place, different spelling: no duplicate
    ("ΘΕΣΣΑΛΟΝΙΚΗ", "ΘΕΣΣΑΛΟΝΙΚΗΣ", "ΘΕΣΣΑΛΟΝΙΚΗ"),  # genitive
    ("ΑΓΙΟΙ ΑΝΑΡΓΥΡΟΙ", "ΑΓ.ΑΝΑΡΓΥΡΟΙ", "ΑΓΙΟΙ ΑΝΑΡΓΥΡΟΙ"),  # abbreviation
])
def test_city_area(city, area, expected):
    assert format_city(city, area) == expected


def test_city_area_matches_mailing_without_warning():
    f = NRG.model_copy(update={"supply_city": "ΘΕΣΣΑΛΟΝΙΚΗ", "supply_area": "ΚΑΛΑΜΑΡΙΑ", "mailing_city": "ΚΑΛΑΜΑΡΙΑ"})
    form, warnings = build_form(f)
    assert form["city"] == "ΘΕΣΣΑΛΟΝΙΚΗ / ΚΑΛΑΜΑΡΙΑ"
    assert not any(w["field"] == "city" for w in warnings)


def test_same_address_two_place_names_are_combined():
    f = NRG.model_copy(update={"supply_street": "ΜΑΚΕΔΟΝΙΑΣ 41", "mailing_street": "ΜΑΚΕΔΟΝΙΑΣ 41",
                               "supply_postal_code": "55134", "mailing_postal_code": "55134",
                               "supply_city": "", "supply_area": "ΘΕΣΣΑΛΟΝΙΚΗ", "mailing_city": "ΚΑΛΑΜΑΡΙΑ"})
    form, warnings = build_form(f)
    assert form["city"] == "ΘΕΣΣΑΛΟΝΙΚΗ / ΚΑΛΑΜΑΡΙΑ"
    assert not any(w["field"] == "city" for w in warnings)


def test_disagreement_between_two_cheap_models_escalates():
    form, warnings = build_form(CLEAN)
    other = dict(form, street="ΛΕΥΚΑΔΟΣ 21")
    assert needs_escalation(form, warnings) == []
    assert needs_escalation(form, warnings, other) == ["διαφωνία street"]
