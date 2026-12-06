"""策略参数、固定条件及其说明；不读取配置、行情或执行交易。"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass

STRATEGY_VERSION = "trend-strategy-0.2.0"
LABELS = {
    "unknown": "数据不足",
    "uptrend": "上升趋势",
    "pullback": "上升中的回调",
    "weakening": "趋势转弱",
    "downtrend": "下降趋势",
    "rebound": "下降中的反弹",
    "stabilizing": "震荡 / 企稳待确认",
}
ACTION_LABELS = {
    "await_data": "数据待核实，暂不输出仓位动作",
    "hold": "保持仓位，观察结构是否延续",
    "warning": "提高警戒，暂停机械补仓并评估降风险",
    "review_reduce": "复核分批减仓方案，不以等待回本为前提",
    "observe": "保持观察，不因一日反弹追补仓位",
}


@dataclass(frozen=True)
class StrategyParameters:
    fast_ma_window: int
    slow_ma_window: int
    slope_periods: int
    structure_window: int
    confirmation_closes: int
    slope_threshold_pct: float

    @property
    def minimum_bars(self) -> int:
        return max(65, self.slow_ma_window + self.slope_periods, self.structure_window * 2)

    @property
    def fingerprint(self) -> str:
        data = {"implementation": STRATEGY_VERSION, "parameters": asdict(self)}
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class StrategyDefinition:
    state: str
    all_of: tuple[str, ...]
    any_of: tuple[str, ...] = ()

    def matches(self, features: Mapping[str, bool]) -> bool:
        return all(features[key] for key in self.all_of) and (
            not self.any_of or any(features[key] for key in self.any_of)
        )


DEFINITIONS = (
    StrategyDefinition(
        "downtrend",
        ("fast_down", "slow_down", "fast_below_slow", "structure_down"),
    ),
    StrategyDefinition("rebound", ("slow_down", "fast_up")),
    StrategyDefinition("uptrend", ("fast_up", "slow_up", "fast_above_slow", "structure_up")),
    StrategyDefinition("pullback", ("slow_up", "below_fast", "not_structure_down")),
    StrategyDefinition("weakening", ("fast_down",), ("structure_down", "below_previous_low")),
    StrategyDefinition("stabilizing", ()),
)


def action_for(state: str, confirmed: bool, current: bool = True) -> str:
    if not current:
        return "await_data"
    if state == "downtrend":
        return "review_reduce" if confirmed else "warning"
    if state in {"weakening", "rebound"}:
        return "warning"
    if state in {"uptrend", "pullback"}:
        return "hold"
    return "observe"


def describe_strategy(parameters: StrategyParameters) -> list[dict[str, str]]:
    p = parameters
    descriptions = {
        "fast_up": "短期向上",
        "fast_down": "短期向下",
        "slow_up": "中期向上",
        "slow_down": "中期向下",
        "fast_below_slow": f"MA{p.fast_ma_window}低于MA{p.slow_ma_window}",
        "fast_above_slow": f"MA{p.fast_ma_window}高于MA{p.slow_ma_window}",
        "structure_up": f"相邻{p.structure_window}日窗口高低点均抬高",
        "structure_down": f"相邻{p.structure_window}日窗口高低点均降低",
        "below_fast": f"收盘价低于MA{p.fast_ma_window}",
        "not_structure_down": "高低点没有同时降低",
        "below_previous_low": f"收盘价跌破前一个{p.structure_window}日窗口最低价",
    }
    rows = []
    for definition in DEFINITIONS:
        terms = [descriptions[key] for key in definition.all_of]
        if definition.any_of:
            terms.append("（" + " 或 ".join(descriptions[key] for key in definition.any_of) + "）")
        rows.append(
            {
                "state": definition.state,
                "label": LABELS[definition.state],
                "condition": " 且 ".join(terms) if terms else "以上条件均未命中（兜底分类）",
                "before_confirmation": ACTION_LABELS[action_for(definition.state, False)],
                "after_confirmation": ACTION_LABELS[action_for(definition.state, True)],
            }
        )
    return rows
