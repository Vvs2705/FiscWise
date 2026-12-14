"""
Configuration Module for FiscWise

Centralized configuration management using Pydantic Settings.
Loads environment variables and provides type-safe configuration access.
"""

import os
import secrets
from typing import List
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

from pydantic import Field, field_validator, ConfigDict
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.

    Uses Pydantic Settings for validation and type safety.
    """

    # Application
    # IMPORTANT: ENVIRONMENT must be declared FIRST — Pydantic v2 populates
    # info.data with fields validated so far (in declaration order).  Any
    # field whose @field_validator reads info.data.get("ENVIRONMENT") must be
    # declared AFTER this line so that ENVIRONMENT is already in info.data
    # when those validators run.
    # SEC-M10: sem ENVIRONMENT, o padrão é "production" quando o processo roda
    # no Cloud Run (que sempre define K_SERVICE) e "development" fora dele.
    ENVIRONMENT: str = Field(
        default_factory=lambda: "production" if os.environ.get("K_SERVICE") else "development"
    )

    APP_NAME: str = "FiscWise"
    APP_VERSION: str = "1.0.0"

    # DEBUG defaults to False so that a missing DEBUG env var in production
    # never causes a startup crash.  The validator below overrides to False
    # whenever ENVIRONMENT=production, regardless of the value supplied.
    DEBUG: bool = False

    # Database
    DATABASE_URL: str = ""
    # Conexões por instância. O pooler do Supabase (session mode) aceita 15 no
    # total; num deploy a revisão velha e a nova rodam juntas, então cada uma
    # fica com no máximo 7 (5 + 2) para as duas caberem sem "max clients reached".
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 2

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def fix_database_url(cls, v: str, info) -> str:
        """Ensure DATABASE_URL uses the asyncpg driver and remove sslmode param.

        Supabase URLs include sslmode parameter which asyncpg doesn't support.
        In production the value MUST be provided via Fly.io secrets.
        We intentionally do NOT raise here if the value is missing so
        that the process can start and the /api/v1/health endpoint (which
        does NOT touch the database) can respond to the Fly.io health-
        check while migrations are still running.  The database engine is
        created lazily (deps.py) so a missing DATABASE_URL only causes an
        error when the first DB-bound request arrives.
        """
        if not v:
            environment = info.data.get("ENVIRONMENT", "development")
            if environment in {"production", "staging"}:
                # Log a clear warning but do NOT crash at import time.
                # The startup_event and migration script will surface the
                # error with a useful message.
                import logging as _logging
                _logging.getLogger(__name__).critical(
                    "DATABASE_URL secret is not set in Fly.io. "
                    "Run: flyctl secrets set DATABASE_URL=<your-supabase-url>"
                )
                return ""
            # Dev default only if not in production
            return "postgresql+asyncpg://fiscwise:dev_password@localhost:5432/fiscwise_db"

        if isinstance(v, str):
            # Parse URL and convert to asyncpg dialect
            parsed = urlparse(v)

            # Ensure asyncpg scheme
            if parsed.scheme == "postgres":
                parsed = parsed._replace(scheme="postgresql+asyncpg")
            elif parsed.scheme == "postgresql" and "+asyncpg" not in parsed.scheme:
                parsed = parsed._replace(scheme="postgresql+asyncpg")

            # Parse and fix query parameters
            params = parse_qs(parsed.query, keep_blank_values=True)

            # Remove sslmode (asyncpg doesn't support it)
            if "sslmode" in params:
                del params["sslmode"]

            # Add asyncpg-compatible SSL params
            if "ssl" not in params:
                params["ssl"] = ["require"]
            if "statement_cache_size" not in params:
                params["statement_cache_size"] = ["0"]

            # Rebuild query string
            new_query = urlencode(params, doseq=True)

            # Rebuild URL
            return urlunparse((
                parsed.scheme,
                parsed.netloc,
                parsed.path,
                parsed.params,
                new_query,
                parsed.fragment
            ))
        return v

    # Redis — opcional. Sem ele o rate limit conta em memória do processo
    # (exato com uma instância no Cloud Run). Configurar só quando o serviço
    # passar de uma instância, para o contador valer para todas.
    REDIS_URL: str = ""
    RATE_LIMIT_STRICT: bool = False
    # Rate limit geral da API (app/core/rate_limit.py), por minuto.
    RATE_LIMIT_USER_PER_MINUTE: int = 300  # por usuário logado ou chave de API
    RATE_LIMIT_ANON_PER_MINUTE: int = 120  # por IP, sem credencial válida

    # Rotinas agendadas: "internal" = APScheduler no próprio processo (dev,
    # servidor sempre ligado); "external" = Cloud Scheduler chama
    # POST /api/v1/internal/tick de hora em hora (Cloud Run com scale-to-zero).
    SCHEDULER_MODE: str = "internal"
    # Segredo exigido no header X-Cron-Secret do tick. Vazio = tick desligado.
    CRON_SECRET: str = ""

    # Internal diagnostics expose database details and are disabled by default.
    DIAGNOSTICS_ENABLED: bool = False
    
    # JWT Authentication
    JWT_SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    @field_validator("JWT_SECRET_KEY", mode="before")
    @classmethod
    def validate_jwt_secret(cls, v: str, info) -> str:
        """Ensure JWT_SECRET_KEY is set securely.

        Same reasoning as DATABASE_URL: do not crash at import time so
        that the health endpoint can respond.  A missing key is surfaced
        as a 500 on the first auth request rather than killing the process.
        """
        environment = info.data.get("ENVIRONMENT", "development")

        if not v:
            if environment in {"production", "staging"}:
                import logging as _logging
                _logging.getLogger(__name__).critical(
                    "JWT_SECRET_KEY secret is not set in Fly.io. "
                    "Run: flyctl secrets set JWT_SECRET_KEY=$(openssl rand -hex 64)"
                )
                return ""
            # SEC-M10: nada de chave fixa no código. Fora de produção, sem
            # segredo configurado, cada processo sorteia o seu (tokens não
            # sobrevivem a um restart, mas ninguém consegue forjá-los).
            import logging as _logging
            _logging.getLogger(__name__).warning(
                "JWT_SECRET_KEY ausente: usando chave aleatória deste processo "
                "(defina JWT_SECRET_KEY no .env para sessões estáveis)."
            )
            return secrets.token_hex(32)

        # SEC-M10: fora de "test", segredo JWT curto é recusado já no import.
        # Em production/staging não quebra o import (o /health precisa
        # responder); o lifespan de main.py aborta o boot nesse caso.
        if environment not in {"production", "staging", "test", "testing"} and len(v) < 32:
            raise ValueError(
                "JWT_SECRET_KEY precisa de 32+ caracteres (gere com: openssl rand -hex 64)."
            )

        if environment in {"production", "staging"} and "dev_secret" in v.lower():
            # NEVER raise ValueError here — it causes a ValidationError at import
            # time (settings = Settings()) which kills the process before uvicorn
            # starts, resulting in 0.0.0.0:8000 never being bound.
            # Surface as CRITICAL log instead; the health endpoint still responds
            # and the operator can fix the secret without a redeploy.
            import logging as _logging
            _logging.getLogger(__name__).critical(
                "JWT_SECRET_KEY appears to use a development default in production. "
                "Auth endpoints will be insecure. "
                "Regenerate with: flyctl secrets set JWT_SECRET_KEY=$(openssl rand -hex 64)"
            )
        return v
    
    # CORS
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:8000"

    # URL pública da API: base do notification_url do Mercado Pago.
    # Produção define em cloudrun.env.yaml (URL do Cloud Run).
    PUBLIC_URL: str = "https://fiscwise-api-45ckqevl6a-rj.a.run.app"
    
    # Google OAuth
    GOOGLE_CLIENT_ID: str = ""

    # Supabase Storage
    SUPABASE_URL: str = ""
    SUPABASE_SECRET_KEY: str = ""

    # Mercado Pago (gateway de pagamento — assinatura mensal via preapproval).
    # Cobrança real fica TRANCADA por PAGAMENTOS_GO_LIVE: o código fica pronto,
    # mas /billing/checkout responde 503 até o go-live explícito + secrets no Fly.
    MERCADO_PAGO_ACCESS_TOKEN: str = ""
    MERCADO_PAGO_PUBLIC_KEY: str = ""
    MERCADO_PAGO_WEBHOOK_SECRET: str = ""
    PAGAMENTOS_GO_LIVE: bool = False

    # Cofre de certificados A1 (app/domain/certificados/cofre.py): chave
    # AES-256 em base64 (32 bytes). Vazia = envio de certificado desligado (503).
    # Gerar: python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"
    CERT_ENCRYPTION_KEY: str = ""

    # Segredo-MESTRE do webhook de entrada do WhatsApp. Cada escritório usa o
    # próprio segredo no header X-Webhook-Secret: HMAC-SHA256(mestre,
    # "whatsapp-webhook:v1:<tenant_id>"), mostrado em GET /whatsapp/webhook-secret.
    # O mestre sozinho não é aceito. Vazio: aceito só em dev; em
    # produção/staging o webhook é rejeitado.
    WHATSAPP_WEBHOOK_SECRET: str = ""

    # WhatsApp oficial da Meta (Lote N3, WPP-01/02). "simulado" (padrão): nada
    # sai do sistema, como antes. "meta_cloud": envia e recebe pela Cloud API
    # da Meta, com o número que cada escritório conecta pelo Embedded Signup.
    # Só ligar depois da verificação da empresa, do acesso de Tech Provider e
    # da revisão do app na Meta (DEPLOY.md, seção do WhatsApp).
    WHATSAPP_PROVIDER: str = "simulado"
    WHATSAPP_GRAPH_API_VERSION: str = "v27.0"
    # Dados do app da V-STACK na Meta. O ID do app e o ID da configuração do
    # Embedded Signup são públicos (vão para o navegador); o segredo do app e o
    # token de verificação do webhook são segredos (Secret Manager).
    META_APP_ID: str = ""
    META_APP_SECRET: str = ""
    META_EMBEDDED_SIGNUP_CONFIG_ID: str = ""
    META_WEBHOOK_VERIFY_TOKEN: str = ""
    # WPP-03: resposta automática pelo assistente, só sobre o atendimento
    # contábil do escritório. Desligada até o dono decidir ligar.
    WHATSAPP_ASSISTENTE_ATIVO: bool = False

    # Jobs agendados de negócio (cobrança, obrigações, lembretes) rodam só onde
    # RUN_SCHEDULER=true. Só vale em SCHEDULER_MODE=internal: com 2+ máquinas, deixe
    # true em UMA só, senão tudo roda em dobro (no modo external quem dispara é o tick).
    RUN_SCHEDULER: bool = True

    # Resend (e-mail transacional: OTP 2FA, confirmação LGPD).
    # Sem RESEND_ENABLED+RESEND_API_KEY o serviço cai em fallback (só loga).
    RESEND_API_KEY: str = ""
    RESEND_FROM: str = "FiscWise <nao-responda@fiscwise.com.br>"
    RESEND_ENABLED: bool = False
    # URL do frontend (para as back_urls do checkout).
    APP_URL: str = "https://www.fiscwise.com.br"
    # URL do portal do cliente (links em e-mails). Vazio → APP_URL + "/portal".
    PORTAL_URL: str = ""

    # Monitor Fiscal (situação cadastral do CNPJ): "brasilapi" | "mock".
    # "brasilapi" consulta a API pública e gratuita da BrasilAPI; "mock" é só
    # para testes e responde 503 em produção/staging.
    FISCAL_MONITOR_PROVIDER: str = "brasilapi"
    BRASILAPI_BASE_URL: str = "https://brasilapi.com.br/api"
    BRASILAPI_TIMEOUT_SECONDS: float = 10.0

    # e-CAC (situação fiscal: pendências/débitos/certidão): "mock" | "integra_contador".
    # Em produção/staging com "mock" o /refresh responde 503 (sem gravar nada).
    ECAC_PROVIDER: str = "mock"

    # NFS-e: "mock" | "nacional". Em produção/staging com "mock" emitir/cancelar
    # responde 503 e a nota não muda de status.
    NFSE_PROVIDER: str = "mock"
    # Padrão nacional (Sefin Nacional): "producao_restrita" (testes) | "producao".
    NFSE_AMBIENTE: str = "producao_restrita"
    NFSE_SEFIN_URL_PRODUCAO: str = "https://sefin.nfse.gov.br/SefinNacional"
    NFSE_SEFIN_URL_RESTRITA: str = "https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional"
    NFSE_TIMEOUT_SECONDS: float = 30.0
    # Arquivo de CAs para validar o servidor do governo (vazio = certifi).
    NFSE_CA_BUNDLE: str = ""
    # Série da DPS usada pelo FiscWise (1 a 4 dígitos) e versão do aplicativo.
    NFSE_SERIE_DPS: str = "1"
    NFSE_VERSAO_APLICATIVO: str = "FiscWise-1.0"
    # Versão do leiaute da DPS por ambiente (NFS-02): "1.01" (NT 004 + NT 007,
    # endpoint /SefinNacional) ou "1.02" (NT 009). Produção na 1.02 usa o
    # endpoint /v2. O XSD 1.02 oficial fica em NFSE_XSD_DIR_V102 (vazio = pasta
    # esquemas_v1_02 do módulo nfse_nacional); sem ele a DPS 1.02 não sai.
    NFSE_VERSAO_DPS_PRODUCAO: str = "1.01"
    NFSE_VERSAO_DPS_RESTRITA: str = "1.02"
    NFSE_SEFIN_URL_PRODUCAO_V102: str = "https://sefin.nfse.gov.br/v2"
    NFSE_XSD_DIR_V102: str = ""
    # Convênio do município (NFS-01): antes de emitir, consulta a API de
    # Parâmetros Municipais do ADN; município fora do Emissor Nacional é
    # bloqueado com mensagem clara.
    NFSE_VERIFICAR_CONVENIO: bool = True
    NFSE_PARAMETRIZACAO_URL_PRODUCAO: str = "https://adn.nfse.gov.br/parametrizacao"
    NFSE_PARAMETRIZACAO_URL_RESTRITA: str = "https://adn.producaorestrita.nfse.gov.br/parametrizacao"
    NFSE_CONVENIO_CACHE_SEGUNDOS: float = 21600.0

    # Fiscal mailbox (e-CAC / DTE) provider: "mock" | "serpro"
    # "serpro" uses the Integra Contador gateway (Caixa Postal) and requires
    # the SERPRO_* credentials below; "mock" keeps the deterministic provider.
    FISCAL_MAILBOX_PROVIDER: str = "mock"
    SERPRO_CONSUMER_KEY: str = ""
    SERPRO_CONSUMER_SECRET: str = ""
    SERPRO_AUTH_URL: str = "https://autenticacao.sapi.serpro.gov.br/authenticate"
    SERPRO_INTEGRA_BASE_URL: str = "https://gateway.apiserpro.serpro.gov.br/integra-contador/v1"
    # CNPJ of the contracting accounting office and of the request author
    # (usually the same e-CNPJ that signed the Integra Contador contract).
    SERPRO_CONTRATANTE_CNPJ: str = ""
    SERPRO_AUTOR_PEDIDO_CNPJ: str = ""
    # Optional mTLS client certificate (PEM paths) when the contract requires it.
    SERPRO_CERT_PATH: str = ""
    SERPRO_CERT_KEY_PATH: str = ""
    SERPRO_TIMEOUT_SECONDS: float = 30.0
    # "trial" usa o ambiente de demonstração público do SERPRO (dados simulados,
    # sem custo, sem credencial). Só vale fora de produção/staging. Vazio = usar
    # as credenciais de cada escritório (Configurações > Integração SERPRO).
    SERPRO_AMBIENTE: str = ""

    # OpenAI — único provider de IA em uso (Calculadora Fiscal + assistente).
    # (ANTHROPIC/VOYAGE removidos: eram do RAG desativado na Phase 5.)
    OPENAI_API_KEY: str = ""
    # Modelo da IA. gpt-4o-mini sai do ar na API em 14/01/2027; o substituto
    # indicado pela OpenAI é o gpt-6-luna (modelo de raciocínio, mais barato).
    OPENAI_MODEL: str = "gpt-6-luna"

    # Observability
    SENTRY_DSN: str = ""
    SENTRY_TRACES_SAMPLE_RATE: float = 0.1
    SENTRY_PROFILES_SAMPLE_RATE: float = 0.0
    # Log JSON por requisição (app/core/request_log.py). Sempre ligado em
    # production/staging; em dev, só com REQUEST_LOG_JSON=true.
    REQUEST_LOG_JSON: bool = False
    
    @field_validator("DEBUG", mode="before")
    @classmethod
    def validate_debug_mode(cls, v, info) -> bool:
        """Ensure DEBUG is False in production.

        Pydantic passes env var values as strings before coercion.
        Normalise to a real bool here so the comparison is reliable.

        NOTE: We do NOT raise ValueError here.  Raising at import time
        would crash the process before uvicorn ever starts, resulting in a
        502 Bad Gateway on Fly.io even though /api/v1/health does not need
        DEBUG to be set.  Instead we silently force DEBUG=False in
        production and emit a CRITICAL log so the issue is visible in logs.
        """
        import logging as _logging

        # Normalise string → bool  ("False" / "false" / "0" → False)
        if isinstance(v, str):
            v = v.lower() not in ("false", "0", "no", "off")

        environment = info.data.get("ENVIRONMENT", "development")
        if environment == "production" and v is True:
            _logging.getLogger(__name__).critical(
                "DEBUG=True detected in production environment. "
                "Forcing DEBUG=False. Set DEBUG=False (or omit the var) "
                "in Fly.io secrets to suppress this warning."
            )
            return False
        return v
    
    # RAG Config
    CHUNK_SIZE: int = 1000
    CHUNK_OVERLAP: int = 200
    TOP_K_RESULTS: int = 5
    EMBEDDING_DIMENSIONS: int = 1024

    @property
    def portal_url(self) -> str:
        """Client portal base URL (no trailing slash)."""
        return (self.PORTAL_URL or f"{self.APP_URL.rstrip('/')}/portal").rstrip("/")

    @property
    def allowed_origins_list(self) -> List[str]:
        """Parse ALLOWED_ORIGINS into a list, stripping localhost/127.0.0.1 in staging/production."""
        origins = [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",")]
        if self.ENVIRONMENT in {"production", "staging"}:
            origins = [o for o in origins if "localhost" not in o and "127.0.0.1" not in o]
        return origins
    
    model_config = ConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore"
    )


# Global settings instance
settings = Settings()
