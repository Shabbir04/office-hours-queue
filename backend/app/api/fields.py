"""Field types that several request bodies share."""

import re
from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints

LUC_EMAIL = re.compile(r"[a-z0-9._%+-]+@luc\.edu")


def required_text(max_length: int) -> StringConstraints:
    """Surrounding spaces are removed, and the field can't be left blank."""
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


def _must_be_luc_edu(email: str) -> str:
    if not LUC_EMAIL.fullmatch(email):
        raise ValueError("Use a luc.edu email address.")
    return email


# A luc.edu address, lowercased and trimmed: "  Ana@LUC.edu " becomes "ana@luc.edu".
LucEmail = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, max_length=254),
    AfterValidator(_must_be_luc_edu),
    Field(examples=["ana@luc.edu"]),
]
