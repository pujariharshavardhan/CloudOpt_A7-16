"""CloudOpt REST API (FR-6) and dashboard host (AC-7.4).

    python -m cloudopt serve            # uvicorn api.main:app, one worker, port 8000
    uvicorn api.main:app --port 8000    # same thing

Layout of the URL space
    /api/...               JSON endpoints (every route of AC-6.1 lives under the /api prefix so it
                           cannot clash with dashboard routes such as /resources)
    /docs, /openapi.json   auto-generated API docs
    /static/results/*.png  the study figures from results/ (PNG only; the model files are not exposed)
    /assets/*, /...        the built dashboard (dashboard/dist) with SPA fallback to index.html,
                           when dashboard/dist/index.html exists

CORS allows the Vite dev server (http://localhost:5173 and http://127.0.0.1:5173);
``CLOUDOPT_CORS_ORIGINS`` (comma-separated) replaces that list.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from cloudopt.config import PROJECT_ROOT
from engine import service

API_PREFIX = "/api"
DASHBOARD_DIST = PROJECT_ROOT / "dashboard" / "dist"
DEFAULT_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    from db.init import init_db
    init_db(engine=service.get_runtime().engine)      # idempotent; serve on an empty DB works
    yield


app = FastAPI(title="CloudOpt API", version="0.1.0", lifespan=lifespan,
              description="Predictive analytics for cloud resource efficiency and cost management "
                          "(MBU capstone, Batch A7-16). All JSON endpoints are under `/api`.")

origins = [o.strip() for o in os.environ.get("CLOUDOPT_CORS_ORIGINS", "").split(",") if o.strip()] or DEFAULT_ORIGINS
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])

from api.routes import jobs, model, recommendations, resources, summary  # noqa: E402

for r in (summary.router, resources.router, recommendations.router, jobs.router, model.router):
    app.include_router(r, prefix=API_PREFIX)


@app.get("/static/results/{name}", include_in_schema=False)
def result_figure(name: str):
    res = service.get_runtime().cfg.results_path.resolve()
    p = (res / name).resolve()
    if p.parent != res or p.suffix.lower() != ".png" or not p.is_file():
        return JSONResponse(status_code=404, content={"ok": False, "code": "not_found", "message": name})
    return FileResponse(p, media_type="image/png")


@app.get("/{full_path:path}", include_in_schema=False)
def dashboard(full_path: str):
    """Serve the built dashboard with SPA fallback (registered last, after the API)."""
    if full_path in ("api", "static") or full_path.startswith(("api/", "static/")):
        return JSONResponse(status_code=404, content={"ok": False, "code": "not_found",
                                                      "message": f"no route /{full_path}"})
    dist = DASHBOARD_DIST.resolve()
    index = dist / "index.html"
    if not index.exists():
        return JSONResponse(status_code=404, content={
            "ok": False, "code": "not_found",
            "message": "dashboard not built: run `npm install && npm run build` in dashboard/ (API docs at /docs)"})
    if full_path:
        p = (dist / full_path).resolve()
        if p.is_file() and dist in p.parents:
            return FileResponse(p)
    return FileResponse(index, media_type="text/html")
