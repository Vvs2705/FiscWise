"""
FiscWise API - Main Application Entry Point

This module initializes the FastAPI application with all necessary
middleware, routers, and configuration.
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import logging
import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

from app.core.campo_cifrado import CifraIndisponivel
from app.core.config import settings
from app.core.http_client import ExternalServiceError
from app.core.middleware import TenantMiddleware
from app.core.rate_limit import RateLimitMiddleware
from app.core.request_log import RequestLogMiddleware, request_log_enabled
from app.core.deps import DeviceAuthError, get_sessionmaker
from app.api.v1.api import api_router
from app.services.scheduler import start_scheduler, stop_scheduler

from sqlalchemy import text

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

if settings.SENTRY_DSN:
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        release=f"fiscwise-api@{settings.APP_VERSION}",
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        profiles_sample_rate=settings.SENTRY_PROFILES_SAMPLE_RATE,
        integrations=[
            FastApiIntegration(),
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
            SqlalchemyIntegration(),
        ],
        send_default_pii=False,
    )
    logger.info("Sentry initialized for backend environment=%s", settings.ENVIRONMENT)


_PLACEHOLDER_MARKERS = ("dev_secret", "changeme", "change_me", "your-", "example", "placeholder")


def weak_production_secrets() -> list[str]:
    """Segredos presentes porém fracos/placeholder em production/staging.

    Antes só a AUSÊNCIA abortava o boot; um JWT_SECRET_KEY de exemplo subia com
    log CRITICAL e permitia forjar tokens.
    """
    if settings.ENVIRONMENT not in {"production", "staging"}:
        return []
    weak = []
    jwt = settings.JWT_SECRET_KEY or ""
    if jwt and (len(jwt) < 32 or any(m in jwt.lower() for m in _PLACEHOLDER_MARKERS)):
        weak.append("JWT_SECRET_KEY (fraco ou de exemplo; use openssl rand -hex 64)")
    return weak


def chave_cofre_problema_em_producao() -> str | None:
    """SEC-B6: em produção, CERT_ENCRYPTION_KEY é obrigatória e precisa ser válida.

    Sem ela o segredo do 2FA ficaria em texto puro e o cofre A1 desligado.
    Só confere presença e formato (base64 de 32 bytes); nunca gera nem troca a
    chave (trocar invalida certificados e 2FA já cifrados).
    """
    if settings.ENVIRONMENT != "production":
        return None
    import base64
    import binascii

    bruto = (settings.CERT_ENCRYPTION_KEY or "").strip()
    if not bruto:
        return "CERT_ENCRYPTION_KEY (ausente: segredo do 2FA ficaria em texto puro)"
    try:
        chave = base64.b64decode(bruto, validate=True)
    except (binascii.Error, ValueError):
        return "CERT_ENCRYPTION_KEY (inválida: esperado base64 de 32 bytes)"
    if len(chave) != 32:
        return "CERT_ENCRYPTION_KEY (inválida: esperado base64 de 32 bytes)"
    return None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Application lifespan context manager.

    Handles startup validation and graceful shutdown.
    Replaces the deprecated @app.on_event("startup") / @app.on_event("shutdown").
    """
    # ── Startup ──────────────────────────────────────────────────────────────
    logger.info("FiscWise API starting up...")
    logger.info("Environment: %s", settings.ENVIRONMENT)

    missing_secrets: list[str] = []

    if not settings.DATABASE_URL:
        logger.critical(
            "[MISSING SECRET] DATABASE_URL is not set. "
            "DB-bound endpoints will fail until this secret is configured. "
            "Run: flyctl secrets set DATABASE_URL=<your-supabase-connection-string>"
        )
        missing_secrets.append("DATABASE_URL")
    else:
        logger.info("DATABASE_URL: configured")

    if not settings.JWT_SECRET_KEY:
        logger.critical(
            "[MISSING SECRET] JWT_SECRET_KEY is not set. "
            "All auth endpoints will fail until this secret is configured. "
            "Run: flyctl secrets set JWT_SECRET_KEY=$(openssl rand -hex 64)"
        )
        missing_secrets.append("JWT_SECRET_KEY")
    else:
        logger.info("JWT_SECRET_KEY: configured")

    missing_secrets += weak_production_secrets()
    # SEC-B6: sem a chave do cofre, gravar segredo de 2FA ou certificado já
    # responde 503 (campo_cifrado.CifraIndisponivel). O boot NÃO aborta por
    # isso: abortar travaria todo deploy de backend até o dono criar o segredo.
    problema_cofre = chave_cofre_problema_em_producao()
    if problema_cofre:
        logger.critical("STARTUP CRITICAL: %s (cofre e 2FA cifrado indisponíveis)", problema_cofre)

    if missing_secrets:
        message = f"STARTUP CRITICAL: Required secrets are missing: {', '.join(missing_secrets)}"
        logger.critical(message)
        if settings.ENVIRONMENT in {"production", "staging"}:
            logger.critical("Failing closed: startup aborted.")
            raise RuntimeError(message)
    else:
        logger.info("All required secrets are present.")

    logger.info("Application initialized successfully")

    # Start background scheduler for tasks like monthly billing
    await start_scheduler()

    yield  # Application runs here

    # ── Shutdown ──────────────────────────────────────────────────────────────
    logger.info("FiscWise API shutting down...")
    await stop_scheduler()
    logger.info("Cleanup completed successfully")


