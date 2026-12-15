import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agents import Team
from .controller import Controller
from .curriculum import TOPICS
from .models import Command, DomainError, StartRequest
from .provider import ResponsesProvider
from .store import Store

STATIC = Path(__file__).parent / "static"


def create_app(controller: Controller | None = None, *, pilot_db: str | None = None,
               pilot_worker: bool = True) -> FastAPI:
    injected_controller = controller
    if controller is None:
        mode = os.getenv("PROOF_MODE", "demo")
        if mode not in ("demo", "live"):
            raise ValueError("PROOF_MODE must be demo or live")
        provider = ResponsesProvider(os.getenv("OPENAI_API_KEY", ""), os.getenv("OPENAI_MODEL", "")) if mode == "live" else None
        controller = Controller(Store(os.getenv("PROOF_DB", "data/learning.db")), Team(provider),
                                review_days=int(os.getenv("PROOF_REVIEW_DAYS", "7")))
    if pilot_db is None and os.getenv("PROOF_V2_FIXTURES") == "1":
        pilot_db = os.getenv("PROOF_V2_DB") or f"{controller.store.path}.synthetic-v2"
    pilot = None
    if pilot_db is not None:
        from .v2_api import SyntheticPilot

        pilot_team = Team()
        if injected_controller and getattr(injected_controller.team.reviewer.provider, "is_synthetic", False) is True:
            pilot_team = injected_controller.team
        pilot = SyntheticPilot(pilot_db, pilot_team, controller.clock, worker=pilot_worker)
    app = FastAPI(title="Proof Learning Agents", version="0.1.0", docs_url=None, redoc_url=None,
                  lifespan=pilot.lifespan if pilot else None)
    app.state.controller = controller
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"])

    @app.middleware("http")
    async def local_policy(request: Request, call_next):
        # Same-origin writes. Local use only; this is not multi-user authentication.
        origin = request.headers.get("origin")
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and origin:
            if origin != f"{request.url.scheme}://{request.headers.get('host')}":
                return JSONResponse({"detail": "This local app only accepts same-origin writes."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'"
        if request.url.path.startswith(("/api/sessions", "/api/v2/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(DomainError)
    async def domain_error(request, error):
        return JSONResponse({"detail": error.message}, status_code=error.status)

    @app.get("/api/config")
    def config():
        return {"mode": controller.team.mode, "topics": [{"id": k, "label": v["label"], "prerequisites": v["prerequisites"]} for k, v in TOPICS.items()],
                "review_days": controller.review_days, "version": "0.1.0",
                "synthetic_pilot": pilot is not None}

    @app.post("/api/sessions", status_code=201)
    def start(payload: StartRequest):
        return controller.start(payload.scope)

    @app.get("/api/sessions/{session_id}")
    def get(session_id: str):
        return controller.get(session_id)

    @app.post("/api/sessions/{session_id}/commands")
    def command(session_id: str, payload: Command):
        return controller.execute(session_id, payload)

    @app.get("/api/sessions/{session_id}/export")
    def export(session_id: str):
        return JSONResponse(controller.export(session_id), headers={"Content-Disposition": 'attachment; filename="learning-evidence.json"'})

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    if pilot:
        pilot.mount(app)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
