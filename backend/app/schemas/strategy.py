"""网页策略编辑与 Markdown 导出的公开契约。"""

from typing import Annotated
from uuid import UUID

from pydantic import Field, field_validator

from app.research_settings import StrategySettings

from .portfolio import StrictModel


class StrategyStep(StrictModel):
    state: str
    label: str
    condition: str
    before_confirmation: str
    after_confirmation: str


class DailyCalculation(StrictModel):
    implementation_version: str
    revision: str
    parameters: StrategySettings
    minimum_bars: int
    steps: list[StrategyStep]
    directions: list[str]
    protections: list[str]
    markdown: str


class StrategyDocument(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=500)
    symbols: list[Annotated[str, Field(pattern=r"^[0-9]{6}$")]] = Field(max_length=1000)
    markdown: str = Field(min_length=1, max_length=65536)

    @field_validator("name", "description", "markdown")
    @classmethod
    def validate_text(cls, value: str, info):
        if not value.strip():
            raise ValueError("内容不能为空白")
        if info.field_name == "markdown":
            return value.replace("\r\n", "\n").replace("\r", "\n")
        return value.strip()

    @field_validator("symbols")
    @classmethod
    def ordered_symbols(cls, value: list[str]) -> list[str]:
        return sorted(set(value))


class StrategyCreate(StrategyDocument):
    request_id: UUID


class StrategyUpdate(StrategyDocument):
    expected_generation: int = Field(ge=1)


class ArchiveState(StrictModel):
    expected_generation: int = Field(ge=1)
    archived: bool


class StrategyReset(StrictModel):
    expected_generation: int = Field(ge=1)


class StrategySummary(StrictModel):
    id: str
    name: str
    description: str
    symbols: list[str]
    revision: int
    generation: int
    archived: bool
    built_in: bool


class StrategyDetail(StrategySummary):
    markdown: str
