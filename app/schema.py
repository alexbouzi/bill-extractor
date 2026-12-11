"""Data shapes. BillFields = what the model returns; FormData = what the user submits."""
from pydantic import BaseModel, Field

FORM_FIELDS = ("full_name", "street", "postal_code", "city", "supply_number")


class BillFields(BaseModel):
    """Model output. Empty string means "not found on the bill".

    Supply (property) and mailing addresses are kept apart: the contract is for the
    supply, but many bills are mailed elsewhere.
    """
    full_name: str = Field(description="Account holder")
    supply_street: str = Field(description="Street and number of the supplied property")
    supply_postal_code: str
    supply_city: str
    mailing_street: str = Field(description="Street and number of the correspondence address")
    mailing_postal_code: str
    mailing_city: str
    supply_number: str = Field(description="HEDNO supply number (Αριθμός παροχής)")


class FormData(BaseModel):
    full_name: str
    street: str
    postal_code: str
    city: str
    supply_number: str


class Submission(BaseModel):
    form: FormData
    extracted_form: FormData
    meta: dict = {}
