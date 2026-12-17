"""用户确认持仓时校验本机证据文件的目录和指纹。"""

from app.config import resolve_project_path
from app.errors import DomainError
from app.schemas.portfolio import HoldingsSnapshotInput
from app.utils.hashing import file_sha256


def verify_evidence(payload: HoldingsSnapshotInput) -> None:
    private_root = resolve_project_path("private").resolve()
    for evidence in payload.evidence:
        path = resolve_project_path(evidence.path).resolve()
        if not path.is_relative_to(private_root):
            raise DomainError("持仓原始证据必须位于 private/ 内")
        if file_sha256(path) != evidence.sha256:
            raise DomainError("持仓原始证据与已确认的SHA256不符")
