import secrets

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse


class DesktopGuard:
    def __init__(self, app, host, token):
        self.app = app
        self.host = host
        self.token = token.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            authorized = headers.getlist("host") == [self.host]
            if scope["path"].startswith("/api/"):
                supplied = headers.get("x-desktop-token", "").encode()
                authorized &= bool(self.token) and secrets.compare_digest(supplied, self.token)
            if not authorized:
                return await PlainTextResponse("Forbidden", status_code=403)(scope, receive, send)
        await self.app(scope, receive, send)
