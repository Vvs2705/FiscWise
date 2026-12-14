"""Credenciais do SERPRO Integra Contador por escritório (ECAC-02).

Cada escritório contrata o próprio Integra Contador (decisão D-15) e cadastra
aqui a Consumer Key, o Consumer Secret e qual e-CNPJ do cofre A1 usar no TLS
mútuo. Chave e segredo são cifrados como o cofre A1 (mesma chave
CERT_ENCRYPTION_KEY, sem rotação; dados associados por escritório e linha).

`carregar_config` monta a configuração usada pelo e-CAC (SITFIS) e pela Caixa
Postal, na ordem:
1. SERPRO_AMBIENTE=trial (só fora de produção): ambiente de demonstração;
2. credenciais do escritório (produção);
3. credenciais globais legadas SERPRO_* do ambiente (compatibilidade);
4. nada → None (a API responde 503 com o que falta configurar).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.integration_mode import is_production_like
from app.core.validators import validate_cnpj
from app.domain.certificados import cofre
from app.domain.certificados.models import ESCOPO_ESCRITORIO, CertificadoA1
from app.domain.ecac.integrations.serpro_cliente import (
    AMBIENTE_PRODUCAO,
    AMBIENTE_TRIAL,
    PRODUCAO_AUTH_URL,
    PRODUCAO_BASE_URL,
    SerproConfig,
    config_trial,
    somente_digitos,
)
from app.domain.ecac.models import SerproCredencial

CAMPO_KEY = "serpro_consumer_key"
CAMPO_SECRET = "serpro_consumer_secret"

SEM_CREDENCIAIS = (
    "Integração com o SERPRO não configurada. O responsável pelo escritório cadastra "
    "a Consumer Key, o Consumer Secret e o certificado em Configurações."
)
TRIAL_EM_PRODUCAO = "O ambiente de demonstração do SERPRO não pode ser usado em produção."


COFRE_INDISPONIVEL = "O cofre de certificados não está disponível neste ambiente. Tente mais tarde."
CERTIFICADO_INDISPONIVEL = (
    "O certificado do escritório escolhido para o SERPRO não pode ser usado (vencido, "
    "bloqueado ou apagado). Escolha outro em Configurações."
)


class _ErroComMensagem(Exception):
    """Erro cuja mensagem foi escrita para a pessoa (português, sem dado interno)."""

    def __init__(self, mensagem: str):
        super().__init__(mensagem)
        self.mensagem = mensagem


class ErroCredencial(_ErroComMensagem, ValueError):
    """Dado inválido no cadastro (mensagem para a tela)."""


class SerproNaoConfigurado(_ErroComMensagem, RuntimeError):
    """Sem configuração utilizável do SERPRO para este escritório."""


def mensagem_de_erro_do_cofre(exc: Exception) -> str:
    """Texto fixo para falhas do cofre (a mensagem original cita variáveis internas)."""
    return COFRE_INDISPONIVEL if isinstance(exc, cofre.CofreIndisponivel) else CERTIFICADO_INDISPONIVEL


@dataclass(frozen=True)
class Resumo:
    configurado: bool
    ambiente_teste: bool
    consumer_key_final: Optional[str] = None
    certificado_id: Optional[uuid.UUID] = None
    certificado_titular: Optional[str] = None
    certificado_valido_ate: Optional[datetime] = None
    contratante_cnpj: Optional[str] = None
    autor_pedido_cnpj: Optional[str] = None
    atualizado_em: Optional[datetime] = None
    ultimo_teste_em: Optional[datetime] = None
    ultimo_teste_ok: Optional[bool] = None


def ambiente_trial_ativo() -> bool:
    return (settings.SERPRO_AMBIENTE or "").strip().lower() == AMBIENTE_TRIAL


async def obter(db: AsyncSession, tenant_id: uuid.UUID) -> Optional[SerproCredencial]:
    return (
        await db.execute(select(SerproCredencial).where(SerproCredencial.tenant_id == tenant_id))
    ).scalar_one_or_none()


async def _certificado_do_escritorio(
    db: AsyncSession, tenant_id: uuid.UUID, certificado_id: uuid.UUID
) -> CertificadoA1:
    cert = (
        await db.execute(
            select(CertificadoA1).where(
                CertificadoA1.id == certificado_id, CertificadoA1.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    if cert is None:
        raise LookupError("Certificado não encontrado.")
    if cert.escopo != ESCOPO_ESCRITORIO:
        raise ErroCredencial("Escolha o certificado do escritório (e-CNPJ), não o de um cliente.")
    motivo = cofre.mensagem_indisponivel(cert, datetime.now(timezone.utc))
    if motivo:
        raise ErroCredencial(motivo)
    return cert


def _cnpj(valor: str, campo: str) -> str:
    digitos = somente_digitos(valor)
    if len(digitos) != 14 or not validate_cnpj(digitos):
        raise ErroCredencial(f"{campo} inválido.")
    return digitos


async def salvar(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    consumer_key: Optional[str],
    consumer_secret: Optional[str],
    certificado_id: uuid.UUID,
    contratante_cnpj: str,
    autor_pedido_cnpj: str,
    user_id: Optional[uuid.UUID],
) -> SerproCredencial:
    """Cria ou troca as credenciais. Chave e segredo vazios na troca = manter os atuais."""
    contratante = _cnpj(contratante_cnpj, "CNPJ do contratante")
    autor = _cnpj(autor_pedido_cnpj, "CNPJ do autor do pedido")
    await _certificado_do_escritorio(db, tenant_id, certificado_id)

    key = (consumer_key or "").strip()
    secret = (consumer_secret or "").strip()
    atual = await obter(db, tenant_id)
    if atual is None and (not key or not secret):
        raise ErroCredencial("Informe a Consumer Key e o Consumer Secret do contrato com o SERPRO.")

    if atual is None:
        atual = SerproCredencial(id=uuid.uuid4(), tenant_id=tenant_id)
        db.add(atual)
    if key:
        atual.consumer_key_cifrada = cofre.cifrar(
            key.encode(), tenant_id=tenant_id, certificado_id=atual.id, campo=CAMPO_KEY
        )
        atual.consumer_key_final = key[-4:]
    if secret:
        atual.consumer_secret_cifrado = cofre.cifrar(
            secret.encode(), tenant_id=tenant_id, certificado_id=atual.id, campo=CAMPO_SECRET
        )
    atual.chave_versao = cofre.VERSAO_CHAVE_ATUAL
    atual.certificado_id = certificado_id
    atual.contratante_cnpj = contratante
    atual.autor_pedido_cnpj = autor
    atual.atualizado_por_user_id = user_id
    atual.ultimo_teste_em = None
    atual.ultimo_teste_ok = None
    atual.updated_at = datetime.now(timezone.utc)
    await db.flush()
    return atual


async def apagar(db: AsyncSession, tenant_id: uuid.UUID) -> bool:
    atual = await obter(db, tenant_id)
    if atual is None:
        return False
    await db.delete(atual)
    await db.flush()
    return True


async def resumo(db: AsyncSession, tenant_id: uuid.UUID) -> Resumo:
    cred = await obter(db, tenant_id)
    if cred is None:
        return Resumo(configurado=False, ambiente_teste=ambiente_trial_ativo())
    cert = None
    if cred.certificado_id:
        cert = (
            await db.execute(
                select(CertificadoA1).where(
                    CertificadoA1.id == cred.certificado_id, CertificadoA1.tenant_id == tenant_id
                )
            )
        ).scalar_one_or_none()
    return Resumo(
        configurado=True,
        ambiente_teste=ambiente_trial_ativo(),
        consumer_key_final=cred.consumer_key_final,
        certificado_id=cred.certificado_id,
        certificado_titular=cert.titular_nome if cert else None,
        certificado_valido_ate=cert.valido_ate if cert else None,
        contratante_cnpj=cred.contratante_cnpj,
        autor_pedido_cnpj=cred.autor_pedido_cnpj,
        atualizado_em=cred.updated_at,
        ultimo_teste_em=cred.ultimo_teste_em,
        ultimo_teste_ok=cred.ultimo_teste_ok,
    )


async def _config_do_escritorio(db: AsyncSession, cred: SerproCredencial) -> SerproConfig:
    from app.domain.nfse_nacional.cliente import contexto_tls

    key = cofre.decifrar(
        cred.consumer_key_cifrada, tenant_id=cred.tenant_id, certificado_id=cred.id, campo=CAMPO_KEY
    ).decode()
    secret = cofre.decifrar(
        cred.consumer_secret_cifrado, tenant_id=cred.tenant_id, certificado_id=cred.id, campo=CAMPO_SECRET
    ).decode()
    if not cred.certificado_id:
        raise SerproNaoConfigurado(
            "O certificado do escritório usado com o SERPRO foi apagado. Escolha outro em Configurações."
        )
    material = await cofre.obter_material(
        db, cred.certificado_id, tenant_id=cred.tenant_id, finalidade="serpro"
    )
    return SerproConfig(
        ambiente=AMBIENTE_PRODUCAO,
        base_url=PRODUCAO_BASE_URL,
        auth_url=PRODUCAO_AUTH_URL,
        contratante_cnpj=cred.contratante_cnpj,
        autor_pedido_cnpj=cred.autor_pedido_cnpj,
        consumer_key=key,
        consumer_secret=secret,
        ssl_context=contexto_tls(material.cert_pem, material.chave_pem, material.cadeia_pem),
        timeout=settings.SERPRO_TIMEOUT_SECONDS,
    )


def _config_global_legada() -> Optional[SerproConfig]:
    if not settings.SERPRO_CONSUMER_KEY or not settings.SERPRO_CONSUMER_SECRET:
        return None
    if not settings.SERPRO_CONTRATANTE_CNPJ or not settings.SERPRO_AUTOR_PEDIDO_CNPJ:
        return None
    cert = None
    if settings.SERPRO_CERT_PATH:
        cert = (
            (settings.SERPRO_CERT_PATH, settings.SERPRO_CERT_KEY_PATH)
            if settings.SERPRO_CERT_KEY_PATH
            else settings.SERPRO_CERT_PATH
        )
    return SerproConfig(
        ambiente=AMBIENTE_PRODUCAO,
        base_url=settings.SERPRO_INTEGRA_BASE_URL or PRODUCAO_BASE_URL,
        auth_url=settings.SERPRO_AUTH_URL or PRODUCAO_AUTH_URL,
        contratante_cnpj=settings.SERPRO_CONTRATANTE_CNPJ,
        autor_pedido_cnpj=settings.SERPRO_AUTOR_PEDIDO_CNPJ,
        consumer_key=settings.SERPRO_CONSUMER_KEY,
        consumer_secret=settings.SERPRO_CONSUMER_SECRET,
        cert=cert,
        timeout=settings.SERPRO_TIMEOUT_SECONDS,
    )


async def carregar_config(db: Optional[AsyncSession], tenant_id: uuid.UUID) -> SerproConfig:
    """Configuração do SERPRO para o escritório, ou `SerproNaoConfigurado`.

    Pode levantar cofre.CofreIndisponivel / cofre.CertificadoIndisponivel.
    """
    if ambiente_trial_ativo():
        if is_production_like():
            raise SerproNaoConfigurado(TRIAL_EM_PRODUCAO)
        return config_trial(settings.SERPRO_TIMEOUT_SECONDS)
    if db is not None:
        cred = await obter(db, tenant_id)
        if cred is not None:
            return await _config_do_escritorio(db, cred)
    legada = _config_global_legada()
    if legada is not None:
        return legada
    raise SerproNaoConfigurado(SEM_CREDENCIAIS)


__all__ = [
    "ErroCredencial",
    "Resumo",
    "SEM_CREDENCIAIS",
    "SerproNaoConfigurado",
    "ambiente_trial_ativo",
    "apagar",
    "carregar_config",
    "obter",
    "resumo",
    "salvar",
]
