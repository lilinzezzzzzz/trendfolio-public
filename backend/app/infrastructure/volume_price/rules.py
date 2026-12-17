"""按标的与时段冻结采集规则，确保映射与存档正文使用同一份输入。"""

import hashlib
import re
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.config import PROJECT_ROOT
from app.providers.volume_price import etf_secid

RULES = PROJECT_ROOT / "strategies/analysis/volume-price"


def collection_profile(path: Path) -> tuple[dict, str]:
    if not path.is_file():
        return {}, ""
    text = path.read_text()
    match = re.search(r"^```toml\n(.*?)^```\s*$", text, re.M | re.S)
    if not match:
        return {}, text
    return tomllib.loads(match[1]), text


@dataclass(frozen=True, slots=True)
class CollectionRules:
    index: str | None
    peers: list[str]
    allow_peer_fallback: bool
    basis_changes: list[str] | None
    texts: dict[str, str]

    def revisions(self) -> dict[str, str]:
        return {
            name: hashlib.sha256(text.encode()).hexdigest() for name, text in self.texts.items()
        }


def load_rules(root: Path, symbol: str, slot: str) -> CollectionRules:
    profile, instrument_rule = collection_profile(root / "instruments" / f"{symbol}.md")
    index_code = profile.get("index_code")
    allow_peer_fallback = profile.get("allow_peer_fallback", True)
    if not isinstance(allow_peer_fallback, bool):
        raise ValueError("标的资料的 allow_peer_fallback 须为布尔值")
    index, peers = None, []
    rules: dict[str, str] = {}
    if instrument_rule:
        rules[f"instruments/{symbol}.md"] = instrument_rule
    if index_code is not None:
        if not isinstance(index_code, str) or not re.fullmatch(r"[0-9]{6}", index_code):
            raise ValueError("标的资料中的指数代码无效")
        sector, index_rule = collection_profile(root / "sectors" / f"{index_code}.md")
        if index_rule:
            rules[f"sectors/{index_code}.md"] = index_rule
        index = sector.get("eastmoney_secid")
        if index is not None and (
            not isinstance(index, str) or not re.fullmatch(r"[0-9]+\." + index_code, index)
        ):
            raise ValueError("指数行情标识与标的映射不一致")
        if allow_peer_fallback:
            peers = [etf_secid(s) for s in sector.get("peer_etfs", []) if s != symbol]
    changes = profile.get("share_basis_changes")
    if changes is not None:
        changes = [date.fromisoformat(s).isoformat() for s in changes]
    rule_names = ["README.md", "market-data.md", "templates/output.md"]
    if slot == "intraday":
        # 盘中判断和历史回放共用同一套规则。教学样例不参与证据版本计算。
        rule_names.extend(
            [
                "intraday-signals.md",
                "signal-evidence.md",
                "templates/intraday-signals.md",
                "replay.md",
            ]
        )
    elif slot == "midday":
        rule_names.append("templates/midday.md")
    elif slot == "close":
        rule_names.extend(["post-close.md", "templates/close.md"])
    else:
        raise ValueError("未知的量价采集时段")
    for name in rule_names:
        rules[name] = (root / name).read_text()

    return CollectionRules(
        index=index,
        peers=peers,
        allow_peer_fallback=allow_peer_fallback,
        basis_changes=changes,
        texts=rules,
    )