# Initialize FastAPI application
show_docs = settings.ENVIRONMENT not in {"production", "staging"}

app = FastAPI(
    title="FiscWise API",
    description="Production-grade B2B SaaS platform for Brazilian accounting and financial services",
    version="1.0.0",
    docs_url="/docs" if show_docs else None,
    redoc_url="/redoc" if show_docs else None,
    openapi_url="/openapi.json" if show_docs else None,
    lifespan=lifespan,
)

# ── Middleware stack ───────────────────────────────────────────────────────
# Starlette executes the LAST-added middleware as the OUTERMOST layer.
# Therefore the order of `add_middleware` calls below is intentional:
#   request flow  →  CORS → RateLimit → Tenant → route
#   response flow →  route → Tenant → RateLimit → CORS
#
# CORSMiddleware MUST be the outermost layer (added LAST) so that EVERY
# response — including error responses produced by the inner Tenant (400)
# and RateLimit (429/503) middlewares — carries the Access-Control-Allow-Origin
# header. If CORS were inner, those error responses would reach the browser
# without CORS headers and surface as a misleading "CORS policy / ERR_FAILED"
# network error instead of the real status. That class of failure is exactly
# what made login appear broken in production (see CORRECOES.md C1).

# Tenant Isolation Middleware (innermost custom layer)
app.add_middleware(TenantMiddleware)

# Rate limiting middleware. In strict mode, protected routes fail closed without Redis.
app.add_middleware(RateLimitMiddleware, redis_url=settings.REDIS_URL or None)

# CORS Configuration — added LAST on purpose so it is the OUTERMOST middleware.
if settings.ENVIRONMENT in {"production", "staging"} and not settings.allowed_origins_list:
    logger.critical(
        "ALLOWED_ORIGINS resolves to an EMPTY list in environment=%s. Every "
        "browser request from the frontend will be blocked by CORS (no "
        "Access-Control-Allow-Origin header). Set ALLOWED_ORIGINS to the "
        "frontend domain(s), e.g. https://www.fiscwise.com.br",
        settings.ENVIRONMENT,
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Error-Code"],
)

# Request log (JSON no stdout → Cloud Logging) + Server-Timing — added AFTER
# CORS, so it is the OUTERMOST custom layer:
#   RequestLog → CORS → RateLimit → Tenant → route
# Being outermost, the measured duration covers the whole middleware stack and
# every response is logged, including CORS preflights, 429 and 400 errors.
# It never produces a response itself, so it does not interfere with CORS
# being the outermost layer that *answers*. Pure ASGI: no body buffering.
if request_log_enabled(settings.ENVIRONMENT, str(settings.REQUEST_LOG_JSON)):
    app.add_middleware(RequestLogMiddleware)

# Include API v1 routes
app.include_router(api_router, prefix="/api/v1")


