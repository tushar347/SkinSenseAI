from typing import Any

from fastapi import HTTPException, status


def api_error(code: str, message: str, details: dict[str, Any] | None = None) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"success": False, "error": {"code": code, "message": message, "details": details or {}}},
    )