"""Test data and fake providers shared by the tests. No test ever calls a real API."""
import pymupdf as fitz

from app.providers import ExtractionError
from app.providers.base import ExtractionResult
from app.schema import BillFields


def make_pdf(pages: int = 1) -> bytes:
    """A small A4 PDF built in memory, so tests never need the (non-public) sample bills."""
    doc = fitz.open()
    for i in range(pages):
        doc.new_page(width=595, height=842).insert_text((72, 72), f"Test bill page {i + 1}")
    return doc.tobytes()


# NRG-like bill: supply address differs from the mailing address, check digit not printed.
NRG = BillFields(
    full_name="ΚΑΡΑΓΙΑΝΝΗ ΜΑΡΙΑ", supply_street="ΣΜΥΡΝΗΣ 22", supply_postal_code="13561",
    supply_city="", supply_area="ΑΓ.ΑΝΑΡΓΥΡΟΙ", mailing_street="ΣΜΥΡΝΗΣ 14", mailing_postal_code="13561",
    mailing_city="ΑΓ.ΑΝΑΡΓΥΡΟΙ", supply_number="1-07214837-09")

# A bill that raises no warning.
CLEAN = BillFields(
    full_name="ΠΑΠΑΔΑΚΗΣ ΝΙΚΟΛΑΟΣ", supply_street="ΛΕΥΚΑΔΟΣ 27", supply_postal_code="11362", supply_city="",
    supply_area="ΑΘΗΝΑ", mailing_street="ΛΕΥΚΑΔΟΣ 27", mailing_postal_code="11362", mailing_city="ΑΘΗΝΑ",
    supply_number="1 00527419-03 6")


class Fixed:
    """Always answers with the given fields; counts calls and images received."""

    def __init__(self, model: str, fields: BillFields):
        self.model, self.fields = model, fields
        self.images_seen: list[int] = []

    def extract(self, images, prompt, schema=None):
        self.images_seen.append(len(images))
        return ExtractionResult(fields=self.fields, model=self.model, input_tokens=1000, output_tokens=100, latency_ms=5)


class Down:
    """A model that is out of service."""

    def __init__(self, model: str = "down"):
        self.model = model

    def extract(self, images, prompt, schema=None):
        raise ExtractionError("503")
