"""
Middleware Module for FiscWise

Custom middleware for tenant isolation and request processing.
Enforces X-Tenant-ID header on protected routes.
"""

import uuid
from typing import Set

from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware


# Routes that don't require tenant isolation
_EXCLUDED_PREFIXES: Set[str] = {
    "/health",
    "/api/v1/health",
    "/api/v1/diagnostic",    # Diagnostic endpoints (debugging)
    "/api/v1/admin",         # Admin endpoints (emergency fixes)
    "/api/v1/widget",        # Public embeddable widget (no auth required)
    "/api/v1/internal",      # Cloud Scheduler tick (auth via X-Cron-Secret)
    "/docs",
    "/redoc",
    "/openapi.json",
    "/api/v1/onboarding",
    "/api/v1/portal/invites",       # Public client portal invitation flows
    "/api/v1/portal/magic-link",    # Magic link request/verify (public)
    "/api/v1/billing/webhooks",     # Payment gateway webhooks (public — provider calls these)
    "/api/v1/billing/webhook",      # Mercado Pago webhook (singular — provider não manda X-Tenant-ID)
    "/api/v1/whatsapp/webhooks",    # WhatsApp provider webhooks (public)
}

_EXCLUDED_EXACT_PATHS: Set[str] = {
    "/",
    "/live",                 # Liveness probe (root) — no tenant
    "/ready",                # Readiness probe (root) — used by the Fly.io health check
    "/api/v1/auth/login",
    "/api/v1/auth/google",
    # Link "não quero mais receber ofertas" do e-mail (token assinado, sem login).
    "/api/v1/marketing/descadastro",
    "/api/v1/auth/logout",
    # 2º passo do login: autenticado pelo mfa_token; o navegador ainda não tem
    # tenant_id salvo (sem isto o 2FA falhava num navegador limpo).
    "/api/v1/auth/login/verify-2fa",
    "/api/v1/auth/login/resend-2fa",
    # Esqueci minha senha: público, sem tenant.
    "/api/v1/auth/password-reset/request",
    "/api/v1/auth/password-reset/confirm",
    "/api/v1/auth/password-reset/available",
    # Link de confirmação de e-mail (token assinado no corpo, sem login).
    "/api/v1/auth/verify-email",
    "/api/v1/ready",         # Public database readiness check
    # Catálogo de planos: público (página de preços e landing, sem login).
    "/api/v1/subscription/plans",
    # Convite da equipe (Lote N5): link do e-mail, token no corpo, sem login.
    "/api/v1/equipe/convite/consultar",
    "/api/v1/equipe/convite/aceitar",
}


class TenantMiddleware(BaseHTTPMiddleware):
    """
    Middleware to enforce tenant isolation via X-Tenant-ID header.
    
    For all routes except public endpoints (auth, docs, health),
    this middleware requires the X-Tenant-ID header to be present.
    
    Excluded routes (public access):
        - /health (health check)
        - /docs, /redoc, /openapi.json (API documentation)
        - /api/v1/auth/* (authentication endpoints)
        - /api/v1/onboarding/* (tenant registration)
        - / (root endpoint)
    
    For protected routes:
        - Validates presence of X-Tenant-ID header
        - Returns 400 Bad Request if header is missing
        - Attaches tenant_id to request.state for downstream use
    """
    
    async def dispatch(self, request: Request, call_next):
        """
        Process each request and enforce tenant isolation.
        
        Args:
            request: The incoming HTTP request
            call_next: The next middleware or route handler
            
        Returns:
            Response from the next handler or error response
        """
        # CORS preflight: let CORSMiddleware handle it, never block OPTIONS
        if request.method == "OPTIONS":
            return await call_next(request)

        path = request.url.path

        is_excluded = path in _EXCLUDED_EXACT_PATHS or any(
            path == prefix or path.startswith(f"{prefix}/")
            for prefix in _EXCLUDED_PREFIXES
        )
        
        if is_excluded:
            # Allow public routes to pass through without tenant validation
            return await call_next(request)
        
        # Protected route: require X-Tenant-ID header
        tenant_id = request.headers.get("X-Tenant-ID")
        
        if not tenant_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "detail": "Falta o cabeçalho X-Tenant-ID com o escritório.",
                    "error_code": "TENANT_ID_REQUIRED",
                    "message": "All protected endpoints require the X-Tenant-ID header for tenant isolation"
                }
            )

        try:
            uuid.UUID(tenant_id)
        except ValueError:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "detail": "Cabeçalho X-Tenant-ID inválido.",
                    "error_code": "TENANT_ID_INVALID",
                    "message": "X-Tenant-ID must be a valid UUID"
                }
            )
        
        # Attach tenant_id to request state for use in route handlers
        request.state.tenant_id = tenant_id
        
        # Continue to next middleware or route handler
        response = await call_next(request)
        return response
