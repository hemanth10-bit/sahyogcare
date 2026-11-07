"""One Langfuse trace per API request (ADR-21). Plain ASGI, not BaseHTTPMiddleware: the endpoint then runs in
the same task, so the spans and guard events it creates nest under this request's span.

Records method, route template and status only: no URL parameters, headers or bodies.
"""

from fastapi.concurrency import run_in_threadpool

from services.agent import tracing


class TracingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or path in tracing.SKIP_PATHS
            or "." in path.rsplit("/", 1)[-1]  # a static page or asset, not an API call
            or not tracing.enabled()
        ):
            await self.app(scope, receive, send)
            return
        status: dict[str, int] = {}

        async def send_and_note(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        trace_id = (scope.get("state") or {}).get(
            "trace_id"
        )  # set by the outer trace middleware
        with tracing.observation(
            "http.request", trace_id=trace_id, root=True, method=scope["method"]
        ) as obs:
            try:
                await self.app(scope, receive, send_and_note)
            finally:
                obs.set(
                    route=getattr(scope.get("route"), "path", "unmatched"),
                    status=status.get("code"),
                )
        # serverless may freeze right after the response, so send the buffer first
        await run_in_threadpool(tracing.flush)
