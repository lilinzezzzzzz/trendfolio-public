"""使用隔离 SQLite 和合成规则验证文档的完整生命周期。"""

from uuid import uuid4

import pytest

ROOT = "/api/v1/strategies"


def document():
    return dict(
        request_id=str(uuid4()),
        name="合成策略",
        description="用于测试",
        symbols=[],
        markdown="# 合成规则\n",
    )


def test_versioned_documents(client):
    default = client.get(f"{ROOT}/default").json()
    assert "parameters" not in default
    assert default["name"] == "日线趋势分类" and default["revision"] == 1
    payload = document()
    row = client.post(ROOT, json=payload).json()
    url = f"{ROOT}/{row['id']}"
    assert client.post(ROOT, json=payload).json() == row
    fields = {key: value for key, value in payload.items() if key != "request_id"}
    unchanged = client.put(url, json={**fields, "expected_generation": 1})
    assert unchanged.json() == row
    change = dict(fields, markdown="新版本", expected_generation=1)
    assert client.put(url, json=change).json()["revision"] == 2
    assert client.put(url, json=change).status_code == 409
    assert client.get(url + "/markdown?revision=1").text == fields["markdown"]
    assert client.get(url + "?revision=1").json()["name"] == fields["name"]
    assert client.get(url + "/markdown?revision=3").status_code == 404
    assert client.put(
        url + "/archive-state", json=dict(archived=True, expected_generation=2)
    ).json()["archived"]
    assert (
        client.post("/api/v1/workflow/context/prepare", json={"strategy_id": row["id"]}).status_code
        == 409
    )
    assert (
        client.put(url + "/archive-state", json=dict(archived=False, expected_generation=3)).json()[
            "revision"
        ]
        == 2
    )
    assert client.post(url + "/reset", json={"expected_generation": 4}).status_code == 422


@pytest.mark.parametrize(
    ("strategy_id", "default_name", "edited_symbols"),
    [("default", "日线趋势分类", []), ("forecast-log-trend", "60 日对数趋势外推", ["515880"])],
)
def test_builtin_strategy_can_be_edited_and_reset(
    client, strategy_id, default_name, edited_symbols
):
    url = f"{ROOT}/{strategy_id}"
    original = client.get(url).json()
    assert original["name"] == default_name and original["built_in"]
    assert any(row["id"] == strategy_id and row["built_in"] for row in client.get(ROOT).json())
    fields = {
        "name": original["name"],
        "description": original["description"],
        "symbols": edited_symbols,
        "markdown": "合成正文",
        "expected_generation": original["generation"],
    }
    for field in ("name", "description"):
        rejected = client.put(url, json={**fields, field: "合成非法修改"})
        assert rejected.status_code == 422
        assert rejected.json()["code"] == "BUILTIN_STRATEGY_METADATA"
    assert client.get(url).json() == original

    edit = client.put(url, json=fields)
    assert edit.status_code == 200
    assert edit.json()["revision"] == 2
    assert (
        client.put(
            url + "/archive-state", json={"archived": True, "expected_generation": 2}
        ).status_code
        == 422
    )
    assert client.post(url + "/reset", json={"expected_generation": 1}).status_code == 409
    restored = client.post(url + "/reset", json={"expected_generation": 2})
    assert restored.status_code == 200
    assert restored.json() == {**original, "revision": 3, "generation": 3}
    assert client.get(url + "?revision=2").json()["markdown"] == "合成正文"
    assert client.post(url + "/reset", json={"expected_generation": 3}).json() == restored.json()


def test_builtin_daily_edit_preserves_scope_of_default_context(client):
    targets = ["515880", "588170"]
    for symbol in targets:
        added = client.post(
            "/api/v1/research-targets", json={"symbol": symbol, "name": f"合成标的 {symbol}"}
        )
        assert added.status_code == 200

    url = f"{ROOT}/default"
    original = client.get(url).json()
    assert original["symbols"] == []
    edit = {
        "name": original["name"],
        "description": original["description"],
        "markdown": "合成日线规则说明",
        "symbols": original["symbols"],
        "expected_generation": original["generation"],
    }
    rejected = client.put(url, json={**edit, "symbols": [targets[0]]})
    assert rejected.status_code == 422
    assert rejected.json()["code"] == "BUILTIN_STRATEGY_SCOPE"
    assert client.get(url).json() == original

    saved = client.put(url, json=edit)
    assert saved.status_code == 200
    assert saved.json()["revision"] == original["revision"] + 1
    response = client.post("/api/v1/workflow/context/prepare", json={})
    assert response.status_code == 200
    context = response.json()["context"]
    assert sorted(row["symbol"] for row in context["research_targets"]) == targets
    assert context["strategy"]["markdown"] == edit["markdown"]


