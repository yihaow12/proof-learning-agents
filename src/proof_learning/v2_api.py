"""FastAPI entry points for an isolated, explicitly synthetic integration run."""

import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field

from .agents import Team
from .controller import Controller
from .v2_catalog import BANK_VERSION, CONTRACT_VERSION, SKILL_MAP_REVISION, TIMING_POLICY_REVISION
from .v2_common import V2Error, open_pilot_store
from .v2_fixtures import SEQUENCES, install_fixtures
from .v2_flow import FlowCommand, FlowService, StartPilot
from .v2_receipts import ReceiptService, RetryReview, Submit


PilotCommand = Annotated[Submit | RetryReview | FlowCommand, Field(discriminator="action")]


class SyntheticPilot:
    def __init__(self, path: str, team: Team, clock, *, worker: bool):
        store = open_pilot_store(path)
        install_fixtures(store)
        controller = Controller(store, team, clock)
        self.flow = FlowService(controller)
        self.receipts = ReceiptService(controller, self.flow)
        self.worker = worker

    @asynccontextmanager
    async def lifespan(self, app: FastAPI):
        stop = asyncio.Event()

        async def dispatch():
            while not stop.is_set():
                try:
                    if await asyncio.to_thread(self.receipts.run_next):
                        continue
                except sqlite3.OperationalError:
                    logging.getLogger(__name__).warning("Pilot review storage is temporarily unavailable.")
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.25)
                except TimeoutError:
                    pass

        task = asyncio.create_task(dispatch()) if self.worker else None
        try:
            yield
        finally:
            stop.set()
            if task:
                await task

    def mount(self, app: FastAPI):
        app.state.pilot = self.flow
        app.state.receipts = self.receipts

        @app.exception_handler(V2Error)
        async def domain_error(request, error):
            body = {"error": {"code": error.code, "message": error.message, **error.details}}
            if error.details.get("reason") == "missing_anchor":
                body.update(delayed_anchor_at=None, target_at=None, opens_at=None, closes_at=None)
            return JSONResponse(body, status_code=error.status)

        @app.get("/pilot")
        def pilot_page():
            return FileResponse(Path(__file__).with_name("static") / "pilot.html")

        @app.get("/api/v2/config")
        def pilot_config():
            return {
                "protocol_version": 2,
                "contract_version": CONTRACT_VERSION,
                "timing_policy_revision": TIMING_POLICY_REVISION,
                "related_skill_map_revision": SKILL_MAP_REVISION,
                "bank_version": BANK_VERSION,
                "evidence_kind": "synthetic",
                "sequences": [
                    {"id": SEQUENCES["LC"], "label": "Divisors and linear combinations"},
                    {"id": SEQUENCES["CD"], "label": "Coprimality and divisibility"},
                ],
            }

        @app.post("/api/v2/sessions", status_code=201)
        def start(payload: StartPilot):
            return self.flow.start(payload.sequence_id, request_id=payload.request_id)

        @app.get("/api/v2/sessions/{session_id}")
        def get(session_id: str):
            return self.flow.get(session_id)

        @app.post("/api/v2/sessions/{session_id}/commands")
        def command(session_id: str, payload: PilotCommand):
            if isinstance(payload, FlowCommand):
                return self.flow.execute(session_id, payload)
            return JSONResponse(self.receipts.execute(session_id, payload), status_code=202)

        @app.get("/api/v2/sessions/{session_id}/receipts/{request_id}")
        def receipt(session_id: str, request_id: str):
            return self.receipts.receipt(session_id, request_id)

        @app.get("/api/v2/sessions/{session_id}/review-jobs/{job_id}")
        def status(session_id: str, job_id: str):
            return self.receipts.status(session_id, job_id)

        @app.get("/api/v2/sessions/{session_id}/export")
        def export(session_id: str):
            return JSONResponse(self.flow.export(session_id),
                                headers={"Content-Disposition": 'attachment; filename="synthetic-learning-evidence.json"'})
