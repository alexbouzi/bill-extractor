"""Data shapes. BillFields = what the model returns; FormData = what the user submits."""
from typing import Literal, get_args, get_origin

from pydantic import BaseModel, Field

FORM_FIELDS = ("full_name", "street", "postal_code", "city", "supply_number")


class BillFields(BaseModel):
    """Model output (prompt v3). Empty string means "not found on the bill".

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


DocumentType = Literal["electricity", "other", "unknown"]


class BillFieldsV5(BillFields):
    """Prompt v5 adds what kind of document it is, and where the supply address was read from."""
    document_type: DocumentType = Field(description="electricity bill, other document (gas, water...), or unknown")
    supply_address_label: str = Field(description="Label printed next to the address put in supply_*")


# Each prompt version asks for its own fields: the schema sent to the model must match the prompt.
SCHEMAS: dict[str, type[BillFields]] = {"extract_v3": BillFields, "extract_v5": BillFieldsV5}


def schema_for(prompt_version: str) -> type[BillFields]:
    return SCHEMAS.get(prompt_version, BillFields)


def json_schema(cls: type[BaseModel]) -> dict:
    """Plain JSON schema for providers that take one (Claude, OpenAI strict mode): all fields required strings."""
    props = {}
    for name, f in cls.model_fields.items():
        props[name] = ({"type": "string", "enum": list(get_args(f.annotation))}
                       if get_origin(f.annotation) is Literal else {"type": "string"})
    return {"type": "object", "properties": props, "required": list(cls.model_fields), "additionalProperties": False}


BILL_JSON_SCHEMA = json_schema(BillFields)


class FormData(BaseModel):
    full_name: str = Field(max_length=200)
    street: str = Field(max_length=200)
    postal_code: str = Field(max_length=20)
    city: str = Field(max_length=200)
    supply_number: str = Field(max_length=40)


class Submission(BaseModel):
    """What the page sends. The model's form and the measurements stay on the server, under extraction_id."""
    form: FormData
    extraction_id: str | None = Field(default=None, max_length=64)  # None = typed by hand (reading failed)
    confirmed: list[Literal["supply_number"]] = []  # warnings the user explicitly accepted
