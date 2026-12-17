"""业务异常类型；HTTP 映射由 app.infrastructure.http.errors 负责。"""


class DomainError(ValueError):
    pass


class ReportNotFoundError(DomainError):
    pass


class CollectionError(DomainError):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class AppError(Exception):
    """用例执行错误。调用方通过 code 区分同类错误的具体原因。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class InvalidQuery(AppError):
    """查询条件或游标不合法。"""


class ResourceNotFound(AppError):
    """当前范围下找不到目标资源。"""


class StateConflict(AppError):
    """资源状态、执行槽或版本不满足用例前提。"""


class InvalidInput(AppError):
    """输入、规则或证据不满足业务约束。"""


class DependencyUnavailable(AppError):
    """当前无法访问或使用外部依赖。"""


class DependencyTimeout(AppError):
    """等待依赖超过用例时间预算。"""


class ForecastValidationError(DomainError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
