from __future__ import annotations

from dataclasses import dataclass, field

from flask import jsonify


@dataclass
class ApiError(Exception):
    status_code: int
    code: str
    message: str
    details: dict[str, object] = field(default_factory=dict)


def api_error_response(error: ApiError, request_id: str):
    return (
        jsonify(
            {
                "code": error.code,
                "message": error.message,
                "details": error.details,
                "request_id": request_id,
            }
        ),
        error.status_code,
    )
