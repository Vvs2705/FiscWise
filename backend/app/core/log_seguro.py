"""Máscaras para dados pessoais em log (SEG-03).

Log não é lugar de e-mail, telefone, CPF ou CNPJ inteiros: quem lê o log
(Cloud Logging, Sentry, suporte) não precisa deles para depurar. Sempre que
houver um id (usuário, cliente, escritório), registre o id; quando o dado é a
única referência (ex.: destinatário de um e-mail), use estas máscaras.

    mask_email("joao.silva@exemplo.com")  -> "j***@exemplo.com"
    mask_phone("+55 11 98765-4321")       -> "***4321"
    mask_documento("11.222.333/0001-81")  -> "***0181"
    mask_emails_no_texto("erro: a@b.com")  -> "erro: a***@b.com"
"""

from __future__ import annotations

import re

_NAO_DIGITO = re.compile(r"\D")
_EMAIL_NO_TEXTO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def mask_email(email: str | None) -> str:
    """Primeira letra do usuário + domínio. Vazio ou inválido vira "***"."""
    if not email:
        return "***"
    texto = str(email).strip()
    usuario, arroba, dominio = texto.rpartition("@")
    if not arroba or not usuario or not dominio:
        return "***"
    return f"{usuario[0]}***@{dominio.lower()}"


def _ultimos_digitos(valor: str | None, quantos: int) -> str:
    digitos = _NAO_DIGITO.sub("", str(valor or ""))
    if len(digitos) <= quantos:
        return "***"
    return "***" + digitos[-quantos:]


def mask_phone(phone: str | None) -> str:
    """Só os 4 últimos dígitos do telefone."""
    return _ultimos_digitos(phone, 4)


def mask_documento(documento: str | None) -> str:
    """Só os 4 últimos dígitos do CPF ou CNPJ."""
    return _ultimos_digitos(documento, 4)


def mask_emails_no_texto(texto: str | None) -> str:
    """Mascara todo e-mail dentro de um texto livre (ex.: resposta de um provedor)."""
    return _EMAIL_NO_TEXTO.sub(lambda m: mask_email(m.group(0)), str(texto or ""))
