"""只读检查运行环境、工具链及前后端配置一致性。"""

import ipaddress
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from app import config as app_config
from app.config import settings
from app.infrastructure.database import MIN_SQLITE_VERSION

_VERSION_PATTERN = re.compile(r"v?(\d+)\.(\d+)(?:\.(\d+))?")
_VITE_REQUIRED_KEYS = frozenset({"host", "port", "proxy_target", "strict_port", "change_origin"})


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str


def _parse_version(text: str) -> tuple[int, ...] | None:
    match = _VERSION_PATTERN.search(text.strip())
    if match is None:
        return None
    parts = [int(group) for group in match.groups() if group is not None]
    return tuple(parts)


def _run_version_probe(command: list[str]) -> tuple[int, ...] | None:
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except OSError, subprocess.SubprocessError:
        return None
    if completed.returncode != 0:
        return None
    return _parse_version(completed.stdout)


def _normalize_host(value: str) -> str:
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        return value.lower()


def _check_application_config() -> CheckResult:
    health_url = settings.service.health_url
    health_host = urlsplit(health_url).hostname
    if health_host is None or _normalize_host(health_host) not in settings.allowed_hosts:
        return CheckResult(
            name="application-config",
            ok=False,
            detail=(
                f"Health check host {health_host!r} (from {health_url}) "
                "is missing from allowed_hosts"
            ),
        )
    return CheckResult(
        name="application-config",
        ok=True,
        detail=f"{settings.source_file} ({settings.service.host}:{settings.service.port})",
    )


def _check_python_runtime(project_root: Path) -> CheckResult:
    version_file = project_root / "backend/.python-version"
    try:
        declared = version_file.read_text(encoding="utf-8").strip()
    except OSError as exc:
        return CheckResult("python-runtime", False, f"Cannot read {version_file}: {exc}")
    parsed = _parse_version(declared)
    if parsed is None or len(parsed) < 2:
        return CheckResult("python-runtime", False, f"Invalid .python-version: {declared!r}")
    actual = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    ok = sys.version_info[:2] == parsed[:2]
    return CheckResult(
        name="python-runtime",
        ok=ok,
        detail=f"Python {actual} (expected {parsed[0]}.{parsed[1]}.x from {declared})",
    )


def _check_sqlite_library() -> CheckResult:
    required = ".".join(map(str, MIN_SQLITE_VERSION))
    ok = sqlite3.sqlite_version_info >= MIN_SQLITE_VERSION
    return CheckResult(
        name="sqlite-library",
        ok=ok,
        detail=f"SQLite {sqlite3.sqlite_version} (requires {required}+)",
    )


def _check_system_tools() -> CheckResult:
    required = ["uv", "jq", "lsof", "curl", "ps", "stat", "nohup"]
    missing = [tool for tool in required if shutil.which(tool) is None]
    if missing:
        return CheckResult("system-tools", False, f"Missing tools: {', '.join(missing)}")
    return CheckResult("system-tools", True, ", ".join(required))


