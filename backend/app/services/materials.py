"""只读检查本地研究资料，区分可复用批次、补取缺口和等待条件。"""

from datetime import datetime
from typing import Any

from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.domain.market_time import expected_session
from app.domain.materials import assess_material
from app.domain.strategy import StrategyParameters
from app.errors import DomainError
from app.infrastructure.research_archive import ResearchArchive
from app.research_settings import DataSettings
from app.schemas.market import CalendarInput
from app.schemas.materials import CachedMaterialInventory, MaterialStatus
from app.utils.database import begin_read_transaction, refresh_read_transaction
from app.utils.hashing import json_sha256

from .market import MarketService
from .research_targets import ResearchTargetService


class MaterialService:
    def __init__(
        self,
        dao: MarketDao,
        market: MarketService,
        targets: ResearchTargetService,
        archive: ResearchArchive,
        settings: DataSettings,
        parameters: StrategyParameters,
    ) -> None:
        self._dao = dao
        self._market = market
        self._targets = targets
        self._archive = archive
        self._settings = settings
        self._minimum_bars = parameters.minimum_bars

    async def inventory(
        self,
        now: datetime | None = None,
        *,
        targets: list[dict[str, Any]] | None = None,
        daily_rules: bool = True,
        with_revisions: bool = False,
    ) -> dict[str, Any]:
        now = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
        await begin_read_transaction(self._dao.session)
        selected = targets is not None
        targets = targets if selected else await self._targets.list()
        minimum_bars = self._minimum_bars if daily_rules else 0
        calendar = await self._market.calendar()
        expected, warning = expected_session(calendar, now)
        revisions = await self._dao.material_revisions([t["symbol"] for t in targets], now)
        scope_revision = {} if selected else await self._targets.scope_revision()
        evidence_revision = self.evidence_key(targets, calendar, revisions, scope_revision)
        assessment_revision = json_sha256(
            {
                "evidence": evidence_revision,
                "day": now.date().isoformat(),
                "expected": expected,
                "minimum_bars": minimum_bars,
            }
        )
        cached = self._archive.material_cache(assessment_revision)
        if cached:
            checked = CachedMaterialInventory.model_validate(cached).model_dump()
            if checked["evidence_revision"] != evidence_revision:
                raise DomainError("资料缓存修订不符，已停止复用")
            result = {**checked, "checked_at": now.isoformat()}
        else:
            rows = await self._material_rows(
                targets,
                calendar,
                expected,
                warning,
                revisions,
                now,
                minimum_bars,
            )
            result = CachedMaterialInventory(
                evidence_revision=evidence_revision,
                assessment_revision=assessment_revision,
                checked_at=now.isoformat(),
                expected_session=expected,
                calendar_source=calendar.source if calendar else None,
                calendar_warning=warning,
                status="ready"
                if rows and all(row["analysis_ready"] for row in rows)
                else "needs_data",
                materials=rows,
            ).model_dump()
            self._archive.save_material_cache(result)
        # 仅为前端库存附加本次读取的版本，保持旧缓存和冻结上下文的内容不变。
        if with_revisions:
            return {
                **result,
                "scope_revision": json_sha256(scope_revision),
                "collection_revisions": {
                    target["symbol"]: json_sha256(revisions["attempts"].get(target["symbol"]))
                    for target in targets
                },
            }
        return result

    def evidence_key(
        self,
        targets: list[dict[str, Any]],
        calendar: CalendarInput | None,
        revisions: dict[str, Any],
        scope_revision: dict[str, int],
    ) -> str:
        return json_sha256(
            {
                "policy": "materials-1",
                "targets": [(t["symbol"], t["name"], t["revision"]) for t in targets],
                "scope_revision": scope_revision,
                "calendar": calendar.model_dump(mode="json") if calendar else None,
                "data": revisions,
                "request": self._settings.daily_request_fingerprint(),
            }
        )

    async def evidence_revision(
        self, now: datetime, *, targets: list[dict[str, Any]] | None = None
    ) -> str:
        scope_revision = {} if targets is not None else await self._targets.scope_revision()
        if targets is None:
            targets = await self._targets.list()
        calendar = await self._market.calendar()
        revisions = await self._dao.material_revisions([t["symbol"] for t in targets], now)
        return self.evidence_key(targets, calendar, revisions, scope_revision)

    async def fresh_inventory(self) -> dict[str, Any]:
        await refresh_read_transaction(self._dao.session)
        return await self.inventory(with_revisions=True)

    async def _material_rows(
        self,
        targets: list[dict[str, Any]],
        calendar: CalendarInput | None,
        expected: str | None,
        warning: str | None,
        revisions: dict[str, Any],
        now: datetime,
        minimum_bars: int,
    ) -> list[dict[str, Any]]:
        request = self._settings.daily_request_fingerprint()
        rows = {}
        missing = {}
        for target in targets:
            symbol = target["symbol"]
            version = revisions["datasets"].get(symbol, {})
            key = json_sha256(
                {
                    "scope": "material-row-2",
                    "minimum_bars": minimum_bars,
                    "target": (symbol, target["name"], target["revision"]),
                    "calendar": calendar.model_dump(mode="json") if calendar else None,
                    "version": version,
                    "attempt": revisions["attempts"].get(symbol),
                    "request": request,
                    "day": now.date().isoformat(),
                    "expected": expected,
                }
            )
            cached = self._archive.material_cache(key)
            if cached:
                rows[symbol] = MaterialStatus.model_validate(cached["row"]).model_dump()
            else:
                missing[symbol] = (key, target, version)
        async for symbol, series in self._dao.daily_series(list(missing), now):
            key, target, version = missing[symbol]
            row = assess_material(
                series,
                target,
                calendar,
                expected,
                warning,
                version,
                now,
                minimum_bars,
                request,
            )
            rows[symbol] = row
            self._archive.save_material_cache({"assessment_revision": key, "row": row})
        return [rows[target["symbol"]] for target in targets]

    async def for_symbol(self, symbol: str, now: datetime) -> dict[str, Any]:
        target = await self._targets.get(symbol)
        if target is None:
            raise DomainError("研究范围已变化，请重新检查观察列表")
        calendar = await self._market.calendar()
        expected, warning = expected_session(calendar, now)
        revisions = await self._dao.material_revisions([symbol], now)
        rows = await self._material_rows(
            [target],
            calendar,
            expected,
            warning,
            revisions,
            now,
            self._minimum_bars,
        )
        return rows[0]
