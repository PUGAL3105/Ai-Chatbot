class AppError(Exception):
    """Base application exception with safe HTTP mapping."""

    status_code: int = 500
    error_code: str = "internal_error"
    safe_message: str = "An unexpected error occurred."

    def __init__(self, safe_message: str | None = None, detail: str | None = None):
        self.safe_message = safe_message or self.safe_message
        self.detail = detail or self.safe_message
        super().__init__(self.detail)


class AuthenticationError(AppError):
    status_code = 401
    error_code = "authentication_failed"
    safe_message = "Authentication required or session expired."


class AuthorizationError(AppError):
    status_code = 403
    error_code = "forbidden"
    safe_message = "You do not have permission to perform this action."


class NotFoundError(AppError):
    status_code = 404
    error_code = "not_found"
    safe_message = "The requested resource was not found."


class InputValidationError(AppError):
    status_code = 422
    error_code = "validation_error"
    safe_message = "Invalid request input."


class RateLimitError(AppError):
    status_code = 429
    error_code = "rate_limit_exceeded"
    safe_message = "Too many requests. Please wait a moment and try again."

    def __init__(self, retry_after: int = 60):
        self.retry_after = retry_after
        super().__init__(f"Rate limit exceeded. Retry after {retry_after} seconds.")


class AIServiceUnavailableError(AppError):
    status_code = 503
    error_code = "ai_service_unavailable"
    safe_message = "The assistant is temporarily unavailable. Please try again shortly."


class AIProviderConfigError(AppError):
    status_code = 502
    error_code = "ai_provider_error"
    safe_message = "The assistant service is currently misconfigured or unreachable."


class DatabaseOperationError(AppError):
    status_code = 503
    error_code = "database_unavailable"
    safe_message = "A temporary storage error occurred. Please try again."
