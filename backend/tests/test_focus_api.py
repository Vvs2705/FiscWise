from datetime import date, timedelta

import pytest
from fastapi import status

from app.models.operations import DeadlineItem

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_focus_aggregates_real_sources(client_with_auth_a, test_db):
    http_client, user, client, db = client_with_auth_a
    today = date.today()

    # Seed: one overdue and one due-today deadline item for the client.
    db.add_all(
        [
            DeadlineItem(
                tenant_id=user.tenant_id,
                client_id=client.id,
                title="DCTFWeb",
                due_date=today - timedelta(days=2),
            ),
            DeadlineItem(
                tenant_id=user.tenant_id,
                client_id=client.id,
                title="DAS Simples",
                due_date=today,
            ),
        ]
    )
    await db.commit()

    # Seed: fiscal mailbox messages via the real sync endpoint (mock provider).
    response = http_client.post("/api/v1/fiscal-mailbox/sync")
    assert response.status_code == status.HTTP_200_OK

    response = http_client.get("/api/v1/focus")
    assert response.status_code == status.HTTP_200_OK
    items = response.json()["items"]
    assert len(items) > 0

    by_group = {}
    for item in items:
        by_group.setdefault(item["group"], []).append(item)

    # Overdue deadline lands in critical with the overdue suffix.
    critical_titles = [i["title"] for i in by_group.get("critical", [])]
    assert any("DCTFWeb" in t and "atraso" in t for t in critical_titles)

    # Due-today deadline lands in today.
    today_titles = [i["title"] for i in by_group.get("today", [])]
    assert any("DAS Simples" in t for t in today_titles)

    # Mock mailbox has a critical message (Malha Fina) -> critical group, type ecac.
    assert any(i["type"] == "ecac" for i in by_group.get("critical", []))

    # Every item carries an actionable primary action with an href.
    for item in items:
        assert item["primary_action"]["label"]
        assert item["primary_action"]["href"].startswith("/")
        assert item["client"]


@pytest.mark.asyncio
async def test_focus_requires_auth(client):
    response = client.get(
        "/api/v1/focus",
        headers={"X-Tenant-ID": "9df4b224-c8dc-4cdf-9bb6-40af6d206e62"},
    )
    assert response.status_code in (401, 403)


# ---------------------------------------------------------------------------
# FOC-01: ordem dentro do grupo é regra (risco, prazo, cliente), não IA.
# CER-01: certificado com até 15 dias vira crítico; 16 a 30 dias fica na semana.
# PAI-01: primeiros passos da conta nova, marcados pelos dados reais.
# ---------------------------------------------------------------------------

def _sort_key(item):
    # PRI-01: pontuação (maior primeiro), depois prazo, depois cliente.
    return (
        -item["score"],
        item["deadline"] or "9999-12-31",
        item["client"].lower(),
    )


@pytest.mark.asyncio
async def test_focus_orders_each_group_by_score_then_deadline_then_client(client_with_auth_a):
    from app.models.operations import AccountingClient, DigitalCertificate

    http_client, user, client, db = client_with_auth_a
    today = date.today()
    other = AccountingClient(
        tenant_id=user.tenant_id, name="Alfa Comércio", entity_type="pj", status="active"
    )
    db.add(other)
    await db.flush()
    db.add_all(
        [
            # Semana: prazo mais longe aparece primeiro na consulta (inserido antes).
            DeadlineItem(tenant_id=user.tenant_id, client_id=client.id, title="EFD",
                         due_date=today + timedelta(days=5)),
            DeadlineItem(tenant_id=user.tenant_id, client_id=client.id, title="GIA",
                         due_date=today + timedelta(days=2)),
            DeadlineItem(tenant_id=user.tenant_id, client_id=other.id, title="GIA",
                         due_date=today + timedelta(days=2)),
            # Crítico: atraso (risk critical) e certificado de 10 dias (critical).
            DeadlineItem(tenant_id=user.tenant_id, client_id=client.id, title="DCTFWeb",
                         due_date=today - timedelta(days=1)),
            DigitalCertificate(tenant_id=user.tenant_id, client_id=other.id, label="A1 Alfa",
                               valid_until=today + timedelta(days=10), status="valid"),
        ]
    )
    await db.commit()

    response = http_client.get("/api/v1/focus")
    assert response.status_code == status.HTTP_200_OK
    items = response.json()["items"]

    groups: dict = {}
    for item in items:
        groups.setdefault(item["group"], []).append(item)
    for group_items in groups.values():
        assert group_items == sorted(group_items, key=_sort_key)

    week = [i for i in groups["week"] if i["type"] == "obligation"]
    # Mesmo prazo e mesma multa: o cliente com a DCTFWeb em atraso sobe (risco do cliente).
    gia = [i for i in week if i["title"] == "GIA"]
    assert gia[0]["client"] != "Alfa Comércio"
    assert gia[0]["score"] > gia[1]["score"]
    assert week[-1]["deadline"] == (today + timedelta(days=5)).isoformat()