def test_context_freezes_selected_strategy_and_rejects_stale_note(client):
    row = client.post(ROOT, json=document()).json()
    selection = {"strategy_id": row["id"]}
    path = "/api/v1/workflow/context/prepare"
    snapshot = client.post(path, json=selection).json()["context"]
    assert snapshot["strategy"]["markdown"] == row["markdown"]
    assert snapshot["trends"] == []
    assert "parameters" not in snapshot["strategy"]
    client.post(ROOT, json=document())
    assert client.post(path, json=selection).json()["context"]["context_cache"]["reused"]
    assert client.post(path, json={**selection, "symbols": ["000000"]}).status_code == 422
    fields = {key: row[key] for key in ["name", "description", "symbols", "markdown"]}
    note = {
        "request_id": "synthetic-strategy-note",
        "body": "合成研究",
        "context_version": snapshot["context_version"],
    }
    assert (
        client.post("/api/v1/workflow/notes", json=note).json()["note"]["strategy_id"] == row["id"]
    )
    assert (
        client.put(
            ROOT + "/" + row["id"], json={**fields, "markdown": "第二版", "expected_generation": 1}
        ).status_code
        == 200
    )
    assert client.post("/api/v1/workflow/notes", json=note).json()["created"] is False
    assert (
        client.post(
            "/api/v1/workflow/notes", json={**note, "request_id": "synthetic-stale-note"}
        ).status_code
        == 409
    )
    assert (
        client.get("/api/v1/workflow/context/versions/" + snapshot["context_version"]).json()[
            "strategy"
        ]["markdown"]
        == row["markdown"]
    )


def test_concurrent_editors_publish_one_revision(client):
    from concurrent.futures import ThreadPoolExecutor

    row = client.post(ROOT, json=document()).json()
    url = ROOT + "/" + row["id"]
    fields = {key: row[key] for key in ["name", "description", "symbols"]}

    def save(text):
        return client.put(url, json={**fields, "markdown": text, "expected_generation": 1})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(save, ["合成草稿 A", "合成草稿 B"]))
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(r.json() for r in responses if r.status_code == 200)
    assert client.get(url).json() == winner
    assert client.get(url + "?revision=3").status_code == 404


async def test_short_history_custom_scope_uses_quality_without_daily_sample_floor(study, settings):
    from sqlalchemy import delete

    from app.composition import create_services
    from app.dependencies import new_strategy_service
    from app.models import DailyBar
    from app.schemas.strategy import StrategyCreate
    from tests.research_helpers import MONDAY

    services = create_services(study, settings)
    bars = await services.market.bars_for("515880")
    await study.execute(
        delete(DailyBar).where(
            DailyBar.symbol == "515880", DailyBar.trade_date < bars[-8]["trade_date"]
        )
    )
    await study.commit()
    row = await new_strategy_service(study).create(
        StrategyCreate(**{**document(), "symbols": ["515880"]})
    )
    custom = await services.workflow.prepare_context(
        now=MONDAY, strategy_id=row.id, symbols=["515880"]
    )
    daily = await services.workflow.prepare_context(now=MONDAY, symbols=["515880"])
    assert [t["symbol"] for t in custom["research_targets"]] == ["515880"]
    assert list(custom["daily_evidence_summary"]) == ["515880"]
    assert custom["daily_evidence_summary"]["515880"]["qfq"]["sessions_in_file"] == 8
    assert not any("不足65" in item["reason"] for item in custom["data_gaps"])
    assert any("不足65" in item["reason"] for item in daily["data_gaps"])


def test_cli_prepares_selected_database_document_and_exports_frozen_path(settings, client):
    import json
    import subprocess
    import sys
    from pathlib import Path

    row = client.post(ROOT, json=document()).json()
    base = [sys.executable, "-m", "app.workflow_cli", "--config", str(settings.source_file)]
    cwd = Path(__file__).resolve().parents[1]
    markdown = subprocess.check_output(
        base + ["strategy", "--strategy-id", row["id"]], cwd=cwd, text=True
    )
    assert markdown.rstrip() == row["markdown"].rstrip()
    result = subprocess.check_output(
        base + ["context", "--strategy-id", row["id"]], cwd=cwd, text=True
    )
    output = json.loads(result)
    frozen = Path(output["frozen_path"])
    assert frozen.stem == output["context_version"]
    assert json.loads(frozen.read_text())["strategy"]["id"] == row["id"]


async def test_failed_head_update_rolls_back_revision_insert(study, settings):
    import pytest
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from app.dependencies import new_strategy_service
    from app.errors import AppError
    from app.schemas.strategy import StrategyCreate, StrategyDocument

    service = new_strategy_service(study)
    row = await service.create(StrategyCreate(**document()))
    await study.execute(
        text(
            "CREATE TRIGGER synthetic_failure BEFORE UPDATE ON research_strategies "
            "BEGIN SELECT RAISE(ABORT, 'synthetic rollback'); END"
        )
    )
    await study.commit()
    updated = StrategyDocument(
        name="合成修改", description="演练回滚", symbols=[], markdown="第二版"
    )
    with pytest.raises(IntegrityError):
        await service.change(row.id, 1, document=updated)
    assert await service.detail(row.id) == row
    with pytest.raises(AppError) as error:
        await service.detail(row.id, 2)
    assert error.value.code == "REVISION_NOT_FOUND"
