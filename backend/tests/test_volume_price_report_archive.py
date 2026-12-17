"""验证采集与报告发布共享的锁及离线发布入口。"""

import asyncio
import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import BACKEND_ROOT
from app.infrastructure.files import FileStorage
from app.infrastructure.volume_price.archive import SupplementalArchive, WindowArchive
from app.infrastructure.volume_price.report_archive import publish_close_report
from app.utils.hashing import file_sha256


async def test_publish_cli_fails_fast_while_collectors_share_the_daily_lock(configured_settings):
    research = configured_settings.research
    storage = FileStorage(research.storage_path(), research.storage)
    binding = {"symbol": "588170", "trade_date": "2026-11-27", "slot": "close"}
    archive = WindowArchive(storage, binding)
    directory = archive.records / "close"
    directory.mkdir(parents=True)
    evidence = directory / "evidence.json"
    evidence.write_text('{"request_id":"original"}')
    digest = file_sha256(evidence)
    snapshot = hashlib.sha256(f"{digest}:".encode()).hexdigest()
    source, output = directory / "临时 报告.html", directory / "report.html"
    source.write_text("new")
    output.write_text("old")

    def publish():
        return subprocess.run(
            [
                sys.executable,
                "-E",
                "-S",
                "-m",
                "entrypoints.publish_close",
                "--",
                str(source),
                str(output),
                digest,
                "",
                snapshot,
            ],
            cwd=BACKEND_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
        )

    for owner in (archive, SupplementalArchive(storage, evidence)):
        async with owner.lock():
            result = await asyncio.to_thread(publish)
            assert result.returncode == 1
            assert "归档正在更新" in result.stderr
            assert output.read_text() == "old"
            assert source.is_file()
            assert not (directory / "evidence").exists()

    result = await asyncio.to_thread(publish)
    assert result.returncode == 0, result.stderr
    assert output.read_text() == "new"
    assert not source.exists()
    copy = directory / "evidence" / snapshot / "evidence.json"
    assert copy.read_bytes() == evidence.read_bytes()


async def test_collection_waits_for_archive_lock_and_releases_after_failure(configured_settings):
    research = configured_settings.research
    storage = FileStorage(research.storage_path(), research.storage)
    binding = {"symbol": "588170", "trade_date": "2026-11-27", "slot": "close"}
    archive = WindowArchive(storage, binding)
    attachment = SupplementalArchive(storage, archive.records / "close/evidence.json")
    started = asyncio.Event()

    async def acquire():
        started.set()
        async with attachment.lock():
            raise RuntimeError("合成采集失败")

    async with archive.lock():
        task = asyncio.create_task(acquire())
        await started.wait()
        assert not task.done()
    with pytest.raises(RuntimeError, match="合成采集失败"):
        await asyncio.wait_for(task, timeout=3)
    async with asyncio.timeout(3), archive.lock():
        pass


@pytest.mark.parametrize("name", ["evidence.json", "supplemental-evidence.json", ".archive.lock"])
async def test_publish_protects_archive_files_as_input_and_output(tmp_path: Path, name: str):
    reserved = tmp_path / name
    reserved.write_text("keep")
    report = tmp_path / "report.html"
    report.write_text("old")
    for source, output in ((reserved, report), (report, reserved)):
        with pytest.raises(ValueError, match="证据文件或归档锁"):
            await publish_close_report(source, output, "wrong", "", "wrong")
    assert reserved.read_text() == "keep"
    assert report.read_text() == "old"
