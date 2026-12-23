from __future__ import annotations

import uuid
from typing import Annotated

from pydantic import Field, StringConstraints

from app.schemas.identity import In, Out

#: A name in mail that holds an address or a bracket could pass for another sender.
Sender = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=80, pattern=r"^[^<>@\"\x00-\x1f]*$")
]
Colour = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


def _words(size: int) -> object:
    return StringConstraints(strip_whitespace=True, max_length=size)


class PortalWords(In):
    heading: Annotated[str, _words(80)] = ""
    welcome: Annotated[str, _words(400)] = ""
    help: Annotated[str, _words(200)] = ""


class BrandingIn(In):
    """Hazard colours are not here: they mean the same everywhere."""

    brand_colour: Colour
    accent_colour: Colour | None = None
    logo_upload_id: uuid.UUID | None = None
    sender_name: Sender = ""
    words: dict[str, PortalWords] = Field(default_factory=dict, max_length=20)
    row_version: int = Field(ge=0)


class PortalOut(Out):
    """What anybody sees who opens the sign-in page. ``known`` is false for a wrong code."""

    known: bool
    name: str
    default_language: str
    brand_colour: str
    accent_colour: str
    logo_url: str | None
    words: dict[str, PortalWords]
    #: People can sign in with the account they have at the organisation.
    sso: bool


class PortalHere(Out):
    """Whose address this is. Both are null at the common address."""

    org: str | None
    portal: PortalOut | None


class BrandingOut(PortalOut):
    logo_upload_id: uuid.UUID | None
    sender_name: str
    sender_address: str
    #: The client's own address, if this installation has one.
    portal_url: str | None
    row_version: int
