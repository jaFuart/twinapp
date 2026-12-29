import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException

from . import admin, attachments, auth, billing, private_vault, workspace, dataops, extension, extension_credentials, mobile_autofill, mobile_notifications, password_import, phone, phone_lab, registration_code, routes, sharing, vault
from .core import PRODUCTION, PUBLIC_URL
from .db import SessionLocal
from .schema_version import HEAD
from . import parking

app = FastAPI(title="Твин", version="0.1.0", docs_url=None if PRODUCTION else "/api/docs",
              redoc_url=None, openapi_url=None if PRODUCTION else "/api/openapi.json")
for group in (auth, routes, attachments, workspace, private_vault, billing, phone, dataops, admin, extension, extension_credentials, registration_code, mobile_autofill, mobile_notifications, password_import, sharing, vault):
    app.include_router(group.router, prefix="/api/v1")
app.include_router(parking.router, prefix="/api/v1")
if phone_lab.local_enabled():
    app.include_router(phone_lab.router, prefix="/api/v1")

app.add_middleware(CORSMiddleware, allow_origins=[PUBLIC_URL], allow_credentials=True,
                   allow_methods=["GET", "POST", "DELETE", "PATCH"],
                   allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key", "If-Match", "X-Download-Token"])


def error(request, code, message, status, details=None):
    return JSONResponse({"error": {"code": code, "message": message,
                        "details": details or {}, "request_id": request.state.request_id}}, status_code=status)


@app.middleware("http")
async def protect(request: Request, call_next):
    request.state.request_id = str(uuid.uuid4())
    write = request.method not in {"HEAD", "GET", "OPTIONS"}
    # Provider callbacks authenticate their signed body, never a browser session.
    webhook = request.url.path.startswith("/api/v1/webhooks/")
    extension_api = request.url.path.startswith("/api/v1/extension/")
    origin = request.headers.get("origin")
    if extension_api and origin == extension.EXTENSION_ORIGIN:
        if request.method == "OPTIONS":
            result = JSONResponse(None, status_code=200)
        else:
            result = await call_next(request)
        if "Access-Control-Allow-Credentials" in result.headers:
            del result.headers["Access-Control-Allow-Credentials"]
        result.headers.update({"Access-Control-Allow-Origin": origin, "Vary": "Origin",
                               "Access-Control-Allow-Methods": "POST",
                               "Access-Control-Allow-Headers": "Content-Type, Authorization"})
    elif extension_api or origin == extension.EXTENSION_ORIGIN or (write and not webhook and origin != PUBLIC_URL):
        result = error(request, "ORIGIN_DENIED", "Запрос отправлен с другого сайта", 403)
    else:
        result = await call_next(request)
    result.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                           "Referrer-Policy": "no-referrer", "X-Request-ID": request.state.request_id})
    return result


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    field = exc.detail if isinstance(exc.detail, dict) else {}
    return error(request, field.get("code", "NOT_FOUND" if exc.status_code == 404 else "REQUEST_FAILED"),
                 field.get("message", "Запрос не выполнен"), exc.status_code, field.get("details"))


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # Pydantic's full error includes raw values, including passwords and message bodies.
    fields = [str(item["loc"][-1])[:40] for item in exc.errors() if item.get("loc")]
    return error(request, "VALIDATION_FAILED", "Проверьте поля запроса", 422, {"fields": fields})


@app.get("/api/v1/health/live")
def live():
    return {"ok": True}


@app.get("/api/v1/health/ready")
def ready():
    with SessionLocal() as db:
        try:
            revision = db.scalar(text("SELECT version_num FROM alembic_version"))
        except Exception:
            revision = None
    return JSONResponse({"ok": revision == HEAD}, status_code=200 if revision == HEAD else 503)
