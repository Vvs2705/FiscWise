"""Shared test setup for FiscWise backend tests."""

import os
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

@compiles(ARRAY, "sqlite")
def compile_array_sqlite(element, compiler, **kw):
    return "TEXT"

@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(element, compiler, **kw):
    return "JSON"

from fastapi.testclient import TestClient
FASTAPI_AVAILABLE = True

from app.core.security import get_password_hash, create_access_token
from app.models.base import Base
from app.models.operations import AccountingClient
from app.models.tenant import Tenant, SubscriptionStatus
from app.models.user import User, UserRole
APP_MODELS_AVAILABLE = True


os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-ci-at-least-32-chars-long")
os.environ.setdefault("OPENAI_API_KEY", "test")

# A suíte inteira sai do mesmo IP (testclient): o limite geral da API não pode
# interferir; tests/test_rate_limit_api.py testa os limites com app própria.
from app.core.config import settings as _settings  # noqa: E402

_settings.RATE_LIMIT_USER_PER_MINUTE = 1_000_000
_settings.RATE_LIMIT_ANON_PER_MINUTE = 1_000_000


# ============================================================================
# Async Database Fixtures
# ============================================================================


@pytest_asyncio.fixture
async def test_db():
    """In-memory SQLite database for async tests.

    SQLite does not enforce PostgreSQL ENUM types, so SQLAlchemy will create
    the columns as VARCHAR — acceptable for unit tests that only verify
    application-layer logic, not database constraints.
    """
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async_session = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )

    import app.core.deps
    old_engine = app.core.deps._engine
    old_sessionmaker = app.core.deps._AsyncSessionLocal
    app.core.deps._engine = engine
    app.core.deps._AsyncSessionLocal = async_session

    async with async_session() as session:
        yield session
        await session.rollback()

    app.core.deps._engine = old_engine
    app.core.deps._AsyncSessionLocal = old_sessionmaker
    await engine.dispose()


@pytest.fixture
def client(test_db: AsyncSession):
    """FastAPI test client with in-memory SQLite database.

    Overrides get_db dependency to use test_db fixture.
    Skipped if FastAPI is not available.
    """
    if not FASTAPI_AVAILABLE:
        pytest.skip("FastAPI not available")

    from app.main import app
    from app.core.deps import get_db

    # Override the get_db dependency with our test database
    async def override_get_db():
        return test_db

    app.dependency_overrides[get_db] = override_get_db

    http_client = TestClient(app)

    yield http_client

    # Clean up overrides
    app.dependency_overrides.clear()


# ============================================================================
# Tenant and User Fixtures
# ============================================================================


@pytest_asyncio.fixture
async def tenant_a(test_db: AsyncSession):
    """Create tenant A for isolation tests."""
    if not APP_MODELS_AVAILABLE:
        pytest.skip("App models not available")

    tenant = Tenant(
        id=uuid.uuid4(),
        name="Accounting Firm A",
        subscription_status=SubscriptionStatus.TRIAL,
        terms_accepted_at=datetime.now(timezone.utc),
    )
    test_db.add(tenant)
    await test_db.commit()
    await test_db.refresh(tenant)
    return tenant


@pytest_asyncio.fixture
async def tenant_b(test_db: AsyncSession) -> Tenant:
    """Create tenant B for isolation tests."""
    tenant = Tenant(
        id=uuid.uuid4(),
        name="Accounting Firm B",
        subscription_status=SubscriptionStatus.TRIAL,
        terms_accepted_at=datetime.now(timezone.utc),
    )
    test_db.add(tenant)
    await test_db.commit()
    await test_db.refresh(tenant)
    return tenant


@pytest_asyncio.fixture
async def user_a(test_db: AsyncSession, tenant_a: Tenant) -> User:
    """Create user belonging to tenant A."""
    user = User(
        id=uuid.uuid4(),
        email="user.a@firma-a.com",
        hashed_password=get_password_hash("password123"),
        full_name="User A",
        tenant_id=tenant_a.id,
        role=UserRole.OWNER,
        is_active=True,
    )
    test_db.add(user)
    await test_db.commit()
    await test_db.refresh(user)
    return user


