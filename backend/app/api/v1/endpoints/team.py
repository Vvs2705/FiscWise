"""Módulo Equipe (Lote N5, EQP-01): usuários do escritório e convites.

Rotas autenticadas (prefixo /equipe):
- GET    /equipe                          lista a equipe, os convites e o limite do plano
- POST   /equipe/convites                 convida por e-mail (papel admin ou contador)
- POST   /equipe/convites/{id}/reenviar   gera um link novo e reenvia o e-mail
- DELETE /equipe/convites/{id}            cancela um convite pendente
- DELETE /equipe/membros/{user_id}        remove alguém da equipe (desativa, não apaga)

Rotas públicas (o link do e-mail; sem login):
- POST /equipe/convite/consultar          mostra para qual escritório é o convite
- POST /equipe/convite/aceitar            a pessoa escolhe a senha e entra na equipe

Regras:
- Só o dono e os administradores gerenciam a equipe. Administrador só convida
  ou remove contador; convidar ou remover administrador é do dono.
- O dono nunca é removido, e ninguém remove a si mesmo por aqui.
- Toda consulta filtra pelo escritório de quem pede (a RLS é a segunda camada):
  id de outro escritório responde 404.
- Limite do plano (max_users): equipe ativa + convites pendentes não passam do
  limite; na aceitação o limite é conferido de novo (o plano pode ter mudado).
- Remover = desativar (is_active = false) e derrubar as sessões: nada do que a
  pessoa fez é apagado. Ela pode ser convidada de novo depois.
- O login é por e-mail em toda a FiscWise, então um e-mail que já tem conta
  ativa (em qualquer escritório) não pode ser convidado.
"""

import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import plan_access
from app.core.auth_rate_limiter import auth_rate_limiter, get_client_ip
from app.core.config import settings
from app.core.deps import executar_sem_escritorio, get_current_user, get_db
from app.core.security import get_password_hash
from app.models.team import CONVITE_ACEITO, CONVITE_CANCELADO, CONVITE_PENDENTE, TeamInvite
from app.models.tenant import Tenant
from app.models.user import User, UserRole
from app.services.audit import log_audit_event
from app.services.email_service import _base_layout, send_email

logger = logging.getLogger(__name__)

router = APIRouter()

CONVITE_VALIDADE = timedelta(days=7)

_PAPEIS_CONVITE = {"admin": UserRole.ADMIN, "member": UserRole.MEMBER}
_ROTULO_PAPEL = {
    UserRole.OWNER: "Dono",
    UserRole.ADMIN: "Administrador",
    UserRole.MEMBER: "Contador",
}

_CONVITE_INVALIDO = "Convite inválido, expirado ou já usado. Peça um novo convite ao escritório."
_EMAIL_INDISPONIVEL = (
    "Este e-mail já tem uma conta na FiscWise e não pode ser convidado. "
    "Use outro e-mail para esta pessoa."
)


# ─── Schemas ──────────────────────────────────────────────────────────────────


class MembroOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: Optional[str]
    role: str
    papel: str
    is_active: bool
    voce: bool
    created_at: Optional[datetime]


class ConviteOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: Optional[str]
    role: str
    papel: str
    status: str  # pending | expired
    expires_at: datetime
    created_at: Optional[datetime]


class EquipeOut(BaseModel):
    membros: list[MembroOut]
    convites: list[ConviteOut]
    usados: int
    convites_pendentes: int
    limite: Optional[int]
    pode_gerenciar: bool
    pode_convidar_admin: bool


class ConviteIn(BaseModel):
    email: EmailStr
    full_name: Optional[str] = Field(default=None, max_length=255)
    role: Literal["admin", "member"] = "member"


class ConviteCriadoOut(BaseModel):
    convite: ConviteOut
    email_enviado: bool
    # Só quando o e-mail não saiu: o dono pode mandar o link por outro canal.
    link_convite: Optional[str] = None


class TokenIn(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)


class ConsultaConviteOut(BaseModel):
    email: str
    full_name: Optional[str]
    escritorio: str
    papel: str


