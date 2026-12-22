class AppError(Exception):
    """Error the API can show to the harness without including attendee text."""

    def __init__(self, code: str, message: str, status_code: int) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class ProviderTimeout(AppError):
    def __init__(self, message: str = "The model timed out. Retry, or type your question.") -> None:
        super().__init__("provider_timeout", message, 504)


class ProviderQuota(AppError):
    def __init__(
        self,
        message: str = "The model provider is out of quota. Retry later, or type your question.",
    ) -> None:
        super().__init__("provider_quota", message, 429)


class ProviderError(AppError):
    def __init__(self, message: str = "The model provider failed. Retry, or type your question.") -> None:
        super().__init__("provider_error", message, 502)
