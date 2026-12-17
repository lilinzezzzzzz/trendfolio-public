"""统一研究配置；读取失败时拒绝运行，不静默退回默认配置。"""

import hashlib
import json
from datetime import time
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .domain.strategy import StrategyParameters

PROJECT_ROOT = Path(__file__).resolve().parents[2]
Slot = Literal["premarket", "midday", "close"]
AkshareDailyInterface = Literal["fund_etf_hist_em"]
MinuteInterface = Literal["fund_etf_hist_min_em"]


class ConfigModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class StrategySettings(ConfigModel):
    fast_ma_window: int = Field(
        ge=2, le=120, title="短期均线窗口", description="交易日，决定短期价格与均线方向"
    )
    slow_ma_window: int = Field(
        ge=3, le=250, title="中期均线窗口", description="交易日，必须大于短期窗口"
    )
    slope_periods: int = Field(
        ge=1, le=20, title="斜率比较周期", description="将当前均线与多少个交易日前比较"
    )
    structure_window: int = Field(
        ge=5, le=120, title="高低点窗口", description="比较前后两个同样长度的交易日窗口"
    )
    confirmation_closes: int = Field(
        ge=1,
        le=10,
        title="连续确认天数",
        description="连续多少个收盘日同类才确认；影响下降趋势的动作提示",
    )
    slope_threshold_pct: float = Field(
        ge=0,
        le=10,
        title="均线方向阈值",
        description="百分比；向上需大于阈值，向下需小于负阈值，等于边界不判定方向",
    )

    @model_validator(mode="after")
    def ordered_windows(self) -> Self:
        if self.fast_ma_window >= self.slow_ma_window:
            raise ValueError("短期均线窗口必须小于中期均线窗口")
        return self

    def parameters(self) -> StrategyParameters:
        return StrategyParameters(**self.model_dump())


class TdxServerSettings(ConfigModel):
    host: str
    port: int = Field(ge=1, le=65535)

    @model_validator(mode="after")
    def ipv4_address(self) -> Self:
        IPv4Address(self.host)
        return self


class TdxSettings(ConfigModel):
    servers: list[TdxServerSettings] = Field(min_length=1, max_length=3)
    timeout_seconds: int = Field(ge=1, le=10)

    @model_validator(mode="after")
    def unique_servers(self) -> Self:
        if len({(server.host, server.port) for server in self.servers}) != len(self.servers):
            raise ValueError("通达信服务器不能重复")
        return self


class DailySettings(ConfigModel):
    source: Literal["tdx", "eastmoney"]
    history_lookback_days: int = Field(ge=120, le=3650)
    timeout_seconds: int = Field(ge=5, le=120)
    max_attempts: int = Field(ge=1, le=3)
    retry_backoff_seconds: int = Field(ge=0, le=30)
    failure_policy: Literal["mark_and_preserve"]


class IntradaySettings(ConfigModel):
    source: Literal["eastmoney", "sina"]
    fallback_source: Literal["eastmoney", "sina", "none"]
    timeout_seconds: int = Field(ge=5, le=120)

    @model_validator(mode="after")
    def distinct_fallback(self) -> Self:
        if self.source == self.fallback_source:
            raise ValueError("午间主来源与备用来源不能相同")
        return self


class EastmoneySettings(ConfigModel):
    daily_interface: AkshareDailyInterface
    intraday_interface: MinuteInterface
    timeout_seconds: int = Field(ge=5, le=120)


class TdxSourceSettings(TdxSettings):
    interface: Literal["tdx_mac_daily"]


class SinaSettings(ConfigModel):
    interface: Literal["hq_quote"]
    url_template: str = Field(min_length=1, max_length=200)
    referer: str = Field(min_length=1, max_length=200)
    timeout_seconds: int = Field(ge=3, le=30)

    @model_validator(mode="after")
    def supported_endpoint(self) -> Self:
        if self.url_template.count("{symbol}") != 1:
            raise ValueError("url_template 必须且只能包含一个 {symbol} 占位符")
        url = self.url_template.replace("{symbol}", "sh000000")
        if "{" in url or "}" in url or "{symbol}" in urlsplit(self.url_template).netloc:
            raise ValueError("url_template 的占位符只能用于路径，且不支持其他模板字段")
        for value in (url, self.referer):
            parsed = urlsplit(value)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.query
                or parsed.fragment
                or any(
                    character.isspace() or ord(character) < 32 or ord(character) == 127
                    for character in value
                )
            ):
                raise ValueError(
                    "新浪 URL 与 Referer 必须为不含认证信息、查询参数或片段的 HTTPS URL"
                )
            _ = parsed.port
        return self


