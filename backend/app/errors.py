"""业务异常类型；HTTP 映射由 app.infra.errors 负责。"""


class DomainError(ValueError):
    pass


class ReportNotFoundError(DomainError):
    pass


class CollectionError(DomainError):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class AppError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
