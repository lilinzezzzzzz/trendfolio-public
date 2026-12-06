"""研究标的管理契约，不包含持仓数量或资金字段。"""

from pydantic import Field, field_validator

from .portfolio import StrictModel


class ResearchTargetInput(StrictModel):
    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=50)

    @field_validator("name")
    @classmethod
    def meaningful_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("标的名称不能为空白")
        return value.strip()


class ResearchTargetOutput(ResearchTargetInput):
    revision: int
    created_at: str
    updated_at: str


class ResearchTargetResult(StrictModel):
    created: bool
    target: ResearchTargetOutput
    context_warning: str | None


class ResearchTargetRemoval(StrictModel):
    removed: bool
    context_warning: str | None
