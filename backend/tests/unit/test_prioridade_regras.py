"""PRI-01: pontuação por regras, auditável e sem IA."""

from datetime import date, timedelta
from decimal import Decimal

from app.domain.obligations.prioridade import (
    PONTOS_CLIENTE_MAX,
    PONTOS_MULTA_MAX,
    PONTOS_PRAZO_MAX,
    TABELA_MULTAS,
    codigo_pelo_titulo,
    pontuar,
    regra_por_codigo,
    regras_publicas,
)

HOJE = date(2026, 12, 14)


def _motivo(resultado, fator):
    return next(m for m in resultado["score_reasons"] if m["factor"] == fator)


def test_toda_regra_da_tabela_tem_base_legal():
    for regra in TABELA_MULTAS.values():
        assert regra.base_legal.strip()
        assert regra.regra.strip()


def test_codigo_pelo_titulo_respeita_a_ordem_dos_padroes():
    assert codigo_pelo_titulo("DCTFWeb 11/2026") == "DCTFWEB"
    assert codigo_pelo_titulo("DCTF Web") == "DCTFWEB"
    assert codigo_pelo_titulo("DCTF mensal") == "DCTF"
    assert codigo_pelo_titulo("PGDAS-D novembro") == "PGDAS-D"
    assert codigo_pelo_titulo("DASN-SIMEI 2026") == "DASN_SIMEI"
    assert codigo_pelo_titulo("DAS Simples") == "DAS"
    assert codigo_pelo_titulo("EFD-Reinf") == "EFD-REINF"
    assert codigo_pelo_titulo("Entrega da ECD") == "SPED_CONTABIL"
    assert codigo_pelo_titulo("Reunião com cliente") is None
    assert codigo_pelo_titulo("Dashboard") is None  # "das" só como palavra inteira


def test_apelidos_de_codigo():
    assert regra_por_codigo("EFD_REINF").codigo == "EFD-REINF"
    assert regra_por_codigo("ecd").codigo == "SPED_CONTABIL"
    assert regra_por_codigo("XYZ") is None


def test_prazo_mais_perto_vale_mais():
    atrasado = pontuar(prazo=HOJE - timedelta(days=3), hoje=HOJE)
    hoje = pontuar(prazo=HOJE, hoje=HOJE)
    tres = pontuar(prazo=HOJE + timedelta(days=3), hoje=HOJE)
    sete = pontuar(prazo=HOJE + timedelta(days=7), hoje=HOJE)
    sem = pontuar(prazo=None, hoje=HOJE)
    assert atrasado["score"] == PONTOS_PRAZO_MAX
    assert atrasado["score"] > hoje["score"] > tres["score"] > sete["score"] > sem["score"] == 0
    assert _motivo(atrasado, "deadline")["label"] == "Em atraso há 3 dias"
    assert _motivo(hoje, "deadline")["label"] == "Vence hoje"


def test_multa_maior_sobe_o_item_com_o_mesmo_prazo():
    prazo = HOJE + timedelta(days=5)
    ecd = pontuar(prazo=prazo, hoje=HOJE, codigo="SPED_CONTABIL")
    dctfweb = pontuar(prazo=prazo, hoje=HOJE, codigo="DCTFWEB")
    pgdas = pontuar(prazo=prazo, hoje=HOJE, codigo="PGDAS-D")
    livre = pontuar(prazo=prazo, hoje=HOJE, codigo=None)
    assert ecd["score"] > dctfweb["score"] > pgdas["score"] > livre["score"]
    motivo = _motivo(dctfweb, "fine")
    assert "R$ 200,00" in motivo["label"]
    assert "8.212" in motivo["legal_basis"]


def test_guia_com_valor_usa_multa_de_mora():
    atrasada = pontuar(prazo=HOJE - timedelta(days=10), hoje=HOJE, codigo="DAS", valor=Decimal("10000"))
    motivo = _motivo(atrasada, "fine")
    # 10 dias x 0,33% = 3,3% de R$ 10.000 = R$ 330,00
    assert "R$ 330,00" in motivo["label"]
    assert "9.430" in motivo["legal_basis"]

    no_prazo = pontuar(prazo=HOJE + timedelta(days=2), hoje=HOJE, codigo="DARF", valor=Decimal("1000"))
    assert "pode chegar a R$ 200,00" in _motivo(no_prazo, "fine")["label"]

    # Mora limitada a 20%
    muito = pontuar(prazo=HOJE - timedelta(days=400), hoje=HOJE, codigo="DAS", valor=Decimal("1000"))
    assert "R$ 200,00" in _motivo(muito, "fine")["label"]


def test_iss_nao_usa_a_mora_federal():
    iss = pontuar(prazo=HOJE, hoje=HOJE, codigo="ISS", valor=Decimal("1000"))
    motivo = _motivo(iss, "fine")
    assert "9.430" not in (motivo.get("legal_basis") or "")
    assert "município" in motivo["label"]


def test_cliente_com_atrasos_sobe_e_tem_teto():
    prazo = HOJE + timedelta(days=2)
    limpo = pontuar(prazo=prazo, hoje=HOJE)
    um = pontuar(prazo=prazo, hoje=HOJE, atrasos_do_cliente=1)
    muitos = pontuar(prazo=prazo, hoje=HOJE, atrasos_do_cliente=9)
    assert um["score"] > limpo["score"]
    assert _motivo(muitos, "client")["points"] == PONTOS_CLIENTE_MAX
    assert _motivo(um, "client")["label"] == "Cliente com 1 outro item em atraso"


def test_pontuacao_nunca_passa_de_100_e_soma_os_motivos():
    r = pontuar(
        prazo=HOJE - timedelta(days=90), hoje=HOJE, codigo="DAS", valor=Decimal("100000"),
        atrasos_do_cliente=5,
    )
    assert r["score"] == PONTOS_PRAZO_MAX + PONTOS_MULTA_MAX + PONTOS_CLIENTE_MAX == 100
    assert r["score"] == sum(m["points"] for m in r["score_reasons"])


def test_mensagem_fiscal_usa_a_gravidade():
    critica = pontuar(prazo=None, hoje=HOJE, gravidade_mensagem="critical")
    media = pontuar(prazo=None, hoje=HOJE, gravidade_mensagem="medium")
    assert critica["score"] > media["score"]
    assert "crítica" in _motivo(critica, "fine")["label"]


def test_regras_publicas_expoem_a_tabela_inteira():
    regras = regras_publicas()
    assert regras["max_score"] == 100
    assert {r["code"] for r in regras["fine"]["table"]} == set(TABELA_MULTAS)
    for r in regras["fine"]["table"]:
        assert r["legal_basis"]
