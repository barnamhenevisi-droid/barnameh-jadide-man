"""Answer of the signature test (signature_check.py): every signature field of one page."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator


class SignatureField(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    label: str
    role: Literal["versicherungsnehmer", "versicherte_person", "beitragszahler", "kontoinhaber", "vermittler", "other"]
    signed: Literal["yes", "no", "unclear"]
    electronic: bool
    date: Literal["filled", "empty", "no_field"]

    @field_validator("label", mode="before")
    @classmethod
    def strip(cls, value):
        return value.strip() if isinstance(value, str) else value


class SignatureResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    fields: list[SignatureField]


def decode(answer):
    """SignatureResponse as a dict from a pydantic object, a dict or a JSON string (also inside ``` fences)."""
    if isinstance(answer, BaseModel):
        answer = answer.model_dump()
    if isinstance(answer, str):
        value = answer.strip()
        if value.startswith("```") and value.endswith("```"):
            value = "\n".join(value.splitlines()[1:-1])
        return SignatureResponse.model_validate_json(value).model_dump()
    return SignatureResponse.model_validate(answer).model_dump()
