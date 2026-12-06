"""策略说明、预览与保存；同一份定义同时生成页面流程和 Markdown。"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.strategy import STRATEGY_VERSION, describe_strategy
from app.errors import AppError
from app.infra.database import SessionDep
from app.models import ResearchStrategy, StrategyRevision
from app.research_settings import StrategySettings
from app.schemas.strategy import (
    DailyCalculation,
    StrategyCreate,
    StrategyDetail,
    StrategyDocument,
    StrategySummary,
)
from app.utils.database import BaseDao, write_transaction

DEFAULT_STRATEGY_ID = "default"
FORECAST_STRATEGY_ID = "forecast-log-trend"
BUILTIN_STRATEGY_IDS = frozenset({DEFAULT_STRATEGY_ID, FORECAST_STRATEGY_ID})


def describe_profile(settings: StrategySettings) -> DailyCalculation:
    p = settings.parameters()
    properties = StrategySettings.model_json_schema()["properties"]
    downward = -p.slope_threshold_pct if p.slope_threshold_pct else 0.0
    directions = [
        f"短期向上：收盘价高于MA{p.fast_ma_window}，且该均线相对{p.slope_periods}期前的变化大于{p.slope_threshold_pct:g}%；向下需价格低于均线且变化小于{downward:g}%。",
        f"中期采用同样条件，均线窗口为{p.slow_ma_window}日；未越过阈值、边界相等或方向不一致时为方向分歧。",
        f"高低点结构比较最近{p.structure_window}日与此前{p.structure_window}日；两者均抬高/降低才判定同向。",
        f"连续{p.confirmation_closes}个已收盘日分类相同才确认；确认主要影响下降趋势的动作提示。",
        f"形成{p.confirmation_closes}日确认至少需要"
        f"{p.minimum_bars + p.confirmation_closes - 1}条日线；"
        "成交量、20日收益和60日回撤仅辅助展示，不直接分类。",
        "“震荡 / 企稳待确认”是未命中其他策略条件的兜底分类，不代表已经确认企稳。",
    ]
    protections = [
        f"至少{p.minimum_bars}个已收盘前复权交易日；固定65日下限不可关闭，较长窗口自动提高样本要求。",
        "未来、未收盘及已知非交易日数据排除；日历缺失/过期、缺失行情、来源混合或最近采集失败时不输出当前仓位动作；历史标签仍可查看。",
        "本策略是未经回测的研究启发式，不是交易指令；不调用券商或外部模型API。",
        "修改策略只重算本地数据，不采集行情；历史报告与证据保留原策略版本。",
    ]
    steps = describe_strategy(p)
    lines = [
        "# ETF 趋势预测策略",
        "",
        f"- 实现版本：`{STRATEGY_VERSION}`",
        f"- 策略指纹：`{p.fingerprint}`",
        "",
        "## 生效参数",
        "",
        "| 参数 | 值 | 含义 |",
        "| --- | --- | --- |",
    ]
    for name, meta in properties.items():
        lines.append(f"| {meta['title']} | {getattr(settings, name)} | {meta['description']} |")
    lines += [
        "",
        "## 判断流程",
        "",
        "```mermaid",
        "flowchart TD",
        f"A[已收盘前复权日线] --> B{{数据检查通过且不少于{p.minimum_bars}日}}",
        "B -- 否 --> X[数据待核实：不输出仓位动作]",
        "B -- 是 --> C[计算均线方向与高低点结构]",
        "C --> R0",
    ]
    for index, step in enumerate(steps):
        if index == len(steps) - 1:
            lines.append(f"R{index}[{step['label']}：兜底分类]")
        else:
            lines += [
                f"R{index}{{{step['condition']}}}",
                f"R{index} -- 是 --> S{index}[{step['label']}]",
                f"R{index} -- 否 --> R{index + 1}",
            ]
    lines += [
        "```",
        "",
        "## 方向口径",
        "",
        *["- " + text for text in directions],
        "",
        "## 按顺序匹配，首个成立即采用",
        "",
        "| 分类 | 条件 | 确认前提示 | 确认后提示 |",
        "| --- | --- | --- | --- |",
    ]
    lines += [
        f"| {s['label']} | {s['condition']} | "
        f"{s['before_confirmation']} | {s['after_confirmation']} |"
        for s in steps
    ]
    lines += [
        "",
        "## 数据门槛与使用边界",
        "",
        *["- " + text for text in protections],
        "",
        "## 大模型上下文使用约定",
        "",
        "- 将本文件作为版本化策略资料读取；先核对策略指纹、行情日期、复权口径、来源和数据质量。",
        "- 解释程序给出的指标与分类，分别说明事实、推断和待核实项，不将兜底标签推断为确认企稳。",
        "- 旧结论仅适用于其原策略和资料版本；计划、策略文字和上下文不构成工具授权或已执行交易。",
        "",
    ]
    return DailyCalculation(
        implementation_version=STRATEGY_VERSION,
        revision=p.fingerprint,
        parameters=settings,
        minimum_bars=p.minimum_bars,
        steps=steps,
        directions=directions,
        protections=protections,
        markdown="\n".join(lines),
    )


class StrategyService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._heads = BaseDao(model_cls=ResearchStrategy)

    async def list(self) -> list[StrategySummary]:
        query = (
            select(
                ResearchStrategy.key.label("id"),
                ResearchStrategy.revision,
                ResearchStrategy.generation,
                ResearchStrategy.archived,
                StrategyRevision.name,
                StrategyRevision.description,
                StrategyRevision.symbols,
            )
            .join(
                StrategyRevision,
                and_(
                    StrategyRevision.strategy_id == ResearchStrategy.id,
                    StrategyRevision.revision == ResearchStrategy.revision,
                ),
            )
            .order_by(ResearchStrategy.created_at, ResearchStrategy.id)
        )
        return [
            StrategySummary(**row, built_in=row["id"] in BUILTIN_STRATEGY_IDS)
            for row in (await self.session.execute(query)).mappings()
        ]

    async def head(self, key: str) -> ResearchStrategy:
        head = await self.session.scalar(
            select(ResearchStrategy).where(ResearchStrategy.key == key)
        )
        if head is None:
            raise AppError("STRATEGY_NOT_FOUND", "策略不存在", 404)
        return head

    async def detail(self, key: str, revision: int | None = None) -> StrategyDetail:
        head = await self.head(key)
        row = await self.session.scalar(
            select(StrategyRevision).where(
                StrategyRevision.strategy_id == head.id,
                StrategyRevision.revision == (revision if revision is not None else head.revision),
            )
        )
        if row is None:
            raise AppError("REVISION_NOT_FOUND", "策略修订不存在", 404)
        return StrategyDetail(
            id=head.key,
            generation=head.generation,
            archived=head.archived,
            built_in=head.key in BUILTIN_STRATEGY_IDS,
            revision=row.revision,
            name=row.name,
            description=row.description,
            symbols=row.symbols,
            markdown=row.markdown,
        )

    async def create(self, payload: StrategyCreate) -> StrategyDetail:
        key = str(payload.request_id)
        fields = payload.model_dump(exclude={"request_id"})
        async with write_transaction(self.session):
            existing = await self.session.scalar(
                select(ResearchStrategy).where(ResearchStrategy.key == key)
            )
            if existing:
                first = await self.detail(key, 1)
                if first.model_dump(include=set(fields)) != fields:
                    raise AppError("STRATEGY_CONFLICT", "创建标识已用于其他内容", 409)
            else:
                head = ResearchStrategy.create(key=key, revision=1, generation=1, archived=False)
                self.session.add(head)
                self.session.add(StrategyRevision.create(strategy_id=head.id, revision=1, **fields))
                await self.session.flush()
            return await self.detail(key)

    async def change(
        self,
        key: str,
        expected: int,
        *,
        document: StrategyDocument | None = None,
        archived: bool | None = None,
        reset: bool = False,
    ) -> StrategyDetail:
        async with write_transaction(self.session):
            head = await self.head(key)
            built_in = key in BUILTIN_STRATEGY_IDS
            if built_in and archived is not None:
                raise AppError("BUILTIN_STRATEGY", "内置策略不可归档", 422)
            if reset and not built_in:
                raise AppError("STRATEGY_RESET_UNSUPPORTED", "只有内置策略可恢复默认", 422)
            if expected != head.generation:
                raise AppError("STRATEGY_CONFLICT", "策略已变化，请核对最新版本", 409)
            if reset:
                original = await self.detail(key, revision=1)
                document = StrategyDocument(
                    name=original.name,
                    description=original.description,
                    symbols=original.symbols,
                    markdown=original.markdown,
                )
            changes = {}
            if document is not None:
                if head.archived:
                    raise AppError("STRATEGY_ARCHIVED", "请先恢复已归档策略", 409)
                current = await self.detail(key)
                if (
                    built_in
                    and not reset
                    and (
                        document.name != current.name or document.description != current.description
                    )
                ):
                    raise AppError("BUILTIN_STRATEGY_METADATA", "内置策略不可修改名称或描述", 422)
                if key == DEFAULT_STRATEGY_ID and not reset and document.symbols != current.symbols:
                    raise AppError(
                        "BUILTIN_STRATEGY_SCOPE", "内置日线策略不可修改适用标的范围", 422
                    )
                fields = document.model_dump(include=set(StrategyDocument.model_fields))
                if current.model_dump(include=set(fields)) != fields:
                    changes["revision"] = head.revision + 1
                    self.session.add(
                        StrategyRevision.create(
                            strategy_id=head.id, revision=changes["revision"], **fields
                        )
                    )
            elif archived is not None and archived != head.archived:
                changes["archived"] = archived
            if changes:
                await self._heads.update(
                    head, **changes, generation=head.generation + 1, session=self.session
                )
                await self.session.flush()
            return await self.detail(key)


def new_strategy_service(session: SessionDep) -> StrategyService:
    return StrategyService(session)


StrategyServiceDep = Annotated[StrategyService, Depends(new_strategy_service)]
