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
    supply_city: str = Field(description="Broader city/prefecture printed for the supply, if any")
    supply_area: str = Field(description="Most specific town/area printed for the supply")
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


# Plain JSON schema for providers that take one (Claude, OpenAI strict mode): all fields required strings.
BILL_JSON_SCHEMA = {
    "type": "object",
    "properties": {name: {"type": "string"} for name in BillFields.model_fields},
    "required": list(BillFields.model_fields),
    "additionalProperties": False,
}
