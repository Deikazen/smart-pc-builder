from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, StrictBool, StrictInt, StrictStr, field_validator

Category = Literal["CPU", "MB", "RAM", "GPU", "PSU", "STORAGE", "CASE", "COOLER"]
MAX_SAFE_INTEGER = 9_007_199_254_740_991

NonEmptyStr = Annotated[str, StringConstraints(strict=True, min_length=1)]


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    version: NonEmptyStr
    budget_idr: StrictInt = Field(gt=0, le=MAX_SAFE_INTEGER)
    selections: dict[Category, NonEmptyStr] = Field(default_factory=dict)
    revision: StrictInt = Field(ge=0, le=MAX_SAFE_INTEGER)


class BuildRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run_id: NonEmptyStr
    name: NonEmptyStr

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= 100:
            raise ValueError("Nama build harus 1-100 karakter.")
        return value


class ImportComponent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sku: NonEmptyStr
    category: Category
    name: NonEmptyStr
    brand: StrictStr | None = None
    price_idr: StrictInt = Field(ge=0, le=MAX_SAFE_INTEGER)
    specs: dict[str, Any]
    source_url: StrictStr | None = None
    checked_at: datetime | None = None
    image_url: StrictStr | None = None
    synthetic: StrictBool


class ImportCatalogRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    version: NonEmptyStr
    label: str
    synthetic: StrictBool
    components: list[ImportComponent] = Field(min_length=1)
