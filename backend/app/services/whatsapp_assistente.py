"""Assistente automático no WhatsApp, limitado ao atendimento do escritório (WPP-03).

Desde 15/01/2026 os termos da WhatsApp Business Solution proíbem assistente
de IA de uso geral na plataforma: a IA só pode servir de apoio ao negócio de
quem usa o número. Aqui isso vira três travas, nesta ordem:

1. Desligado por padrão (WHATSAPP_ASSISTENTE_ATIVO). Sem a flag, nenhuma
   resposta automática sai.
2. Filtro de escopo ANTES de chamar a IA: só passa pergunta sobre o atendimento
   contábil do escritório (documentos, guias, prazos, honorários, declarações,
   certidões...). Pedido de uso geral (poema, tradução, código, receita,
   notícia, "me conta uma piada") recebe uma resposta fixa, sem IA, dizendo
   que o canal é só do escritório.
3. Prompt fechado: a IA se apresenta como assistente do escritório, não
   calcula imposto nem dá parecer, não tem acesso a dados do cliente e passa
   para a equipe tudo que fuja do roteiro. Resposta curta (até 300 tokens).

O texto vai para a OpenAI com CPF e CNPJ mascarados (ai_fiscal._call_openai).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

MENSAGEM_FORA_DO_ESCOPO = (
    "Este WhatsApp é o atendimento do escritório de contabilidade e responde só "
    "assuntos da sua empresa com o escritório: documentos, guias, prazos, "
    "declarações e honorários. Para outros assuntos, não conseguimos ajudar por aqui."
)
MENSAGEM_SAUDACAO = (
    "Olá! Aqui é o assistente automático do escritório de contabilidade. "
    "Posso ajudar com documentos, guias, prazos, declarações e honorários. "
    "Se preferir, alguém da equipe responde em seguida."
)
MENSAGEM_ENCAMINHADA = (
    "Recebemos sua mensagem e a equipe do escritório vai responder em breve."
)

MAX_TOKENS = 300

PROMPT_ATENDIMENTO = """Você é o assistente automático do atendimento de um escritório de contabilidade, no WhatsApp do próprio escritório.
Fale sempre em português do Brasil, em no máximo 3 frases curtas, com cordialidade.

Você SÓ trata da relação do cliente com o escritório:
- quais documentos enviar e como enviar por aqui;
- guias e impostos a pagar (DAS, DARF, FGTS, INSS), em termos gerais, e onde encontrá-las;
- prazos e vencimentos em geral; declarações e obrigações acessórias;
- honorários, contrato, certidões, abertura e alteração de empresa;
- encaminhar o pedido para a equipe.

