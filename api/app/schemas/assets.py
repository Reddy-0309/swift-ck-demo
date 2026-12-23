"""The asset library over HTTP."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from app.schemas.identity import In, Out
from app.schemas.knowledge import RowVersion

AssetKind = Literal[
    "brand_kit", "template", "character", "image", "icon", "audio", "music", "video", "font",
    "document",
]  # fmt: skip
RightsState = Literal["valid", "expiring", "expired"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Colour(In):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    value: Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
    use: Annotated[str, Field(max_length=200)] = ""


class AssetIn(In):
    title: Name
    kind: AssetKind
    rights_id: uuid.UUID
    kit_id: uuid.UUID | None = None
    alt_text: Annotated[str, Field(max_length=500)] = ""
    note: Annotated[str, Field(max_length=2000)] = ""
    colours: Annotated[list[Colour], Field(max_length=30)] = Field(default=[])

    @model_validator(mode="after")
    def _kit(self) -> Self:
        if self.kind != "brand_kit" and self.colours:
            raise ValueError("Only a brand kit has colours")
        if self.kind == "brand_kit" and self.kit_id:
            raise ValueError("A brand kit cannot be inside another one")
        return self


class AssetNew(AssetIn):
    upload_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _file(self) -> Self:
        if self.kind == "brand_kit" and self.upload_id:
            raise ValueError("A brand kit has no file of its own")
        if self.kind in ("image", "icon", "character") and not self.upload_id:
            raise ValueError("Upload the picture")
        return self


class AssetChange(AssetIn):
    archived: bool = False
    row_version: RowVersion


class AssetOut(Out):
    id: uuid.UUID
    title: str
    kind: AssetKind
    rights_id: uuid.UUID
    rights: str
    rights_state: RightsState
    expires_at: datetime | None
    kit_id: uuid.UUID | None
    alt_text: str
    note: str
    colours: list[Colour]
    archived_at: datetime | None
    filename: str | None
    media_type: str | None
    url: str | None
    row_version: int


class Declared(In):
    """The asset is inside this video or package, where the system cannot see it."""

    video_id: uuid.UUID | None = None
    courseware_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.video_id is None) == (self.courseware_id is None):
            raise ValueError("Choose one video or one package")
        return self


class UseOut(Out):
    #: Null when a guide's media names the rights directly.
    asset_id: uuid.UUID | None
    kind: Literal["course", "guide", "strings"]
    id: uuid.UUID
    title: str
    #: Learners or workers see it now.
    live: bool
    #: Somebody declared it, so that the declaration can be taken back.
    declared: list[uuid.UUID]


class RightsUse(Out):
    rights_id: uuid.UUID
    title: str
    holder: str
    kind: str
    expires_at: datetime | None
    state: RightsState
    uses: list[UseOut]