@app.exception_handler(DeviceAuthError)
async def _device_auth_error_handler(_request, exc: DeviceAuthError):
    # Corpo plano {"detail", "code"}: o cliente offline decide pelo code (OFFLINE_SYNC.md 5.1).
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": exc.code},
        headers=exc.headers,
    )


@app.exception_handler(CifraIndisponivel)
async def _cifra_indisponivel_handler(_request, _exc: CifraIndisponivel):
    """SEC-B6: produção sem chave de cifra não grava segredo em texto puro."""
    logger.critical("CERT_ENCRYPTION_KEY ausente ou inválida: gravação de segredo recusada.")
    return JSONResponse(
        status_code=503,
        content={
            "detail": "Recurso de segurança temporariamente indisponível. Tente novamente mais tarde.",
            "error_code": "CIFRA_INDISPONIVEL",
        },
    )


@app.exception_handler(ExternalServiceError)
async def external_service_error_handler(_request, exc: ExternalServiceError):
    """Serviço externo fora do ar → 503 (transitório) ou 502, com mensagem clara."""
    return JSONResponse(
        status_code=503 if exc.retryable else 502,
        content={
            "detail": exc.user_message,
            "error_code": "EXTERNAL_SERVICE_UNAVAILABLE",
            "service": exc.service,
        },
        headers={"Retry-After": "60"} if exc.retryable else None,
    )


@app.get("/health", tags=["Health"])
async def health_check():
    """
    Health check endpoint.

    Returns the operational status of the API.
    Used by load balancers and monitoring systems.
    """
    return JSONResponse(
        status_code=200,
        content={"status": "FiscWise API Online"}
    )


@app.get("/live", tags=["Health"])
async def live_check():
    """
    Liveness probe.
    
    Returns basic status to indicate the container is running.
    """
    return JSONResponse(
        status_code=200,
        content={"status": "alive"}
    )


async def _alertar_papel_que_ignora_rls(db) -> None:
    """SEC-B15: alerta se o usuário do banco tem rolsuper ou rolbypassrls.

    Para esses papéis nem FORCE ROW LEVEL SECURITY vale: o isolamento por
    escritório no banco deixaria de existir. Só registra (CRITICAL, vai ao
    Sentry); a resposta pública do /ready não muda e falha aqui não derruba
    a checagem.
    """
    try:
        bind = db.get_bind()
        if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
            return
        linha = (
            await db.execute(
                text(
                    "SELECT rolsuper, rolbypassrls FROM pg_roles "
                    "WHERE rolname = current_user"
                )
            )
        ).first()
    except Exception:  # noqa: BLE001 — checagem extra, nunca derruba o /ready
        logger.warning("Readiness: não deu para conferir o papel do banco (RLS).")
        return
    if linha and (linha[0] or linha[1]):
        logger.critical(
            "[RLS] O usuário do banco da API tem %s: as policies de RLS não valem "
            "para ele. Conecte com um papel sem SUPERUSER e sem BYPASSRLS.",
            "SUPERUSER" if linha[0] else "BYPASSRLS",
        )


@app.get("/ready", tags=["Health"])
async def ready_check():
    """
    Readiness probe.
    
    Verifies that the service is ready to accept requests by querying database.
    Só para checagem pontual (smoke test do deploy). Nunca use como health check
    periódico: cada chamada acorda o banco.
    """
    try:
        session_factory = get_sessionmaker()
        async with session_factory() as db:
            await db.execute(text("SELECT 1"))
            if settings.ENVIRONMENT == "production":
                await _alertar_papel_que_ignora_rls(db)
        return JSONResponse(
            status_code=200,
            content={"status": "ready"}
        )
    except Exception as e:
        logger.error("Readiness probe failed: %s", str(e))
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "error": "Database disconnected"}
        )


@app.get("/", tags=["Root"])
async def root():
    """
    Root endpoint.

    Returns basic API information.
    """
    show_docs = settings.ENVIRONMENT not in {"production", "staging"}
    info = {
        "name": "FiscWise API",
        "version": "1.0.0",
        "status": "operational",
    }
    if show_docs:
        info["docs"] = "/docs"
        info["redoc"] = "/redoc"
    return info


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info"
    )
