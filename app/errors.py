"""Error envelope: {"error": {"code": "...", "message": "<localised>"}} (brief §6)."""

from typing import Any


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, details: Any = None, **params: Any) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.details = details
        self.params = params


# Convenience constructors keep services free of HTTP knowledge beyond a status code.
def not_found(what: str = "resource") -> ApiError:
    return ApiError(404, "NOT_FOUND", what=what)


def forbidden(code: str = "FORBIDDEN") -> ApiError:
    return ApiError(403, code)


def invalid_transition(current: str, target: str) -> ApiError:
    return ApiError(409, "INVALID_TRANSITION", current=current, target=target)


def conflict(code: str, **params: Any) -> ApiError:
    return ApiError(409, code, **params)


def bad_request(code: str, **params: Any) -> ApiError:
    return ApiError(400, code, **params)


def check_transition(transitions: dict[str, set[str]], current: str, target: str) -> None:
    """Every status enum has an explicit transitions map; anything else is INVALID_TRANSITION."""
    if target not in transitions.get(current, set()):
        raise invalid_transition(current, target)
