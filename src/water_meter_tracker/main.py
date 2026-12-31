from asyncio import to_thread
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .api import router
from .billing_api import router as billing_router
from .config import Settings
from .domain import Conflict
from .integrations import workers
from .persistence import open_database
from .services import Tracker


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
    path = Path(application.state.settings.database_path)
    engine = await to_thread(open_database, path)
    try:
        application.state.tracker = Tracker(engine)
        async with workers(application.state.tracker, application.state.settings) as diagnostics:
            application.state.diagnostics = diagnostics
            yield
    finally:
        await to_thread(engine.dispose)


app = FastAPI(title="Water Meter Tracker", openapi_url=None, lifespan=lifespan)
app.state.settings = Settings()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.exception_handler(Conflict)
async def conflict(request: Request, error: Conflict) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=409)


@app.exception_handler(LookupError)
async def missing(request: Request, error: LookupError) -> JSONResponse:
    if str(error) not in {"unknown_revision", "unknown_meter", "unknown_cycle"}:
        raise error
    return JSONResponse({"detail": str(error)}, status_code=404)


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
    fields = [item["loc"][-1] for item in error.errors() if item["loc"]]
    return JSONResponse({"detail": "invalid_input", "fields": fields}, status_code=422)


@app.exception_handler(ValueError)
async def invalid_value(request: Request, error: ValueError) -> JSONResponse:
    return JSONResponse({"detail": "invalid_value"}, status_code=422)


app.include_router(router)
app.include_router(billing_router)