class AceiteIn(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    full_name: str = Field(..., min_length=2, max_length=255)
    # Mesma política do cadastro e da redefinição: mínimo 8; bcrypt até 72 bytes.
    password: str = Field(..., min_length=8, max_length=128)


# ─── Apoio ────────────────────────────────────────────────────────────────────


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _novo_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, _hash_token(token)


def _link(token: str) -> str:
    return f"{settings.APP_URL.rstrip('/')}/convite-equipe?token={token}"


def _papel_do_convite(role: str) -> UserRole:
    return _PAPEIS_CONVITE[role]


def _convite_out(c: TeamInvite) -> ConviteOut:
    expirado = _aware(c.expires_at) <= _agora()
    return ConviteOut(
        id=c.id,
        email=c.email,
        full_name=c.full_name,
        role=c.role,
        papel=_ROTULO_PAPEL[_papel_do_convite(c.role)],
        status="expired" if expirado else c.status,
        expires_at=c.expires_at,
        created_at=c.created_at,
    )


def _exige_gestor(user: User) -> None:
    if user.role not in (UserRole.OWNER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Só o dono e os administradores do escritório gerenciam a equipe.",
        )


def _exige_poder_sobre_papel(user: User, papel: UserRole) -> None:
    if papel == UserRole.ADMIN and user.role != UserRole.OWNER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Só o dono do escritório convida ou remove administradores.",
        )


async def _convites_pendentes(db: AsyncSession, tenant_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count()).select_from(TeamInvite).where(
                TeamInvite.tenant_id == tenant_id,
                TeamInvite.status == CONVITE_PENDENTE,
                TeamInvite.expires_at > _agora(),
            )
        )
        or 0
    )


async def _limite_do_plano(db: AsyncSession, user: User) -> Optional[int]:
    try:
        _, plan = await plan_access.load_tenant_plan(db, user.tenant_id, user.email)
    except Exception:
        logger.exception("Plano do escritório %s indisponível na tela da equipe", user.tenant_id)
        return None
    return getattr(plan, "max_users", None)


async def _garante_vaga_para_convite(db: AsyncSession, user: User) -> None:
    """Equipe ativa + convites pendentes (dentro da validade) < max_users."""
    # Trava o escritório e confere a equipe ativa (falha fechada, 403/503 do plano).
    await plan_access.ensure_can_add_team_member(db, user.tenant_id, user.email)
    limite = await _limite_do_plano(db, user)
    if limite is None:
        return
    usados = await plan_access.count_team_members(db, user.tenant_id)
    pendentes = await _convites_pendentes(db, user.tenant_id)
    if usados + pendentes >= limite:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Limite de usuários do plano atingido ({limite} na equipe, contando "
                f"{pendentes} convite(s) pendente(s)). Cancele um convite ou faça upgrade "
                "em fiscwise.com.br/planos."
            ),
            headers={"X-Error-Code": plan_access.LIMITE_USUARIOS_CODE},
        )


async def _contas_com_email(db: AsyncSession, email: str):
    """Contas com este e-mail em TODA a FiscWise (o login é por e-mail)."""
    res = await executar_sem_escritorio(
        db,
        select(User.id, User.tenant_id, User.is_active, User.role).where(func.lower(User.email) == email),
    )
    return res.all()


def _email_pode_ser_convidado(contas, tenant_id: uuid.UUID) -> bool:
    """Livre, ou só uma conta desativada da equipe deste escritório (volta pela aceitação)."""
    for conta in contas:
        mesma_equipe_desativada = (
            conta.tenant_id == tenant_id and not conta.is_active and conta.role != UserRole.CLIENT
        )
        if not mesma_equipe_desativada:
            return False
    return True


def _render_convite(link: str, escritorio: str, papel: str, quem: str) -> str:
    from html import escape

    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:#0f172a;">Convite para a equipe</h1>
<p style="margin:0 0 20px 0;font-size:14px;line-height:1.6;color:#475569;">
  {escape(quem)} convidou você para a equipe do escritório <strong>{escape(escritorio)}</strong>
  na FiscWise, como <strong>{escape(papel)}</strong>. Clique no botão para escolher a sua senha
  e entrar. O link vale por 7 dias e pode ser usado uma única vez.
