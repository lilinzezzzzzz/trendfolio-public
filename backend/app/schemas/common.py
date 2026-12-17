from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, json_schema_serialization_defaults_required=True
    )


class ErrorDetail(BaseModel):
    model_config = ConfigDict(title="字段错误详情")

    field: str = Field(title="字段")
    message: str = Field(title="说明信息")


class ErrorResponse(BaseModel):
    model_config = ConfigDict(title="错误响应")

    code: str = Field(title="错误代码")
    message: str = Field(title="说明信息")
    details: list[ErrorDetail] = Field(default_factory=list, title="详细信息")
    request_id: str = Field(title="请求 ID")


class HealthResponse(BaseModel):
    model_config = ConfigDict(title="健康检查响应")

    status: str = Field(title="状态")
    database: str = Field(title="数据库状态")
