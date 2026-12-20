"""从同一份标的和指数资料提取采集参数，分别标识研究规则与报告模板。"""

import hashlib
import re
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.config import PROJECT_ROOT
from app.providers.volume_price import etf_secid
from app.utils.hashing import json_sha256

RULES = PROJECT_ROOT / "strategies/volume-price"
# 使用项目相对路径，快照内的键与实际来源一致。只纳入决定报告内容的前端依赖。
TEMPLATE_SOURCES = (
    "frontend/scripts/reports/volume-price/render-report.mjs",
    "frontend/scripts/reports/volume-price/artifacts.ts",
    "frontend/scripts/reports/volume-price/chart.mjs",
    "frontend/scripts/reports/volume-price/evidence.mjs",
    "frontend/contracts/volume-price/checks.ts",
    "frontend/contracts/volume-price/schema.ts",
    "frontend/contracts/volume-price/validate.ts",
)


def _collection_profile(path: Path) -> tuple[dict, str]:
    if not path.is_file():
        return {}, ""
    text = path.read_text()
    match = re.search(r"^```toml\n(.*?)^```\s*$", text, re.M | re.S)
    if not match:
        return {}, text
    return tomllib.loads(match[1]), text


@dataclass(frozen=True, slots=True)
class InstrumentProfile:
    index_code: str | None
    allow_peer_fallback: bool
    basis_changes: list[str] | None
    text: str


def load_instrument(root: Path, symbol: str) -> InstrumentProfile:
    profile, text = _collection_profile(root / "instruments" / f"{symbol}.md")
    index_code = profile.get("index_code")
    if index_code is not None and (
        not isinstance(index_code, str) or not re.fullmatch(r"[0-9]{6}", index_code)
    ):
        raise ValueError("标的资料中的指数代码无效")
    allow_peer_fallback = profile.get("allow_peer_fallback", True)
    if not isinstance(allow_peer_fallback, bool):
        raise ValueError("标的资料的 allow_peer_fallback 须为布尔值")
    changes = profile.get("share_basis_changes")
    if changes is not None:
        if not isinstance(changes, list) or not all(isinstance(d, str) for d in changes):
            raise ValueError("标的资料的 share_basis_changes 须为日期字符串列表")
        changes = [date.fromisoformat(d).isoformat() for d in changes]
    return InstrumentProfile(index_code, allow_peer_fallback, changes, text)


@dataclass(frozen=True, slots=True)
class CollectionRules:
    index_code: str | None
    index: str | None
    peers: list[str]
    allow_peer_fallback: bool
    basis_changes: list[str] | None
    texts: dict[str, str]

    def collection_inputs(self) -> dict:
        # 备选顺序影响选源，份额变更仅按日期判断是否跨界。
        return {
            "index_code": self.index_code,
            "index_secid": self.index,
            "allow_peer_fallback": self.allow_peer_fallback,
            "peer_secids": self.peers,
            "share_basis_changes": (
                sorted(set(self.basis_changes)) if self.basis_changes is not None else None
            ),
        }

    def snapshot(self) -> dict:
        revisions = {
            name: hashlib.sha256(text.encode()).hexdigest() for name, text in self.texts.items()
        }
        strategy, templates = {}, {}
        for name, digest in revisions.items():
            group = templates if name.startswith(("templates/", "frontend/")) else strategy
            group[name] = digest
        return {
            "strategy_version": json_sha256(strategy),
            "template_version": json_sha256(templates),
            "rule_revisions": revisions,
            "rules": self.texts,
        }


def load_rules(root: Path, symbol: str, slot: str) -> CollectionRules:
    instrument = load_instrument(root, symbol)
    index_code = instrument.index_code
    index, peers = None, []
    rules: dict[str, str] = {}
    if instrument.text:
        rules[f"instruments/{symbol}.md"] = instrument.text
    if index_code is not None:
        index_path = f"indices/{index_code}.md"
        profile, index_rule = _collection_profile(root / index_path)
        if index_rule:
            rules[index_path] = index_rule
        index = profile.get("eastmoney_secid")
        if index is not None and (
            not isinstance(index, str) or not re.fullmatch(r"[0-9]+\." + index_code, index)
        ):
            raise ValueError("指数行情标识与标的映射不一致")
        if instrument.allow_peer_fallback:
            codes = profile.get("peer_etfs", [])
            if not isinstance(codes, list) or not all(isinstance(code, str) for code in codes):
                raise ValueError("指数资料的 peer_etfs 须为 ETF 代码字符串列表")
            peers = [etf_secid(code) for code in codes if code != symbol]
    rule_names = [
        "README.md",
        "data/collection.md",
        "data/evidence.md",
        "data/indicators.md",
        "templates/output.md",
    ]
    if slot == "intraday":
        # 盘中判断和历史回放共用同一套规则。教学样例不参与证据版本计算。
        rule_names.extend(
            [
                "signals.md",
                "signal-lifecycle.md",
                "signal-evidence.md",
                "templates/intraday.md",
                "replay.md",
            ]
        )
    elif slot == "midday":
        rule_names.append("templates/midday.md")
    elif slot == "close":
        rule_names.append("templates/close.md")
    else:
        raise ValueError("未知的量价采集时段")
    for name in rule_names:
        rules[name] = (root / name).read_text()
    for name in TEMPLATE_SOURCES:
        rules[name] = (PROJECT_ROOT / name).read_text()

    return CollectionRules(
        index_code=index_code,
        index=index,
        peers=peers,
        allow_peer_fallback=instrument.allow_peer_fallback,
        basis_changes=instrument.basis_changes,
        texts=rules,
    )
