"""Node editor service sharing the existing upload and browser-session implementation."""

import asyncio
import fcntl
from contextlib import asynccontextmanager

from fastapi.responses import FileResponse, JSONResponse

from studio.queue import RunQueue
from studio.routes import StudioRoutes
from studio.store import WorkflowStore
from web.service_profile import service_profile
from web.store import Settings, Store
from web.uploads import STATIC, create_upload_app


def create_app(settings=None, start_queue=True):
    settings = settings or Settings()
    store = WorkflowStore(Store(settings))
    queue = RunQueue(store, settings.config, settings.gpus)

    @asynccontextmanager
    async def lifespan(application):
        with (store.root / "queue.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with store.uploads.connection(write=True) as db:
                db.execute(
                    "UPDATE workflow_runs SET status='interrupted' WHERE status IN ('preparing','running','queued','canceling')"
                )
            if start_queue:
                queue.start()
            try:
                yield
            finally:
                if start_queue:
                    await asyncio.to_thread(queue.close)

    app = create_upload_app(store.uploads, service_profile(queue.config), queue.status, lifespan)
    app.state.studio_store, app.state.studio_queue = store, queue

    async def editor():
        return FileResponse(STATIC / "studio/index.html")

    app.add_api_route("/", editor, methods=["GET"])
    app.add_api_route("/studio", editor, methods=["GET"])

    @app.get("/healthz")
    def health():
        status = queue.status()
        return JSONResponse(status, status_code=503 if status["status"] == "degraded" else 200)

    app.include_router(StudioRoutes(store, queue).router)
    return app
