import os
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.errors import ApiError
from app.routes.connection_routes import router as connection_router
from app.routes.discovery_routes import router as discovery_router
from app.routes.identity_routes import router as identity_router
from app.routes.transformation_routes import router as transformation_router
from app.routes.simulation_routes import router as simulation_router
from app.routes.mapping_routes import router as mapping_router
from app.routes.migration_routes import router
from app.routes.project_routes import router as project_router
from app.routes.review_routes import router as review_router
from app.routes.workspace_routes import router as workspace_router

app = FastAPI(
    title="CRM Data Migration Mapping Intelligence",
    description="Deterministic, explainable CRM schema mapping MVP. No production migration writes.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv(
        "CRM_ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:4173,http://127.0.0.1:4173",
    ).split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    supplied = (request.headers.get("X-Correlation-ID") or "").strip()
    correlation_id = supplied[:128] if supplied else str(uuid4())
    request.state.correlation_id = correlation_id
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = correlation_id
    return response


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    correlation_id = getattr(request.state, "correlation_id", None) or str(uuid4())
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "correlation_id": correlation_id,
            }
        },
        headers={"X-Correlation-ID": correlation_id},
    )


@app.get("/health")
def health():
    return {"status": "ok"}


app.include_router(router)
app.include_router(project_router)
app.include_router(workspace_router)
app.include_router(connection_router)
app.include_router(discovery_router)
app.include_router(mapping_router)
app.include_router(review_router)
app.include_router(identity_router)
app.include_router(transformation_router)
app.include_router(simulation_router)