class HithinkSettings(ConfigModel):
    enabled: bool
    base_url: Literal["https://fuyao.aicubes.cn"]
    credentials_file: str = Field(
        pattern=r"^(configs/app\.credentials\.toml|(?:~/|/)[^\x00\r\n]+)$"
    )
    timeout_seconds: int = Field(ge=1, le=120)
    max_attempts: int = Field(ge=1, le=3)
    retry_backoff_seconds: int = Field(ge=0, le=30)

    def credentials_path(self) -> Path:
        """相对路径以项目根为基准，配置校验阶段不读取凭据。"""
        return PROJECT_ROOT / Path(self.credentials_file).expanduser()


class SourcesSettings(ConfigModel):
    eastmoney: EastmoneySettings
    sina: SinaSettings
    tdx: TdxSourceSettings
    hithink: HithinkSettings

    def fingerprint_payload(self) -> dict[str, Any]:
        """同花顺尚未参与采集，保留既有行情来源的指纹。"""
        return self.model_dump(mode="json", exclude={"hithink"})


class DataSettings(ConfigModel):
    daily: DailySettings
    intraday: IntradaySettings
    sources: SourcesSettings

    def daily_request_fingerprint(self) -> str:
        # 指纹描述实际采集器及请求参数；仅重排配置分组不使已有健康批次失效。
        payload = {
            "provider": "tdx" if self.daily.source == "tdx" else "akshare",
            "history_lookback_days": self.daily.history_lookback_days,
        }
        if self.daily.source == "tdx":
            payload["daily_interface"] = self.sources.tdx.interface
            payload["tdx"] = self.sources.tdx.model_dump(exclude={"interface"})
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def intraday_request_fingerprint(self) -> str:
        profiles = {
            "eastmoney": {"interface": self.sources.eastmoney.intraday_interface},
            "sina": {
                "interface": self.sources.sina.interface,
                "url_template": self.sources.sina.url_template,
                "referer": self.sources.sina.referer,
            },
        }
        sources = [self.intraday.source]
        if self.intraday.fallback_source != "none":
            sources.append(self.intraday.fallback_source)
        payload = {
            "source": self.intraday.source,
            "fallback_source": self.intraday.fallback_source,
            "requests": {source: profiles[source] for source in sources},
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class StorageSettings(ConfigModel):
    workflow_dir: str = Field(min_length=1)
    lock_poll_seconds: float = Field(gt=0)
    lock_timeout_seconds: float = Field(gt=0)

    @model_validator(mode="after")
    def private_location(self) -> Self:
        path = Path(self.workflow_dir)
        if ".." in path.parts or (
            not path.is_absolute() and (not path.parts or path.parts[0] != "private")
        ):
            raise ValueError("研究留档位置必须是项目 private/ 下的相对路径")
        return self


class SlotSettings(ConfigModel):
    window_start: str = Field(pattern=r"^\d{2}:\d{2}$")
    deadline: str = Field(pattern=r"^\d{2}:\d{2}$")

    def clock(self, name: str) -> time:
        return time.fromisoformat(getattr(self, name))

    @model_validator(mode="after")
    def ordered_window(self) -> Self:
        if not self.clock("window_start") < self.clock("deadline"):
            raise ValueError("手动分析窗口必须满足开始时间 < 截止时间")
        return self


class Slots(ConfigModel):
    premarket: SlotSettings
    midday: SlotSettings
    close: SlotSettings

    def get(self, slot: Slot) -> SlotSettings:
        return getattr(self, slot)


class ResearchSettings(ConfigModel):
    version: Literal[7]
    timezone: Literal["Asia/Shanghai"]
    data: DataSettings
    storage: StorageSettings
    context_note_limit: int = Field(ge=1, le=10)
    slots: Slots
    strategy: StrategySettings

    @model_validator(mode="after")
    def market_windows(self) -> Self:
        bounds = {
            "premarket": (time(0), time(9, 15)),
            "midday": (time(11, 35), time(12, 55)),
            "close": (time(15, 30), time(23, 59)),
        }
        for slot, (start, end) in bounds.items():
            spec = self.slots.get(slot)
            if spec.clock("window_start") < start or spec.clock("deadline") > end:
                raise ValueError(f"{slot}运行窗口超出已支持的交易时段边界")
        return self

    def storage_path(self) -> Path:
        return (PROJECT_ROOT / self.storage.workflow_dir).resolve()

    def fingerprint_payload(self, *, include_strategy: bool = True) -> dict[str, Any]:
        """供研究版本及采集指纹共用，数据库策略不依赖内置策略参数。"""
        payload = self.model_dump(exclude=set() if include_strategy else {"strategy"})
        payload["data"]["sources"] = self.data.sources.fingerprint_payload()
        return payload

    def fingerprint(self) -> str:
        return hashlib.sha256(
            json.dumps(self.fingerprint_payload(), sort_keys=True).encode()
        ).hexdigest()


def config_path() -> Path:
    # 延迟导入避免应用配置与研究配置模型的定义环。
    from .config import settings

    return settings._source_file


def load_settings() -> ResearchSettings:
    from .config import settings

    return settings.research