</p>
<div style="text-align:center;margin:0 0 20px 0;">
  <a href="{escape(link, quote=True)}" style="display:inline-block;background-color:#0f766e;color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:12px 24px;border-radius:8px;">Aceitar convite</a>
</div>
<p style="margin:0;font-size:13px;line-height:1.6;color:#475569;">
  Se você não esperava este convite, ignore este e-mail: nenhuma conta é criada sem você aceitar.
</p>"""
    return _base_layout(inner)


async def _envia_convite(db: AsyncSession, convite: TeamInvite, token: str, quem: User) -> bool:
    tenant = await db.scalar(select(Tenant).where(Tenant.id == convite.tenant_id))
    escritorio = getattr(tenant, "name", None) or "seu escritório"
    papel = _ROTULO_PAPEL[_papel_do_convite(convite.role)]
    try:
        enviado = await send_email(
            to=convite.email,
            subject=f"Convite para a equipe de {escritorio} na FiscWise",
            html=_render_convite(_link(token), escritorio, papel, quem.full_name or quem.email),
        )
    except Exception:
        logger.exception("Falha ao enviar o convite da equipe %s", convite.id)
        enviado = False
    if not enviado:
        logger.warning("Convite da equipe %s criado sem e-mail enviado", convite.id)
    return bool(enviado)


async def _convite_do_escritorio(db: AsyncSession, convite_id: uuid.UUID, user: User) -> TeamInvite:
    convite = await db.scalar(
        select(TeamInvite).where(TeamInvite.id == convite_id, TeamInvite.tenant_id == user.tenant_id)
    )
    if convite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Convite não encontrado.")
    return convite


# ─── Rotas autenticadas ───────────────────────────────────────────────────────


@router.get("", response_model=EquipeOut, summary="Equipe do escritório, convites e limite do plano")
async def listar_equipe(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    membros = (
        await db.execute(
            select(User)
            .where(User.tenant_id == current_user.tenant_id, User.role != UserRole.CLIENT)
            .order_by(User.is_active.desc(), User.created_at)
        )
    ).scalars().all()
    gestor = current_user.role in (UserRole.OWNER, UserRole.ADMIN)
    convites = []
    if gestor:
        convites = (
            await db.execute(
                select(TeamInvite)
                .where(TeamInvite.tenant_id == current_user.tenant_id, TeamInvite.status == CONVITE_PENDENTE)
                .order_by(TeamInvite.created_at.desc())
            )
        ).scalars().all()

    return EquipeOut(
        membros=[
            MembroOut(
                id=m.id,
                email=m.email,
                full_name=m.full_name,
                role=m.role.value,
                papel=_ROTULO_PAPEL.get(m.role, m.role.value),
                is_active=m.is_active,
                voce=m.id == current_user.id,
                created_at=m.created_at,
            )
            for m in membros
            # Removidos só aparecem para quem gerencia (histórico da equipe).
            if m.is_active or gestor
        ],
        convites=[_convite_out(c) for c in convites],
        usados=await plan_access.count_team_members(db, current_user.tenant_id),
        convites_pendentes=await _convites_pendentes(db, current_user.tenant_id),
        limite=await _limite_do_plano(db, current_user),
        pode_gerenciar=gestor,
        pode_convidar_admin=current_user.role == UserRole.OWNER,
    )


@router.post(
    "/convites",
    response_model=ConviteCriadoOut,
    status_code=status.HTTP_201_CREATED,
    summary="Convidar alguém para a equipe por e-mail",
)
async def convidar(
    body: ConviteIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _exige_gestor(current_user)
    papel = _papel_do_convite(body.role)
    _exige_poder_sobre_papel(current_user, papel)
    # Até 30 convites por hora por escritório: o convite dispara e-mail.
    auth_rate_limiter.hit_quota(
        f"equipe-convite:{current_user.tenant_id}", 30, 60,
        "Muitos convites em pouco tempo. Tente de novo em {min} minuto(s).",
    )

    email = body.email.strip().lower()
    if not _email_pode_ser_convidado(await _contas_com_email(db, email), current_user.tenant_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_EMAIL_INDISPONIVEL)

    ja_pendente = await db.scalar(
        select(TeamInvite).where(
            TeamInvite.tenant_id == current_user.tenant_id,
            func.lower(TeamInvite.email) == email,
            TeamInvite.status == CONVITE_PENDENTE,
        )
    )
    if ja_pendente is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe um convite pendente para este e-mail. Use Reenviar convite.",
        )

    await _garante_vaga_para_convite(db, current_user)

    token, token_hash = _novo_token()
    convite = TeamInvite(
        id=uuid.uuid4(),
        tenant_id=current_user.tenant_id,
        email=email,
        full_name=(body.full_name or "").strip() or None,
        role=body.role,
        token_hash=token_hash,
        status=CONVITE_PENDENTE,
        invited_by=current_user.id,
        expires_at=_agora() + CONVITE_VALIDADE,
    )
    db.add(convite)
    await db.commit()
    await db.refresh(convite)

    enviado = await _envia_convite(db, convite, token, current_user)
    await log_audit_event(
        db=db,
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="team.invite_created",
        entity_type="team_invite",
        entity_id=convite.id,
        after_data={"role": convite.role, "email_enviado": enviado},
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    return ConviteCriadoOut(
        convite=_convite_out(convite),
        email_enviado=enviado,
        link_convite=None if enviado else _link(token),
    )


@router.post(
    "/convites/{convite_id}/reenviar",
    response_model=ConviteCriadoOut,
    summary="Gerar link novo e reenviar o convite",
)
async def reenviar_convite(
    convite_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _exige_gestor(current_user)
    convite = await _convite_do_escritorio(db, convite_id, current_user)
    if convite.status != CONVITE_PENDENTE:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Este convite não está mais pendente.")
    _exige_poder_sobre_papel(current_user, _papel_do_convite(convite.role))
    auth_rate_limiter.hit_quota(
        f"equipe-convite:{current_user.tenant_id}", 30, 60,
        "Muitos convites em pouco tempo. Tente de novo em {min} minuto(s).",
    )
    # Convite expirado não ocupa vaga; ao renovar volta a ocupar: confere o limite.
    if _aware(convite.expires_at) <= _agora():
        await _garante_vaga_para_convite(db, current_user)

    # O link antigo morre: o hash muda.
    token, token_hash = _novo_token()
    convite.token_hash = token_hash
    convite.expires_at = _agora() + CONVITE_VALIDADE
    await db.commit()
    await db.refresh(convite)

    enviado = await _envia_convite(db, convite, token, current_user)
    await log_audit_event(
        db=db,
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="team.invite_resent",
        entity_type="team_invite",
        entity_id=convite.id,
        after_data={"email_enviado": enviado},
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    return ConviteCriadoOut(
        convite=_convite_out(convite),
        email_enviado=enviado,
        link_convite=None if enviado else _link(token),
    )


@router.delete(
    "/convites/{convite_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Cancelar um convite pendente",
)
async def cancelar_convite(
    convite_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _exige_gestor(current_user)
    convite = await _convite_do_escritorio(db, convite_id, current_user)
    if convite.status != CONVITE_PENDENTE:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Este convite não está mais pendente.")
    _exige_poder_sobre_papel(current_user, _papel_do_convite(convite.role))
    convite.status = CONVITE_CANCELADO
    await db.commit()
    await log_audit_event(
        db=db,
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="team.invite_revoked",
        entity_type="team_invite",
        entity_id=convite.id,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )


@router.delete(
    "/membros/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remover alguém da equipe (desativa o acesso, não apaga dados)",
)
async def remover_membro(
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _exige_gestor(current_user)
    membro = await db.scalar(
        select(User).where(
            User.id == user_id,
            User.tenant_id == current_user.tenant_id,
            User.role != UserRole.CLIENT,
        )
    )
    if membro is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pessoa não encontrada na equipe.")
    if membro.id == current_user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Você não pode remover a si mesmo da equipe.")
    if membro.role == UserRole.OWNER:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="O dono do escritório não pode ser removido.")
    _exige_poder_sobre_papel(current_user, membro.role)
    if not membro.is_active:
        return

    membro.is_active = False
    # Derruba as sessões abertas: tokens emitidos antes de agora são recusados.
    membro.tokens_valid_after = _agora().replace(microsecond=0)
    await db.commit()
    await log_audit_event(
        db=db,
        tenant_id=current_user.tenant_id,
        actor_user_id=current_user.id,
        actor_role=current_user.role.value,
        action="team.member_removed",
        entity_type="user",
        entity_id=membro.id,
        before_data={"role": membro.role.value, "is_active": True},
        after_data={"is_active": False},
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )


# ─── Rotas públicas (link do e-mail) ──────────────────────────────────────────


async def _convite_pelo_token(db: AsyncSession, token: str, rl_key: str, travar: bool = False) -> TeamInvite:
    auth_rate_limiter.check_login_ip(rl_key)
    consulta = select(TeamInvite).where(TeamInvite.token_hash == _hash_token(token))
    if travar:
        # Dois cliques no mesmo link: o segundo espera o primeiro e encontra o convite já aceito.
        consulta = consulta.with_for_update()
    convite = await db.scalar(consulta)
    if convite is None or convite.status != CONVITE_PENDENTE or _aware(convite.expires_at) <= _agora():
        auth_rate_limiter.record_login_failure(rl_key)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_CONVITE_INVALIDO)
    return convite


@router.post("/convite/consultar", response_model=ConsultaConviteOut, summary="Dados do convite (link do e-mail)")
async def consultar_convite(body: TokenIn, request: Request, db: AsyncSession = Depends(get_db)):
    convite = await _convite_pelo_token(db, body.token, f"equipe-aceite:{get_client_ip(request)}")
    tenant = await db.scalar(select(Tenant).where(Tenant.id == convite.tenant_id))
    return ConsultaConviteOut(
        email=convite.email,
        full_name=convite.full_name,
        escritorio=getattr(tenant, "name", None) or "Escritório",
        papel=_ROTULO_PAPEL[_papel_do_convite(convite.role)],
    )


@router.post("/convite/aceitar", summary="Aceitar o convite e escolher a senha")
async def aceitar_convite(body: AceiteIn, request: Request, db: AsyncSession = Depends(get_db)):
    client_ip = get_client_ip(request)
    rl_key = f"equipe-aceite:{client_ip}"
    convite = await _convite_pelo_token(db, body.token, rl_key, travar=True)

    try:
        hashed = get_password_hash(body.password)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A senha deve ter no máximo 72 bytes.")

    contas = await _contas_com_email(db, convite.email)
    if not _email_pode_ser_convidado(contas, convite.tenant_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_EMAIL_INDISPONIVEL)

    # O plano pode ter mudado desde o convite: a vaga é conferida de novo.
    await plan_access.ensure_can_add_team_member(db, convite.tenant_id)

    papel = _papel_do_convite(convite.role)
    agora = _agora().replace(microsecond=0)
    existente = None
    if contas:
        existente = await db.scalar(select(User).where(User.id == contas[0].id))
    if existente is not None:
        # Volta para a equipe quem tinha sido removido: senha nova, sessões antigas mortas.
        existente.is_active = True
        existente.role = papel
        existente.full_name = body.full_name.strip()
        existente.hashed_password = hashed
        existente.password_expired = False
        existente.email_verified_at = existente.email_verified_at or agora
        existente.tokens_valid_after = agora
        usuario = existente
    else:
        usuario = User(
            id=uuid.uuid4(),
            tenant_id=convite.tenant_id,
            email=convite.email,
            hashed_password=hashed,
            full_name=body.full_name.strip(),
            role=papel,
            is_active=True,
            # Abrir o link do e-mail confirma que o endereço é da pessoa.
            email_verified_at=agora,
        )
        db.add(usuario)

    convite.status = CONVITE_ACEITO
    convite.accepted_at = agora
    await db.flush()
    convite.accepted_user_id = usuario.id
    await db.commit()
    auth_rate_limiter.record_login_success(rl_key)

    await log_audit_event(
        db=db,
        tenant_id=convite.tenant_id,
        actor_user_id=usuario.id,
        actor_role=papel.value,
        action="team.invite_accepted",
        entity_type="team_invite",
        entity_id=convite.id,
        ip_address=client_ip,
        user_agent=request.headers.get("User-Agent"),
    )
    return {"message": "Convite aceito. Entre com o seu e-mail e a senha que você escolheu.", "email": convite.email}
