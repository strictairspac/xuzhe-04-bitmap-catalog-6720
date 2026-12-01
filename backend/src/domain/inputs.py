from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Label = Annotated[str, StringConstraints(min_length=1, max_length=40, strip_whitespace=True)]
Dimension = Literal["rack", "fiber", "grade", "access"]


class Film(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: Label
    rack: Label
    fiber: Label
    grade: Label
    access: Label


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    dimension: Dimension
    values: list[Label] = Field(min_length=1, max_length=12)


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    films: list[Film] = Field(min_length=1, max_length=4096)
    include: list[Rule] = Field(default_factory=list, max_length=12)
    exclude: list[Rule] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def unique_codes(self):
        if len({film.code for film in self.films}) != len(self.films):
            raise ValueError("底片编号必须唯一")
        return self
