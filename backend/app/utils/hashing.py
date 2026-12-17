"""文件字节和稳定 JSON 编码的 SHA-256 摘要。"""

import hashlib
import json
from pathlib import Path


def json_sha256(payload: object) -> str:
    """保留既有键排序、转义和空格，拒绝非有限数值。"""
    encoded = json.dumps(payload, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()
