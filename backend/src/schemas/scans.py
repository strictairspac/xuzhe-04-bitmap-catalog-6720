from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

ClientRef = Annotated[str, StringConstraints(min_length=1, max_length=120, strip_whitespace=True)]
RackLabel = Annotated[str, StringConstraints(min_length=1, max_length=40, strip_whitespace=True)]
Code = Annotated[str, StringConstraints(min_length=1, max_length=40, strip_whitespace=True)]

_ALIASES = {"success": "success", "failure": "failure", "成功": "success", "失败": "failure"}


class FilmReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: Code
    outcome: Literal["success", "failure", "成功", "失败"]

    @field_validator("outcome")
    @classmethod
    def canonical_outcome(cls, value: str) -> str:
        return _ALIASES[value]


class PackageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package_id: ClientRef
    rack: RackLabel
    films: list[FilmReport] = Field(min_length=1, max_length=4096)