@pytest.mark.asyncio
async def test_focus_certificate_within_15_days_is_critical(client_with_auth_a):
    from app.models.operations import DigitalCertificate

    http_client, user, client, db = client_with_auth_a
    today = date.today()
    db.add_all(
        [
            DigitalCertificate(tenant_id=user.tenant_id, client_id=client.id, label="A1 curto",
                               valid_until=today + timedelta(days=15), status="valid"),
            DigitalCertificate(tenant_id=user.tenant_id, client_id=client.id, label="A1 médio",
                               valid_until=today + timedelta(days=16), status="valid"),
            DigitalCertificate(tenant_id=user.tenant_id, client_id=client.id, label="A1 longe",
                               valid_until=today + timedelta(days=31), status="valid"),
        ]
    )
    await db.commit()

    items = http_client.get("/api/v1/focus").json()["items"]
    certs = {i["deadline"]: i for i in items if i["type"] == "certificate"}

    curto = certs[(today + timedelta(days=15)).isoformat()]
    assert curto["group"] == "critical"
    assert curto["risk"] == "critical"

    medio = certs[(today + timedelta(days=16)).isoformat()]
    assert medio["group"] == "week"
    assert medio["risk"] == "medium"

    assert (today + timedelta(days=31)).isoformat() not in certs


@pytest.mark.asyncio
async def test_focus_never_claims_ai_prioritizes(client_with_auth_a):
    http_client, user, client, db = client_with_auth_a
    db.add(DeadlineItem(tenant_id=user.tenant_id, client_id=client.id, title="DAS",
                        due_date=date.today()))
    await db.commit()
    body = http_client.get("/api/v1/focus").text.lower()
    assert "ia prioriza" not in body
    assert "inteligência artificial" not in body


@pytest.mark.asyncio
async def test_first_steps_marks_only_what_exists(client_with_auth_a):
    http_client, user, client, db = client_with_auth_a

    response = http_client.get("/api/v1/focus/first-steps")
    assert response.status_code == status.HTTP_200_OK
    steps = {s["id"]: s for s in response.json()["steps"]}
    assert list(steps) == ["clients", "certificate", "registry", "portal"]

    # O fixture já tem 1 cliente ativo, sem CNAE nem município.
    assert steps["clients"]["done"] is True
    assert steps["certificate"]["done"] is False
    assert steps["registry"]["done"] is False
    assert steps["portal"]["done"] is False
    for step in steps.values():
        assert step["href"].startswith("/")
        assert step["label"]

    client.cnae = "6920601"
    client.municipio_ibge = "3509007"
    db.add(client)
    await db.commit()
    steps = {s["id"]: s for s in http_client.get("/api/v1/focus/first-steps").json()["steps"]}
    assert steps["registry"]["done"] is True


@pytest.mark.asyncio
async def test_first_steps_is_isolated_by_office(client_with_auth_a, client_with_auth_b):
    # O escritório B não enxerga o cliente do escritório A.
    http_b, _user_b, client_b_obj, db = client_with_auth_b
    await db.delete(client_b_obj)
    await db.commit()
    steps = {s["id"]: s for s in http_b.get("/api/v1/focus/first-steps").json()["steps"]}
    assert steps["clients"]["done"] is False


# ---------------------------------------------------------------------------
# PRI-01: pontuação por regras (prazo, multa estimada, risco do cliente),
# com os motivos em cada item. Nenhuma IA decide a ordem.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_focus_items_carry_score_and_reasons(client_with_auth_a):
    http_client, user, client, db = client_with_auth_a
    db.add(DeadlineItem(tenant_id=user.tenant_id, client_id=client.id, title="DCTFWeb 11/2026",
                        due_date=date.today() + timedelta(days=3)))
    await db.commit()

    items = http_client.get("/api/v1/focus").json()["items"]
    item = next(i for i in items if i["title"].startswith("DCTFWeb"))
    assert 0 <= item["score"] <= 100
    factors = {r["factor"]: r for r in item["score_reasons"]}
    assert set(factors) == {"deadline", "fine", "client"}
    assert item["score"] == sum(r["points"] for r in item["score_reasons"])
    assert factors["deadline"]["label"] == "Vence em 3 dias"
    assert "8.212" in factors["fine"]["legal_basis"]
    for i in items:
        assert "_meta" not in i