Regras:
- Você não tem acesso aos dados do cliente. Não invente valores, datas, situação de processo nem número de documento: diga que a equipe confere e responde.
- Não calcule imposto, não dê parecer tributário nem jurídico: diga que o contador responsável vai orientar.
- Qualquer pedido fora desse atendimento (conversa geral, textos, traduções, código, receitas, notícias, opiniões, outros assuntos) recebe só: "Este canal é só para o atendimento do escritório."
- Nunca diga que é o ChatGPT nem um assistente de uso geral; você é o assistente do escritório.
- CPF e CNPJ chegam mascarados de propósito (LGPD); não peça o número completo."""

# Assunto do atendimento contábil (radicais, sem acento, em minúsculas).
_ESCOPO = (
    "document", "comprovante", "nota", "nf", "nfe", "nfs", "nfse", "cupom", "recibo",
    "extrato", "guia", "o das", "do das", "meu das", "pagar das", "darf", "gps", "fgts", "inss", "imposto", "tribut",
    "boleto", "pagar", "pagamento", "pago", "vencim", "vence", "prazo", "atras", "multa",
    "declara", "irpf", "imposto de renda", "dirpf", "defis", "dasn", "dctf", "sped", "efd",
    "esocial", "reinf", "folha", "holerite", "salario", "ferias", "rescis", "admiss",
    "demiss", "funcionari", "empregad", "pro-labore", "prolabore", "pro labore",
    "honorari", "mensalidade", "contrato", "certid", "cnd", "alvara", "cnpj", "cpf",
    "mei", "simples", "lucro presumido", "lucro real", "faturamento", "balanc", "dre",
    "contab", "contador", "escritorio", "abertura", "abrir empresa", "alteracao",
    "baixa", "encerr", "socio", "parcelamento", "receita federal", "sefaz",
    "prefeitura", "iss", "icms", "inscri", "envi", "mandei", "anexo", "arquivo",
    "planilha", "pdf", "xml", "procurac", "certificado digital", "ecac", "e-cac",
)
# Uso geral: mesmo com palavra do escopo, estes pedidos não vão para a IA.
# Siglas curtas: só a palavra inteira conta ("nf" não pega "nfinito").
_SO_PALAVRA_INTEIRA = {
    "nf", "nfe", "nfs", "gps", "inss", "mei", "cnd", "dre", "iss", "cpf", "cnpj",
    "dctf", "sped", "efd", "pdf", "xml", "pago", "das", "defis", "dasn", "irpf",
}
_USO_GERAL = (
    "poema", "poesia", "piada", "historia para", "conto", "redacao", "letra de musica",
    "traduz", "traduc", "receita de", "codigo", "programar", "python", "javascript",
    "sql ", "futebol", "jogo de", "horoscopo", "signo", "filme", "serie", "noticia",
    "chatgpt", "inteligencia artificial", "quem e voce", "conte uma", "me conta uma",
    "escreva um", "escreve um", "faca um texto", "resuma este", "resuma o texto",
)
_SAUDACOES = {
    "oi", "ola", "bom dia", "boa tarde", "boa noite", "tudo bem", "opa", "e ai",
    "oi tudo bem", "ola tudo bem", "obrigado", "obrigada", "valeu",
}


def ativo() -> bool:
    from app.core.config import settings

    return bool(settings.WHATSAPP_ASSISTENTE_ATIVO and settings.OPENAI_API_KEY)


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", sem_acento.lower()).strip()


def classificar(texto: str) -> str:
    """"saudacao", "escopo" ou "fora". Decide sem IA, antes de qualquer chamada."""
    t = _normalizar(texto)
    if not t:
        return "fora"
    if re.sub(r"[^a-z ]", "", t).strip() in _SAUDACOES:
        return "saudacao"
    if any(p in t for p in _USO_GERAL):
        return "fora"
    palavras = set(re.findall(r"[a-z0-9-]+", t))
    for termo in _ESCOPO:
        if " " in termo or "-" in termo:
            if termo in t:
                return "escopo"
        elif termo in _SO_PALAVRA_INTEIRA:
            if termo in palavras:
                return "escopo"
        elif any(p.startswith(termo) for p in palavras):
            return "escopo"
    return "fora"


async def responder(texto: str, *, cliente_vinculado: bool = False) -> Optional[str]:
    """Resposta automática para `texto`, ou None quando o assistente está desligado."""
    if not ativo():
        return None
    tipo = classificar(texto)
    if tipo == "saudacao":
        return MENSAGEM_SAUDACAO
    if tipo == "fora":
        return MENSAGEM_FORA_DO_ESCOPO

    from app.services.ai_fiscal import _call_openai

    contexto = (
        "O número já está ligado a um cliente do escritório."
        if cliente_vinculado
        else "O número ainda não está ligado a nenhum cliente do escritório."
    )
    conteudo, _tokens = await _call_openai(
        [
            {"role": "system", "content": PROMPT_ATENDIMENTO},
            {"role": "system", "content": contexto},
            {"role": "user", "content": texto[:1000]},
        ],
        MAX_TOKENS,
    )
    return (conteudo or "").strip() or MENSAGEM_ENCAMINHADA
