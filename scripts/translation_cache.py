"""Give the single-GPU scheduler access to vLLM sleep without enabling dev mode."""

import os
import secrets


async def control(request, call_next):
    if request.url.path not in ("/_lightdubber/sleep", "/_lightdubber/wake"):
        return await call_next(request)

    from starlette.responses import Response

    token = os.environ.get("DUB_SLEEP_TOKEN")
    if (request.method != "POST" or not token or
            not secrets.compare_digest(request.headers.get("x-dub-token", "").encode(), token.encode())):
        return Response(status_code=404)
    engine = request.app.state.engine_client
    if request.url.path.endswith("/sleep"):
        await engine.sleep(1, "abort")
    else:
        await engine.wake_up()
    return Response(status_code=204)