@pytest_asyncio.fixture
async def user_b(test_db: AsyncSession, tenant_b: Tenant) -> User:
    """Create user belonging to tenant B."""
    user = User(
        id=uuid.uuid4(),
        email="user.b@firma-b.com",
        hashed_password=get_password_hash("password123"),
        full_name="User B",
        tenant_id=tenant_b.id,
        role=UserRole.MEMBER,
        is_active=True,
    )
    test_db.add(user)
    await test_db.commit()
    await test_db.refresh(user)
    return user


# ============================================================================
# Resource Fixtures (Clients, etc.)
# ============================================================================


@pytest_asyncio.fixture
async def client_a(test_db: AsyncSession, tenant_a: Tenant) -> AccountingClient:
    """Create a client for tenant A."""
    ac = AccountingClient(
        id=uuid.uuid4(),
        tenant_id=tenant_a.id,
        name="Client from Firm A",
        document="76069336914468",
        entity_type="pj",
        tax_regime="lucro_presumido",
        email="client.a@example.com",
        status="active",
    )
    test_db.add(ac)
    await test_db.commit()
    await test_db.refresh(ac)
    return ac


@pytest_asyncio.fixture
async def client_b(test_db: AsyncSession, tenant_b: Tenant) -> AccountingClient:
    """Create a client for tenant B."""
    ac = AccountingClient(
        id=uuid.uuid4(),
        tenant_id=tenant_b.id,
        name="Client from Firm B",
        document="09134865420327",
        entity_type="pj",
        status="active",
    )
    test_db.add(ac)
    await test_db.commit()
    await test_db.refresh(ac)
    return ac


# ============================================================================
# HTTP Client with Auth (for integration tests)
# ============================================================================


@pytest_asyncio.fixture
async def client_with_auth_a(test_db: AsyncSession, user_a: User, client_a: AccountingClient):
    """HTTP client with auth token for user A."""
    from app.main import app
    from app.core.deps import get_db

    app.dependency_overrides[get_db] = lambda: test_db

    http_client = TestClient(app)

    token = create_access_token(
        user_id=str(user_a.id),
        tenant_id=str(user_a.tenant_id),
        role=user_a.role.value,
    )

    http_client.headers.update({
        "Authorization": f"Bearer {token}",
        "X-Tenant-ID": str(user_a.tenant_id),
    })

    yield http_client, user_a, client_a, test_db

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def client_with_auth_b(test_db: AsyncSession, user_b: User, client_b: AccountingClient):
    """HTTP client with auth token for user B."""
    from app.main import app
    from app.core.deps import get_db

    app.dependency_overrides[get_db] = lambda: test_db

    http_client = TestClient(app)

    token = create_access_token(
        user_id=str(user_b.id),
        tenant_id=str(user_b.tenant_id),
        role=user_b.role.value,
    )

    http_client.headers.update({
        "Authorization": f"Bearer {token}",
        "X-Tenant-ID": str(user_b.tenant_id),
    })

    yield http_client, user_b, client_b, test_db

    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _no_job_queue_kick(monkeypatch):
    """O kick pós-enqueue abriria outra sessão no mesmo SQLite em memória
    concorrendo com o teste; os testes chamam run_pending explicitamente."""
    from app.services import job_queue

    monkeypatch.setattr(job_queue, "KICK_ENABLED", False)


@pytest.fixture(autouse=True)
def _reset_catalog_cache():
    """Cache de planos/regras é global: cada teste começa com ele vazio."""
    from app.core.ttl_cache import invalidate_all

    invalidate_all()
    yield
    invalidate_all()


@pytest.fixture(autouse=True)
def _reset_auth_rate_limiter():
    """Todos os testes usam o mesmo IP do TestClient: zera os contadores."""
    from app.core.auth_rate_limiter import auth_rate_limiter

    auth_rate_limiter._login_store.clear()
    auth_rate_limiter._otp_store.clear()
    from app.core import auth_rate_limiter as _arl

    _arl._api_key_store.clear()
    redis_client = getattr(auth_rate_limiter, "_r", None)  # CI sobe Redis com REDIS_URL
    if redis_client is not None:
        for key in redis_client.scan_iter("rl:*"):
            redis_client.delete(key)
    yield


@pytest.fixture(autouse=True)
def _dns_falso(monkeypatch):
    """Testes não usam rede: todo host resolve para um IP público de exemplo.
    Teste de SSRF que precisa de IP interno troca o resolvedor por conta própria."""
    from app.core import safe_http

    async def _resolve(host):
        return ["93.184.216.34"]

    monkeypatch.setattr(safe_http, "resolve_host", _resolve)
