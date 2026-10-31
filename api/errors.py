"""Error shape {error: {code, message, trace_id}} (docs/API-CONTRACT.md)."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

_CODES = {400: "invalid_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict",
          422: "invalid_request", 429: "rate_limited"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def trace_id_of(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def _resp(request: Request, status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "trace_id": trace_id_of(request)}},
                        status_code=status, headers={"X-Trace-Id": trace_id_of(request)})


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(request: Request, e: ApiError):
        return _resp(request, e.status, e.code, e.message)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, e: StarletteHTTPException):
        return _resp(request, e.status_code, _CODES.get(e.status_code, "internal"), str(e.detail))

    @app.exception_handler(RequestValidationError)
    async def _val(request: Request, e: RequestValidationError):
        # field names only; input values may hold identified text
        fields = ", ".join(".".join(str(p) for p in err["loc"]) for err in e.errors())
        return _resp(request, 422, "invalid_request", f"invalid fields: {fields}")

    @app.exception_handler(Exception)
    async def _any(request: Request, e: Exception):
        return _resp(request, 500, "internal", "internal error")
