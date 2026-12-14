"""Shared helpers: a Client whose HTTP traffic goes to a test handler."""

from typing import Any, Callable, Optional

import httpx

from interlude import Client

Handler = Callable[[httpx.Request], httpx.Response]


def build_client(handler: Handler, **options: Any) -> Client:
    """A Client pointed at https://api.test, served by ``handler``."""
    transport = httpx.MockTransport(handler)
    return Client(
        base_url="https://api.test",
        http_client=httpx.Client(transport=transport),
        **options,
    )


def ok(data: Any, meta: Optional[dict[str, Any]] = None, status: int = 200) -> httpx.Response:
    body: dict[str, Any] = {"data": data}
    if meta is not None:
        body["meta"] = meta
    return httpx.Response(status, json=body)


def fail(status: int, code: str, message: str = "refused", details: Any = None) -> httpx.Response:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return httpx.Response(status, json={"error": error})


class Recorder:
    """Records every request, and answers from a list of responses in turn
    (or one response for all)."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.requests: list[httpx.Request] = []
        self._responses = list(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        request.read()
        self.requests.append(request)
        if len(self._responses) == 1:
            return self._responses[0]
        return self._responses.pop(0)

    @property
    def last(self) -> httpx.Request:
        return self.requests[-1]