@pytest.mark.asyncio
async def test_focus_bigger_fine_goes_first_with_same_deadline(client_with_auth_a):
    http_client, user, client, db = client_with_auth_a
    due = date.today() + timedelta(days=4)
    db.add_all(
        [
            DeadlineItem(tenant_id=user.tenant_id, client_id=client.id, title="Conferir extrato",
                         due_date=due),
            DeadlineItem(tenant_id=user.tenant_id, client_id=client.id, title="Entrega da ECD",
                         due_date=due),
        ]
    )
    await db.commit()
    week = [i for i in http_client.get("/api/v1/focus").json()["items"] if i["group"] == "week"]
    titles = [i["title"] for i in week]
    assert titles.index("Entrega da ECD") < titles.index("Conferir extrato")


@pytest.mark.asyncio
async def test_focus_includes_open_obligation_instances(client_with_auth_a):
    from app.models.obligation import ObligationInstance, ObligationRule

    http_client, user, client, db = client_with_auth_a
    today = date.today()
    rule = ObligationRule(code="PGDAS-D", name="PGDAS-D", jurisdiction="federal", recurrence="monthly")
    db.add(rule)
    await db.flush()
    db.add_all(
        [
            ObligationInstance(tenant_id=user.tenant_id, client_id=client.id, rule_id=rule.id,
                               competence_month=today.replace(day=1), due_date=today - timedelta(days=1),
                               status="pending"),
            ObligationInstance(tenant_id=user.tenant_id, client_id=client.id, rule_id=rule.id,
                               competence_month=(today.replace(day=1) - timedelta(days=1)).replace(day=1),
                               due_date=today - timedelta(days=2), status="delivered"),
        ]
    )
    await db.commit()

    items = http_client.get("/api/v1/focus").json()["items"]
    obligations = [i for i in items if i["id"].startswith("obligation-")]
    assert len(obligations) == 1  # a entregue não aparece
    item = obligations[0]
    assert item["group"] == "critical"
    assert "em atraso" in item["title"]
    fine = next(r for r in item["score_reasons"] if r["factor"] == "fine")
    assert "R$ 50,00" in fine["label"]


@pytest.mark.asyncio
async def test_focus_score_rules_are_public_to_the_office(client_with_auth_a):
    http_client, *_ = client_with_auth_a
    response = http_client.get("/api/v1/focus/score-rules")
    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    assert body["max_score"] == 100
    codes = {r["code"] for r in body["fine"]["table"]}
    assert {"DCTFWEB", "PGDAS-D", "DEFIS", "SPED_CONTABIL"} <= codes
    assert all(r["legal_basis"] for r in body["fine"]["table"])
    assert "ia prioriza" not in response.text.lower()


@pytest.mark.asyncio
async def test_focus_score_rules_require_auth(client):
    response = client.get(
        "/api/v1/focus/score-rules",
        headers={"X-Tenant-ID": "9df4b224-c8dc-4cdf-9bb6-40af6d206e62"},
    )
    assert response.status_code in (401, 403)


@pytest.mark.asyncio
async def test_focus_client_risk_does_not_leak_between_offices(client_with_auth_a, client_with_auth_b):
    http_a, user_a, client_a, db = client_with_auth_a
    http_b, user_b, client_b, _ = client_with_auth_b
    today = date.today()
    # Escritório A tem muitos atrasos; o item do escritório B não pode herdar esse risco.
    db.add_all(
        [DeadlineItem(tenant_id=user_a.tenant_id, client_id=client_a.id, title=f"Atraso {n}",
                      due_date=today - timedelta(days=n + 1)) for n in range(3)]
        + [DeadlineItem(tenant_id=user_b.tenant_id, client_id=client_b.id, title="Tarefa B",
                        due_date=today + timedelta(days=2))]
    )
    await db.commit()
    items_b = http_b.get("/api/v1/focus").json()["items"]
    assert all(not i["title"].startswith("Atraso") for i in items_b)
    tarefa = next(i for i in items_b if i["title"] == "Tarefa B")
    client_reason = next(r for r in tarefa["score_reasons"] if r["factor"] == "client")
    assert client_reason["points"] == 0