def _check_frontend_toolchain(project_root: Path) -> CheckResult:
    node_file = project_root / ".nvmrc"
    package_file = project_root / "frontend/package.json"
    try:
        declared_node_text = node_file.read_text(encoding="utf-8").strip()
        declared_node = _parse_version(declared_node_text)
        package = json.loads(package_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return CheckResult("frontend-toolchain", False, f"Cannot read frontend metadata: {exc}")

    package_manager = package.get("packageManager")
    if not isinstance(package_manager, str) or not package_manager.startswith("pnpm@"):
        return CheckResult(
            "frontend-toolchain",
            False,
            f"Unsupported frontend packageManager: {package_manager!r}",
        )
    declared_pnpm_text = package_manager.removeprefix("pnpm@")
    declared_pnpm = _parse_version(declared_pnpm_text)
    if (
        declared_node is None
        or len(declared_node) < 3
        or declared_pnpm is None
        or len(declared_pnpm) < 3
    ):
        return CheckResult(
            "frontend-toolchain",
            False,
            "Invalid declared Node.js or pnpm version in repository metadata",
        )

    node_version = _run_version_probe(["node", "--version"]) if shutil.which("node") else None
    pnpm_version = _run_version_probe(["pnpm", "--version"]) if shutil.which("pnpm") else None
    node_ok = (
        node_version is not None
        and len(node_version) >= 3
        and node_version[0] == declared_node[0]
        and node_version >= declared_node
    )
    pnpm_ok = (
        pnpm_version is not None
        and len(pnpm_version) >= 3
        and pnpm_version[0] == declared_pnpm[0]
        and pnpm_version >= declared_pnpm
    )
    actual_node = ".".join(map(str, node_version)) if node_version is not None else "missing"
    actual_pnpm = ".".join(map(str, pnpm_version)) if pnpm_version is not None else "missing"
    return CheckResult(
        name="frontend-toolchain",
        ok=node_ok and pnpm_ok,
        detail=(
            f"node {actual_node} (requires >={declared_node_text}, <{declared_node[0] + 1}), "
            f"pnpm {actual_pnpm} (requires >={declared_pnpm_text}, <{declared_pnpm[0] + 1})"
        ),
    )


def _vite_access_host(host: str) -> str:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host.lower()
    if ip.is_unspecified:
        return "127.0.0.1" if ip.version == 4 else "::1"
    return ip.compressed


def _format_origin(host: str, port: int) -> str:
    url_host = f"[{host}]" if ":" in host else host
    return f"http://{url_host}:{port}"


def _is_proxy_host_compatible(service_host: str, proxy_host: str) -> bool:
    normalized_service = _normalize_host(service_host)
    normalized_proxy = _normalize_host(proxy_host)
    if normalized_service == normalized_proxy:
        return True
    try:
        service_ip = ipaddress.ip_address(normalized_service)
    except ValueError:
        service_ip = None
    try:
        proxy_ip = ipaddress.ip_address(normalized_proxy)
    except ValueError:
        proxy_ip = None

    if service_ip is not None:
        if service_ip.is_unspecified:
            if normalized_proxy == "localhost":
                return True
            return proxy_ip is not None and proxy_ip.version == service_ip.version
        if service_ip.is_loopback and normalized_proxy == "localhost":
            return True
        return False

    if normalized_service == "localhost":
        return proxy_ip is not None and proxy_ip.is_loopback
    return False


def _check_vite_config(project_root: Path) -> CheckResult:
    vite_file = project_root / "frontend/configs/vite.toml"
    try:
        data = tomllib.loads(vite_file.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return CheckResult("vite-config", False, f"Cannot load {vite_file}: {exc}")

    keys = set(data)
    missing = sorted(_VITE_REQUIRED_KEYS - keys)
    unknown = sorted(keys - _VITE_REQUIRED_KEYS)
    if missing or unknown:
        return CheckResult(
            "vite-config",
            False,
            f"Invalid keys in {vite_file}: missing={missing}, unknown={unknown}",
        )

    host = data["host"]
    port = data["port"]
    proxy_target = data["proxy_target"]
    strict_port = data["strict_port"]
    change_origin = data["change_origin"]
    if (
        not isinstance(host, str)
        or not host.strip()
        or any(ch.isspace() or ch in "/@?#[]%" for ch in host)
    ):
        return CheckResult("vite-config", False, f"Invalid vite host: {host!r}")
    if ":" in host:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return CheckResult("vite-config", False, f"Invalid vite host: {host!r}")
    if type(port) is not int or not 1 <= port <= 65535:
        return CheckResult("vite-config", False, f"Invalid vite port: {port!r}")
    if strict_port is not True or type(change_origin) is not bool:
        return CheckResult("vite-config", False, "strict_port must be true and change_origin bool")
    if (
        not isinstance(proxy_target, str)
        or re.search(r"[\s\\]", proxy_target) is not None
        or not re.match(r"^https?://", proxy_target, re.IGNORECASE)
    ):
        return CheckResult("vite-config", False, f"Invalid proxy_target: {proxy_target!r}")
    try:
        parsed_proxy = urlsplit(proxy_target)
        raw_port = parsed_proxy.port
    except ValueError:
        return CheckResult("vite-config", False, f"Invalid proxy_target: {proxy_target!r}")
    if (
        parsed_proxy.scheme.lower() not in {"http", "https"}
        or not parsed_proxy.hostname
        or parsed_proxy.username is not None
        or parsed_proxy.password is not None
        or raw_port == 0
    ):
        return CheckResult("vite-config", False, f"Invalid proxy_target: {proxy_target!r}")

    proxy_port = (
        raw_port
        if raw_port is not None
        else (443 if parsed_proxy.scheme.lower() == "https" else 80)
    )
    if proxy_port != settings.service.port:
        return CheckResult(
            "vite-config",
            False,
            f"proxy_target port ({proxy_port}) != service.port ({settings.service.port})",
        )

    proxy_host = _normalize_host(parsed_proxy.hostname)
    if not _is_proxy_host_compatible(settings.service.host, proxy_host):
        return CheckResult(
            "vite-config",
            False,
            (
                f"proxy_target host {proxy_host!r} is incompatible with "
                f"service.host {settings.service.host!r}"
            ),
        )
    if change_origin and proxy_host not in settings.allowed_hosts:
        return CheckResult(
            "vite-config",
            False,
            f"proxy_target host {proxy_host!r} is missing from allowed_hosts",
        )

    vite_host = _vite_access_host(host)
    if vite_host not in settings.allowed_hosts:
        return CheckResult(
            "vite-config",
            False,
            f"Vite host {vite_host!r} is missing from allowed_hosts",
        )

    vite_origin = _format_origin(vite_host, port)
    if vite_origin != settings.service.health_url and vite_origin not in settings.allowed_origins:
        return CheckResult(
            "vite-config",
            False,
            f"Vite origin {vite_origin} is missing from allowed_origins",
        )
    return CheckResult(
        "vite-config",
        True,
        f"{vite_origin} -> {proxy_target} (matches service.port {settings.service.port})",
    )


def run_doctor() -> list[CheckResult]:
    """执行只读环境与配置一致性诊断并返回各项结果。"""
    project_root = app_config.PROJECT_ROOT
    return [
        _check_application_config(),
        _check_python_runtime(project_root),
        _check_sqlite_library(),
        _check_system_tools(),
        _check_frontend_toolchain(project_root),
        _check_vite_config(project_root),
    ]
