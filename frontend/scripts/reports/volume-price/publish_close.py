"""在采集器的目录锁内复核证据、冻结报告副本并发布日终 HTML。"""

import fcntl
import hashlib
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def checked_bytes(path: Path, expected: str) -> bytes:
    if path.is_symlink():
        raise ValueError("证据文件不能是符号链接")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"{path.name} 在渲染期间已变化，请重新生成报告")
    return raw


def freeze(directory: Path, digest: str, files: dict[str, bytes]) -> None:
    root = directory / "evidence"
    if root.is_symlink():
        raise ValueError("证据副本目录不能是符号链接")
    root.mkdir(exist_ok=True)
    target = root / digest
    if target.is_symlink():
        raise ValueError("证据副本路径不能是符号链接")
    if target.exists():
        for name, raw in files.items():
            path = target / name
            if path.is_symlink() or path.read_bytes() != raw:
                raise ValueError("已归档的报告证据副本校验失败")
        return

    with TemporaryDirectory(dir=root) as staging:
        for name, raw in files.items():
            (Path(staging) / name).write_bytes(raw)
        os.rename(staging, target)


def publish(source: Path, output: Path, main_hash: str, extra_hash: str, snapshot: str) -> None:
    directory = output.parent
    if output.name.casefold() in {"evidence.json", "supplemental-evidence.json", ".archive.lock"}:
        raise ValueError("日终报告不能覆盖证据文件或归档锁")
    with (directory / ".archive.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        files = {"evidence.json": checked_bytes(directory / "evidence.json", main_hash)}
        extra = directory / "supplemental-evidence.json"
        if not extra_hash and extra.exists():
            raise ValueError("渲染期间新增了补充附件，请重新生成报告")
        attachment = checked_bytes(extra, extra_hash) if extra_hash else None

        # 不匹配的附件只检查是否发生变化，不作为本次报告依据。
        main_only = hashlib.sha256(f"{main_hash}:".encode()).hexdigest()
        if snapshot != main_only:
            if (
                attachment is None
                or snapshot != hashlib.sha256(f"{main_hash}:{extra_hash}".encode()).hexdigest()
            ):
                raise ValueError("报告证据摘要不匹配")
            files[extra.name] = attachment
        freeze(directory, snapshot, files)
        os.replace(source, output)


if __name__ == "__main__":
    try:
        publish(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
    except BlockingIOError:
        sys.exit("归档正在更新，请稍后重新生成报告")
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
