"""Serve the editor and one-click jobs with the same session and model scheduler."""

from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse

from runtime.config import load_config
from studio.import_job import open_job
from studio.queue import RunQueue
from studio.routes import StudioRoutes
from studio.store import WorkflowStore


def mount(app, uploads, worker, review):
    store = WorkflowStore(uploads)
    worker.studio = RunQueue(store, worker)
    app.state.studio_store, app.state.studio_queue = store, worker.studio
    app.state.studio = StudioRoutes(store, worker.studio)
    app.include_router(app.state.studio.router)

    if review:
        @app.post("/api/jobs/{job_id}/studio")
        def review_job(job_id: str, request: Request):
            job = uploads.job(job_id, uploads.session(request, mutate=True))
            return {"workflow_id": open_job(store, job, load_config(worker.settings.config))}


def create_app(settings=None, start_queue=True):
    from web.server import create_app as workbench

    app = workbench(settings, start_queue, enable_studio=True)

    @app.get("/studio")
    def editor():
        return FileResponse(Path(__file__).with_name("index.html"))

    return app
