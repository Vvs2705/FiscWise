"""Prioridade por regras (PRI-01): pontuação fixa, auditável e sem IA.

Cada item do Foco de hoje recebe de 0 a 100 pontos, somando três fatores:

* Prazo (até 50): quanto mais perto do vencimento, mais pontos; em atraso
  vale o máximo.
* Multa (até 30): a multa estimada pela tabela ``TABELA_MULTAS`` (base legal
  oficial de cada tipo de obrigação). Guia com valor usa a multa de mora
  sobre o próprio valor. Mensagem fiscal usa a gravidade da mensagem.
* Cliente (até 20): quantos outros itens do mesmo cliente já estão em atraso.

A ordem sai só dessa soma. Cada ponto vem com o motivo em texto, para o
contador ver por que o item está no topo. Nenhuma IA decide a ordem.

As multas são estimativas para ordenar a lista, não cálculo de débito: a
Receita aplica reduções (metade antes de procedimento de ofício, por exemplo)
e o valor final depende do que foi declarado.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Tabela de multas por tipo de obrigação (fonte oficial em cada linha)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RegraMulta:
    codigo: str
    nome: str
    # Multa mínima por atraso, em reais. None quando não há mínimo fixo na lei
    # federal (a multa depende de valor declarado ou de lei estadual/municipal).
    minimo: Optional[Decimal]
    regra: str
    base_legal: str


# Multa de mora de pagamento em atraso (guias e DAS).
MORA_DIA = Decimal("0.0033")
MORA_TETO = Decimal("0.20")
BASE_MORA = (
    "Lei 9.430/1996, art. 61 (0,33% ao dia, limitada a 20%); "
    "no Simples Nacional, por remissão da LC 123/2006, art. 35"
)

TABELA_MULTAS: Dict[str, RegraMulta] = {
    regra.codigo: regra
    for regra in (
        RegraMulta(
            "DAS",
            "DAS do Simples Nacional (pagamento)",
            None,
            "Multa de mora de 0,33% ao dia sobre o valor, limitada a 20%, mais Selic",
            BASE_MORA,
        ),
        RegraMulta(
            "PGDAS-D",
            "PGDAS-D (declaração mensal do Simples)",
            Decimal("50"),
            "2% ao mês-calendário ou fração sobre os tributos declarados; mínimo de R$ 50 por mês de referência",
            "LC 123/2006, art. 38-A; Resolução CGSN 183/2025 (multa a partir do dia seguinte ao prazo desde 01/2026)",
        ),
        RegraMulta(
            "DEFIS",
            "DEFIS (declaração anual do Simples)",
            Decimal("200"),
            "2% ao mês-calendário ou fração sobre os tributos informados, mesmo pagos; mínimo de R$ 200",
            "LC 123/2006, art. 38, § 3º; Resolução CGSN 183/2025",
        ),
        RegraMulta(
            "DASN_SIMEI",
            "DASN-SIMEI (declaração anual do MEI)",
            Decimal("50"),
            "2% ao mês-calendário ou fração sobre os tributos declarados, limitada a 20%; mínimo de R$ 50",
            "LC 123/2006, art. 38-A",
        ),
        RegraMulta(
            "DCTFWEB",
            "DCTFWeb",
            Decimal("200"),
            "2% ao mês-calendário ou fração sobre as contribuições, limitada a 20%; "
            "mínimo de R$ 200 sem fato gerador e R$ 500 nos demais casos",
            "Lei 8.212/1991, art. 32-A, II e § 3º",
        ),
        RegraMulta(
            "EFD-REINF",
            "EFD-Reinf",
            Decimal("200"),
            "2% ao mês-calendário ou fração sobre os tributos informados, limitada a 20%; "
            "mínimo de R$ 200 sem movimento e R$ 500 nos demais casos",
            "Lei 8.212/1991, art. 32-A, aplicado pela IN RFB 2.043/2021",
        ),
        RegraMulta(
            "DCTF",
            "DCTF",
            Decimal("200"),
            "2% ao mês-calendário ou fração sobre os tributos informados, limitada a 20%; "
            "mínimo de R$ 200 para inativa e R$ 500 nos demais casos",
            "Lei 10.426/2002, art. 7º",
        ),
        RegraMulta(
            "DIRF",
            "DIRF (anos anteriores a 2025)",
            Decimal("200"),
            "2% ao mês-calendário ou fração sobre o imposto informado, limitada a 20%; "
            "mínimo de R$ 200 para inativa e R$ 500 nos demais casos",
            "Lei 10.426/2002, art. 7º",
        ),
        RegraMulta(
            "SPED_CONTABIL",
            "ECD (SPED Contábil)",
            Decimal("500"),
            "R$ 500 por mês-calendário ou fração no lucro presumido; R$ 1.500 no lucro real",
            "MP 2.158-35/2001, art. 57, I (redação da Lei 12.766/2012); Parecer Normativo RFB 3/2013",
        ),
        RegraMulta(
            "ISS_MENSAL",
            "ISS mensal",
            None,
            "Multa definida pela lei de cada município",
            "Lei municipal do domicílio do prestador",
        ),
        RegraMulta(
            "SPED_FISCAL",
            "EFD ICMS/IPI",
            None,
            "Multa definida pela lei de cada estado (ICMS)",
            "Lei estadual do ICMS",
        ),
    )
}

# Apelidos de código usados nas regras e nos títulos livres das tarefas.
_APELIDOS = {
    "EFD_REINF": "EFD-REINF",
    "PGDAS": "PGDAS-D",
    "PGDASD": "PGDAS-D",
    "DASN": "DASN_SIMEI",
    "DASN-SIMEI": "DASN_SIMEI",
    "ECD": "SPED_CONTABIL",
    "ISS": "ISS_MENSAL",
}

# Palavras no título → código. A ordem importa: PGDAS antes de DAS, DCTFWeb
# antes de DCTF, DASN antes de DAS.
_PADROES_TITULO = [
    (re.compile(r"\bpgdas"), "PGDAS-D"),
    (re.compile(r"\bdasn"), "DASN_SIMEI"),
    (re.compile(r"\bdefis\b"), "DEFIS"),
    (re.compile(r"\bdctf\s*-?\s*web"), "DCTFWEB"),
    (re.compile(r"\bdctf\b"), "DCTF"),
    (re.compile(r"\breinf\b"), "EFD-REINF"),
    (re.compile(r"\b(ecd|sped cont[aá]bil)\b"), "SPED_CONTABIL"),
    (re.compile(r"\bdirf\b"), "DIRF"),
    (re.compile(r"\bdas\b"), "DAS"),
    (re.compile(r"\biss\b"), "ISS_MENSAL"),
]


def regra_por_codigo(codigo: Optional[str]) -> Optional[RegraMulta]:
    if not codigo:
        return None
    chave = codigo.strip().upper().replace(" ", "_")
    chave = _APELIDOS.get(chave, chave)
    return TABELA_MULTAS.get(chave)


def codigo_pelo_titulo(titulo: Optional[str]) -> Optional[str]:
    """Reconhece o tipo de obrigação em títulos livres ("DCTFWeb 11/2026")."""
    texto = (titulo or "").casefold()
    for padrao, codigo in _PADROES_TITULO:
        if padrao.search(texto):
            return codigo
    return None


# ---------------------------------------------------------------------------
# Pontuação
# ---------------------------------------------------------------------------

PONTOS_PRAZO_MAX = 50
PONTOS_MULTA_MAX = 30
PONTOS_CLIENTE_MAX = 20
PONTOS_POR_ATRASO_DO_CLIENTE = 10

# (dias até o prazo no máximo, pontos). Atraso (dias < 0) vale o máximo.
_FAIXAS_PRAZO = [(0, 40), (3, 30), (7, 20), (15, 12), (30, 6)]

# (multa estimada mínima em reais, pontos)
_FAIXAS_MULTA = [(Decimal("1500"), 30), (Decimal("500"), 25), (Decimal("200"), 18), (Decimal("50"), 10)]
PONTOS_MULTA_SEM_VALOR = 5  # há multa, mas o valor depende de base que o sistema não tem

_GRAVIDADE_MENSAGEM = {"critical": 25, "high": 18, "medium": 10}
_NOME_GRAVIDADE = {"critical": "crítica", "high": "alta", "medium": "média"}


def _brl(valor: Decimal) -> str:
    inteiro = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {inteiro}"


def pontos_prazo(prazo: Optional[date], hoje: date) -> tuple[int, str]:
    if prazo is None:
        return 0, "Sem prazo definido"
    dias = (prazo - hoje).days
    if dias < 0:
        atraso = -dias
        return PONTOS_PRAZO_MAX, f"Em atraso há {atraso} dia{'s' if atraso != 1 else ''}"
    for limite, pontos in _FAIXAS_PRAZO:
        if dias <= limite:
            if dias == 0:
                return pontos, "Vence hoje"
            return pontos, f"Vence em {dias} dia{'s' if dias != 1 else ''}"
    return 0, f"Vence em {dias} dias"


def _pontos_por_valor(valor: Decimal) -> int:
    for minimo, pontos in _FAIXAS_MULTA:
        if valor >= minimo:
            return pontos
    return PONTOS_MULTA_SEM_VALOR if valor > 0 else 0


def multa_de_mora(valor: Decimal, prazo: date, hoje: date) -> tuple[Decimal, bool]:
    """(multa, já em atraso). Sem atraso, devolve o teto de 20% que pode chegar."""
    dias = (hoje - prazo).days
    if dias > 0:
        taxa = min(MORA_DIA * dias, MORA_TETO)
        return (valor * taxa).quantize(Decimal("0.01")), True
    return (valor * MORA_TETO).quantize(Decimal("0.01")), False


def pontos_multa(
    *,
    codigo: Optional[str],
    valor: Optional[Decimal] = None,
    prazo: Optional[date] = None,
    hoje: date,
    gravidade_mensagem: Optional[str] = None,
) -> tuple[int, str, Optional[str]]:
    """(pontos, motivo, base legal)."""
    if gravidade_mensagem:
        pontos = _GRAVIDADE_MENSAGEM.get(gravidade_mensagem, 0)
        nome = _NOME_GRAVIDADE.get(gravidade_mensagem, gravidade_mensagem)
        return pontos, f"Mensagem fiscal de gravidade {nome}", None

    regra = regra_por_codigo(codigo)
    if valor is not None and valor > 0 and prazo is not None and (regra is None or regra.codigo == "DAS"):
        multa, em_atraso = multa_de_mora(Decimal(valor), prazo, hoje)
        if em_atraso:
            motivo = f"Multa de mora estimada em {_brl(multa)} até hoje (0,33% ao dia, teto de 20%)"
        else:
            motivo = f"Multa de mora pode chegar a {_brl(multa)} (20% de {_brl(Decimal(valor))})"
        return min(_pontos_por_valor(multa), PONTOS_MULTA_MAX), motivo, BASE_MORA

    if regra is None:
        return 0, "Sem multa estimada para este tipo de item", None
    if regra.minimo is None:
        return PONTOS_MULTA_SEM_VALOR, f"{regra.nome}: {regra.regra.lower()}", regra.base_legal
    return (
        _pontos_por_valor(regra.minimo),
        f"{regra.nome}: multa mínima de {_brl(regra.minimo)} se atrasar",
        regra.base_legal,
    )


def pontos_cliente(atrasos_do_cliente: int) -> tuple[int, str]:
    if atrasos_do_cliente <= 0:
        return 0, "Cliente sem outros itens em atraso"
    pontos = min(atrasos_do_cliente * PONTOS_POR_ATRASO_DO_CLIENTE, PONTOS_CLIENTE_MAX)
    return (
        pontos,
        f"Cliente com {atrasos_do_cliente} outro{'s' if atrasos_do_cliente != 1 else ''} "
        f"item{'ns' if atrasos_do_cliente != 1 else ''} em atraso",
    )


def pontuar(
    *,
    prazo: Optional[date],
    hoje: date,
    codigo: Optional[str] = None,
    valor: Optional[Decimal] = None,
    gravidade_mensagem: Optional[str] = None,
    atrasos_do_cliente: int = 0,
) -> Dict[str, Any]:
    """Pontuação de um item, com os motivos de cada fator."""
    p_prazo, m_prazo = pontos_prazo(prazo, hoje)
    p_multa, m_multa, base = pontos_multa(
        codigo=codigo, valor=valor, prazo=prazo, hoje=hoje, gravidade_mensagem=gravidade_mensagem
    )
    p_cliente, m_cliente = pontos_cliente(atrasos_do_cliente)
    motivos: List[Dict[str, Any]] = [
        {"factor": "deadline", "points": p_prazo, "max": PONTOS_PRAZO_MAX, "label": m_prazo},
        {"factor": "fine", "points": p_multa, "max": PONTOS_MULTA_MAX, "label": m_multa,
         **({"legal_basis": base} if base else {})},
        {"factor": "client", "points": p_cliente, "max": PONTOS_CLIENTE_MAX, "label": m_cliente},
    ]
    return {"score": p_prazo + p_multa + p_cliente, "score_reasons": motivos}


def regras_publicas() -> Dict[str, Any]:
    """Tudo que entra na conta, para a tela "Como a prioridade é calculada"."""
    return {
        "max_score": PONTOS_PRAZO_MAX + PONTOS_MULTA_MAX + PONTOS_CLIENTE_MAX,
        "deadline": {
            "max": PONTOS_PRAZO_MAX,
            "overdue": PONTOS_PRAZO_MAX,
            "bands": [{"up_to_days": dias, "points": pontos} for dias, pontos in _FAIXAS_PRAZO],
        },
        "fine": {
            "max": PONTOS_MULTA_MAX,
            "bands": [{"from_brl": str(minimo), "points": pontos} for minimo, pontos in _FAIXAS_MULTA],
            "without_amount": PONTOS_MULTA_SEM_VALOR,
            "late_payment": {"rule": "0,33% ao dia, limitada a 20%", "legal_basis": BASE_MORA},
            "mailbox_severity": _GRAVIDADE_MENSAGEM,
            "table": [
                {
                    "code": r.codigo,
                    "name": r.nome,
                    "minimum_brl": str(r.minimo) if r.minimo is not None else None,
                    "rule": r.regra,
                    "legal_basis": r.base_legal,
                }
                for r in TABELA_MULTAS.values()
            ],
        },
        "client": {
            "max": PONTOS_CLIENTE_MAX,
            "per_overdue_item": PONTOS_POR_ATRASO_DO_CLIENTE,
        },
        "tie_break": ["deadline", "client"],
        "note": (
            "Estimativa para ordenar a lista, não cálculo de débito. "
            "A ordem é regra fixa; nenhuma IA decide."
        ),
    }
