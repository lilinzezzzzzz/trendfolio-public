"""Seed the built-in forecast description in the existing strategy tables."""

from datetime import UTC, datetime
from uuid import uuid7

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    strategies = sa.table(
        "research_strategies",
        sa.column("id", sa.Uuid()),
        sa.column("key", sa.String()),
        sa.column("revision", sa.Integer()),
        sa.column("generation", sa.Integer()),
        sa.column("archived", sa.Boolean()),
        sa.column("creator_type", sa.String()),
        sa.column("created_at", sa.DateTime()),
    )
    revisions = sa.table(
        "strategy_revisions",
        sa.column("id", sa.Uuid()),
        sa.column("strategy_id", sa.Uuid()),
        sa.column("revision", sa.Integer()),
        sa.column("name", sa.String()),
        sa.column("description", sa.String()),
        sa.column("symbols", sa.JSON()),
        sa.column("markdown", sa.String()),
        sa.column("creator_type", sa.String()),
        sa.column("created_at", sa.DateTime()),
    )
    identity = uuid7()
    audit = {"creator_type": "system", "created_at": datetime.now(UTC).replace(tzinfo=None)}
    op.bulk_insert(
        strategies,
        [
            dict(
                id=identity,
                key="forecast-log-trend",
                revision=1,
                generation=1,
                archived=False,
                **audit,
            )
        ],
    )
    op.bulk_insert(
        revisions,
        [
            dict(
                id=uuid7(),
                strategy_id=identity,
                revision=1,
                name="60 日对数趋势外推",
                description="说明未来 5、10、20 个交易日的本地趋势预测方法与历史误差口径。",
                symbols=[],
                markdown=(
                    "# 60 日对数趋势外推\n\n"
                    "实现版本 `log-trend-0.1.0`。\n\n"
                    "## 预测方法\n\n"
                    "- 对最近 60 个已收盘交易日的前复权收盘价取对数，"
                    "用交易日序号做最小二乘线性拟合。\n"
                    "- 分别外推未来 5、10、20 个交易日，与最近收盘价比较，"
                    "得到预期涨跌幅。方向以显示到两位小数的预测涨跌幅正负判定。\n"
                    "- 某个周期至少有 12 个已知历史误差样本后，"
                    "用最近最多 60 个误差的中位数校正，并用 10% 和 90% 分位数给出参考范围。\n"
                    "- 至少有 5 个历史检验起点时，显示最近最多 60 次检验的平均绝对误差，"
                    "以及假设价格不变时的基线误差。\n\n"
                    "## 数据门槛与局限\n\n"
                    "先核对交易日历、已收盘日线、前复权口径、来源、采集批次和资料版本。"
                    "资料条件不足时页面给出原因。\n\n"
                    "参考范围来自历史误差，不代表上涨概率或未来覆盖率。"
                    "历史诊断使用当前前复权快照，不代表可交易回测或策略胜率。\n\n"
                    "此文档用于研究说明，程序预测按页面显示的算法版本运行。\n"
                ),
                **audit,
            )
        ],
    )


def downgrade() -> None:
    raise RuntimeError("irreversible: preserve the built-in strategy document and revisions")
