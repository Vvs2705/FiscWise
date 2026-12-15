"""Transactional Email Service for FiscWise (Resend provider).

Sends transactional emails (2FA email OTP, password reset, LGPD deletion
confirmation, etc.) through the Resend HTTP API using the httpx client that is
already a project dependency — NO new SDK is added.

Design goals
------------
1. Defensive configuration: credentials are read via getattr()/os.getenv() so
   this module keeps working even before the config agent adds the RESEND_*
   fields to Settings. It never assumes the fields exist.
2. Safe fallback: when the integration is disabled OR no API key is present,
   the service does NOT call the network. It logs (current behaviour) and
   returns False, so dev / tests / CI run without any credential and nothing
   breaks.
3. Never leak secrets: the email HTML body (which may contain an OTP code or a
   reset link) is NEVER written to the logs. Only high-level metadata (subject,
   recipient, delivery id) is logged.

Environment / Settings (all optional):
  RESEND_API_KEY   — Resend API key (Bearer token). Empty → fallback mode.
  RESEND_FROM      — Sender, e.g. 'FiscWise <nao-responda@fiscwise.com.br>'.
  RESEND_ENABLED   — 'true' to enable real sending. Anything else → fallback.
"""

import html as _html
import os
import re
from html.parser import HTMLParser
import logging
import uuid
from typing import Optional

import httpx

from app.core.http_client import ExternalServiceError, request_with_retry
from app.core.log_seguro import mask_email, mask_emails_no_texto

logger = logging.getLogger(__name__)

# Try to import settings, but degrade gracefully if it is unavailable for any
# reason (import cycles, partial config, etc.). We read fields defensively.
try:  # pragma: no cover - trivial import guard
    from app.core.config import settings as _settings
except Exception:  # pragma: no cover
    _settings = None

RESEND_API_URL = "https://api.resend.com/emails"
_HTTP_TIMEOUT_SECONDS = 10.0
_DEFAULT_SENDER = "FiscWise <nao-responda@fiscwise.com.br>"


def _get_api_key() -> str:
    """Read the Resend API key defensively (settings first, then env)."""
    key = getattr(_settings, "RESEND_API_KEY", "") if _settings else ""
    return key or os.getenv("RESEND_API_KEY", "")


def _get_sender() -> str:
    """Read the sender address defensively, with a sane default."""
    sender = getattr(_settings, "RESEND_FROM", "") if _settings else ""
    return sender or os.getenv("RESEND_FROM", "") or _DEFAULT_SENDER


def _is_enabled() -> bool:
    """Whether real sending is turned on (settings flag OR env == 'true')."""
    flag = getattr(_settings, "RESEND_ENABLED", False) if _settings else False
    return bool(flag) or os.getenv("RESEND_ENABLED", "") == "true"


def is_configured() -> bool:
    """True when real sending is on (RESEND_ENABLED + RESEND_API_KEY)."""
    return _is_enabled() and bool(_get_api_key())


# Nome usado pelo fluxo de senha/2FA (B-07); mesmo critério de is_configured().
email_delivery_available = is_configured


async def send_email(
    to: str,
    subject: str,
    html: str,
    idempotency_key: Optional[str] = None,
    text: Optional[str] = None,
) -> bool:
    """Send a transactional email via Resend.

    Returns True only when the provider accepted the message (HTTP 2xx).
    Returns False in every fallback / error case WITHOUT raising, so callers
    (login, reset, LGPD deletion) never break because of email delivery.

    The HTML body is never logged — it may carry an OTP code or reset link.
    """
    enabled = _is_enabled()
    api_key = _get_api_key()

    # ── Safe fallback: no credential or disabled → log & return False ────────
    if not enabled or not api_key:
        logger.info(
            "Email not sent (provider disabled or no RESEND_API_KEY). "
            "to=%s subject=%r [fallback mode — body redacted]",
            mask_email(to),
            subject,
        )
        return False

    sender = _get_sender()
    if idempotency_key is None:
        idempotency_key = str(uuid.uuid4())

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        # Resend uses the Idempotency-Key header to de-duplicate retries.
        "Idempotency-Key": idempotency_key,
    }
    payload = {
        "from": sender,
        "to": [to],
        "subject": subject,
        "html": html,
        # EML-01: parte text/plain (leitores sem HTML e filtros de spam).
        "text": text if text is not None else html_to_text(html),
    }

    try:
        # Resend honra o Idempotency-Key: reenvio não duplica o e-mail.
        resp = await request_with_retry(
            "POST", RESEND_API_URL, service="resend", idempotent=True,
            read_timeout=_HTTP_TIMEOUT_SECONDS, json=payload, headers=headers,
        )

        if 200 <= resp.status_code < 300:
            # Log only non-sensitive metadata (no body, no OTP).
            delivery_id = None
            try:
                delivery_id = resp.json().get("id")
            except Exception:
                pass
            logger.info(
                "Email sent via Resend. to=%s subject=%r id=%s",
                mask_email(to),
                subject,
                delivery_id,
            )
            return True

        # Non-2xx: status + trecho do erro, sem o destinatário (o Resend o ecoa).
        logger.warning(
            "Resend returned non-2xx. to=%s subject=%r status=%s detail=%s",
            mask_email(to),
            subject,
            resp.status_code,
            mask_emails_no_texto((resp.text or "")[:300]),
        )
        return False

    except (httpx.HTTPError, ExternalServiceError) as exc:
        logger.warning(
            "Resend request failed (network/timeout). to=%s subject=%r error=%s",
            mask_email(to),
            subject,
            exc,
        )
        return False
    except Exception as exc:  # pragma: no cover - defensive catch-all
        logger.error(
            "Unexpected error sending email. to=%s subject=%r error=%s",
            mask_email(to),
            subject,
            exc,
        )
        return False


# ─────────────────────────────────────────────────────────────────────────────
# HTML templates — minimal, inline-styled, sober, no external assets.
# EML-01: laranja do sistema de design (#B8501A, contraste AA no branco),
# marca numa cor só e rodapé com quem envia (mesmos dados de
# frontend/src/lib/company.ts). Nome empresarial e contatos definitivos
# dependem do dono (D-07); troque aqui e em company.ts juntos.
# ─────────────────────────────────────────────────────────────────────────────

_BRAND = "#B8501A"
_INK = "#111827"
_MUTED = "#6B7280"
_BG = "#F9FAFB"
_CARD = "#FFFFFF"
_BORDER = "#E5E7EB"

COMPANY_LEGAL_NAME = "VStack Solutions"
COMPANY_CNPJ = "40.204.602/0001-85"
COMPANY_CITY = "Caieiras/SP"
COMPANY_CONTACT_EMAIL = "contato@vstack-solutions.com.br"


def _footer_html() -> str:
    return (
        "Este é um e-mail automático do FiscWise. Por favor, não responda.<br>"
        f"FiscWise é um serviço da {COMPANY_LEGAL_NAME} · CNPJ {COMPANY_CNPJ} · {COMPANY_CITY}.<br>"
        f'Dúvidas: <a href="mailto:{COMPANY_CONTACT_EMAIL}" style="color:{_MUTED};">{COMPANY_CONTACT_EMAIL}</a>'
    )


def _base_layout(inner_html: str) -> str:
    """Wrap content in a sober, self-contained email shell (no external CSS)."""
    return f"""\
<div style="margin:0;padding:24px 0;background-color:{_BG};font-family:Arial,Helvetica,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:480px;margin:0 auto;">
    <tr>
      <td style="padding:0 0 16px 0;">
        <span style="font-size:20px;font-weight:700;color:{_INK};">FiscWise</span>
      </td>
    </tr>
    <tr>
      <td style="background-color:{_CARD};border:1px solid {_BORDER};border-radius:12px;padding:28px;">
        {inner_html}
      </td>
    </tr>
    <tr>
      <td style="padding:16px 4px 0 4px;color:{_MUTED};font-size:12px;line-height:1.5;">
        {_footer_html()}
      </td>
    </tr>
  </table>
</div>"""


class _TextExtractor(HTMLParser):
    """HTML do e-mail → texto simples: blocos viram linhas, link vira "texto: url"."""

    _BLOCKS = {"p", "div", "h1", "h2", "h3", "tr", "ul", "table"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._href: Optional[str] = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")
        elif tag in self._BLOCKS:
            self.parts.append("\n\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag == "a":
            self._href = dict(attrs).get("href")
            self._link_text = []

    def handle_endtag(self, tag):
        if tag == "a":
            texto = " ".join("".join(self._link_text).split())
            href = self._href or ""
            if href.startswith("mailto:"):
                href = href[len("mailto:"):]
            if href and href != texto:
                self.parts.append(f"{texto}: {href}" if texto else href)
            else:
                self.parts.append(texto)
            self._href = None
        elif tag in self._BLOCKS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if self._href is not None:
            self._link_text.append(data)
        else:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """Gera a parte text/plain a partir do HTML do e-mail (EML-01)."""
    parser = _TextExtractor()
    parser.feed(html or "")
    parser.close()
    texto = "".join(parser.parts)
    linhas = [" ".join(linha.split()) for linha in texto.splitlines()]
    texto = "\n".join(linhas)
    return re.sub(r"\n{3,}", "\n\n", texto).strip() + "\n"


def _button(link: str, label: str) -> str:
    """Botão "à prova de bala" e o endereço por extenso logo abaixo.

    O fundo vai também no `bgcolor` da célula: o modo escuro de alguns
    clientes (Gmail, Outlook) apaga o `background-color` do <a> e o botão
    virava texto solto. O link por extenso cobre quem não consegue clicar.
    """
    href = _html.escape(link, quote=True)
    return (
        '<table role="presentation" cellspacing="0" cellpadding="0" border="0" align="center" '
        'style="margin:0 auto 12px auto;">'
        f'<tr><td align="center" bgcolor="{_BRAND}" style="background-color:{_BRAND};'
        f'border:1px solid {_BRAND};border-radius:8px;">'
        f'<a href="{href}" style="display:inline-block;background-color:{_BRAND};'
        "color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:12px 24px;"
        f'border-radius:8px;">{_html.escape(label)}</a></td></tr></table>'
        f'<p style="margin:0 0 20px 0;font-size:12px;line-height:1.5;color:{_MUTED};'
        'text-align:center;word-break:break-all;">'
        "Se o botão não abrir, copie e cole este endereço no navegador:<br>"
        f'<a href="{href}" style="color:{_BRAND};text-decoration:underline;">{_html.escape(link)}</a></p>'
    )


def render_otp_email(code: str) -> str:
    """HTML for the 2FA login email OTP."""
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">Seu código de verificação</h1>
<p style="margin:0 0 20px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  Use o código abaixo para concluir o seu acesso. Ele expira em 10 minutos.
</p>
<div style="text-align:center;margin:0 0 20px 0;">
  <span style="display:inline-block;font-size:30px;font-weight:700;letter-spacing:8px;color:{_INK};background-color:{_BG};border:1px solid {_BORDER};border-radius:10px;padding:14px 22px;">{code}</span>
</div>
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Se você não solicitou este código, ignore este e-mail e considere trocar a sua senha.
</p>"""
    return _base_layout(inner)


def render_password_reset_email(reset_link: str) -> str:
    """HTML for a password reset email (link-based).

    Used by POST /auth/password-reset/request; the link is valid for 1 hour
    and only once.
    """
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">Redefinição de senha</h1>
<p style="margin:0 0 20px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  Recebemos um pedido para redefinir a sua senha. Clique no botão abaixo para
  criar uma nova senha. O link vale por 1 hora e pode ser usado uma única vez.
</p>
<div style="text-align:center;margin:0 0 20px 0;">
  <a href="{reset_link}" style="display:inline-block;background-color:{_BRAND};color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:12px 24px;border-radius:8px;">Redefinir senha</a>
</div>
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Se você não fez este pedido, ignore este e-mail — a sua senha continua a mesma.
</p>"""
    return _base_layout(inner)


def render_lgpd_deletion_email(deadline_days: int = 15) -> str:
    """HTML confirming receipt of an LGPD data-deletion request."""
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">Solicitação de exclusão recebida</h1>
<p style="margin:0 0 16px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  Recebemos a sua solicitação de exclusão de dados, conforme a Lei Geral de
  Proteção de Dados (LGPD — Art. 18, Inciso VI).
</p>
<p style="margin:0 0 16px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  Nossa equipe responderá em até <strong style="color:{_INK};">{deadline_days} dias</strong>,
  como prevê a LGPD (art. 19).
</p>
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Observação: a guarda dos documentos fiscais dos seus clientes pelo prazo legal
  (<strong style="color:{_INK};">5 anos</strong>) é obrigação do escritório. Exporte-os antes em
  Configurações → Perfil → Exportar meus dados. O FiscWise mantém só o registro do escritório e o
  histórico de cobrança, pelo prazo da legislação tributária.
</p>"""
    return _base_layout(inner)


def _text_to_html(text: str) -> str:
    """Escape plain text and keep its line breaks."""
    return _html.escape(text or "").replace("\n", "<br>")


def render_client_message_email(title: str, text: str) -> str:
    """HTML for a plain-text message to an accounting client (reminders, notices).

    The text is escaped — it can carry user-typed content.
    """
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">{_html.escape(title)}</h1>
<p style="margin:0;font-size:14px;line-height:1.6;color:{_MUTED};">{_text_to_html(text)}</p>"""
    return _base_layout(inner)


def render_payment_reminder_email(
    client_name: str,
    description: str,
    amount: str,
    due_date_label: str,
    days_from_due: int,
    office_name: str,
) -> tuple[str, str]:
    """Plain-text body and HTML for a payment (honorários) reminder.

    days_from_due < 0 → vence em N dias; 0 → vence hoje; > 0 → vencida há N dias.
    """
    if days_from_due < 0:
        when = f"vence em {-days_from_due} dia(s), em {due_date_label}"
    elif days_from_due == 0:
        when = f"vence hoje, {due_date_label}"
    else:
        when = f"venceu em {due_date_label} (há {days_from_due} dia(s))"
    text = (
        f"Olá {client_name},\n\n"
        f"Lembramos que a cobrança \"{description}\" no valor de R$ {amount} {when}.\n\n"
        f"Se o pagamento já foi feito, desconsidere esta mensagem.\n\n"
        f"Atenciosamente,\n{office_name}"
    )
    return text, render_client_message_email("Lembrete de pagamento", text)


def render_aviso_teste_email(
    marco: str, fim_label: str, link_assinar: str, retencao_label: str = ""
) -> tuple[str, str]:
    """Assunto e HTML dos avisos do teste grátis.

    marco: "d3" (faltam 3 dias), "d1" (amanhã), "d0" (hoje) ou "vencido".
    """
    textos = {
        "d3": (
            "Seu teste grátis do FiscWise acaba em 3 dias",
            f"Seu teste grátis de 14 dias acaba em {fim_label}. Para continuar "
            "cadastrando e editando sem interrupção, escolha um plano.",
        ),
        "d1": (
            "Seu teste grátis do FiscWise acaba amanhã",
            f"Seu teste grátis acaba amanhã, {fim_label}. Assine agora para não "
            "perder o acesso de edição.",
        ),
        "d0": (
            "Seu teste grátis do FiscWise acaba hoje",
            "Seu teste grátis acaba hoje. Depois disso a conta fica só para "
            "leitura até você assinar um plano.",
        ),
        "vencido": (
            "Seu teste grátis do FiscWise acabou",
            "Seu teste grátis acabou e a conta ficou só para leitura: você "
            "continua vendo e exportando seus dados, mas não cadastra nem edita. "
            f"Os dados ficam guardados até {retencao_label}. Assine um plano para "
            "voltar a usar tudo.",
        ),
    }
    assunto, texto = textos[marco]
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">{_html.escape(assunto)}</h1>
<p style="margin:0 0 20px 0;font-size:14px;line-height:1.6;color:{_MUTED};">{_html.escape(texto)}</p>
<div style="text-align:center;margin:0 0 20px 0;">
  <a href="{_html.escape(link_assinar, quote=True)}" style="display:inline-block;background-color:{_BRAND};color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:12px 24px;border-radius:8px;">Escolher um plano</a>
</div>
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Seus dados continuam seus: em Configurações você pode exportar tudo a qualquer momento.
</p>"""
    return assunto, _base_layout(inner)


def _brl(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def render_oferta_email(
    marco: str,
    *,
    precos: list[dict],
    validade_label: str,
    link_assinar: str,
    link_descadastro: str,
) -> tuple[str, str]:
    """Assunto e HTML da oferta de reconquista ("oferta" ou "lembrete").

    `precos`: uma linha por plano (app.services.oferta.precos_da_oferta).
    Traz o que o CDC pede: preço do 1º mês e o cheio depois, renovação
    automática, validade, como cancelar e o arrependimento de 7 dias; e o
    descadastro em 1 clique (LGPD art. 18 §2º).
    """
    if marco == "lembrete":
        assunto = f"Última chance: sua oferta do FiscWise vale até {validade_label}"
        abertura = (
            f"Sua oferta especial termina em {validade_label}. Depois disso, os "
            "planos voltam ao preço normal."
        )
    else:
        assunto = "Uma oferta para você voltar ao FiscWise"
        abertura = (
            "Seu teste grátis acabou e sua conta está só para leitura. Para você "
            f"voltar a usar tudo, preparamos uma oferta válida até {validade_label}:"
        )
    linhas = []
    for p in precos:
        nome = _html.escape(str(p["plan_name"]))
        linhas.append(
            f"""<li style="margin:0 0 10px 0;"><strong>{nome}</strong><br>
  Mensal no cartão: <strong>R$ {_brl(p['mensal_promo'])}</strong> no 1º mês
  ({p['mensal_desconto_pct']}% de desconto), depois R$ {_brl(p['mensal_cheio'])}/mês.<br>
  Anual: <strong>R$ {_brl(p['anual_promo'])}</strong> ({p['anual_desconto_pct']}% de desconto sobre
  R$ {_brl(p['anual_cheio'])}), no Pix ou em até {p['anual_max_parcelas']}x de
  R$ {_brl(p['anual_parcela'])} sem juros.</li>"""
        )
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">{_html.escape(assunto)}</h1>
<p style="margin:0 0 16px 0;font-size:14px;line-height:1.6;color:{_MUTED};">{_html.escape(abertura)}</p>
<ul style="margin:0 0 20px 0;padding-left:18px;font-size:14px;line-height:1.6;color:{_INK};">
{"".join(linhas)}
</ul>
<div style="text-align:center;margin:0 0 20px 0;">
  <a href="{_html.escape(link_assinar, quote=True)}" style="display:inline-block;background-color:{_BRAND};color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:12px 24px;border-radius:8px;">Aproveitar a oferta</a>
</div>
<p style="margin:0 0 12px 0;font-size:12px;line-height:1.6;color:{_MUTED};">
  Condições: oferta válida até {_html.escape(validade_label)}, uma vez por escritório, e não soma
  com outros descontos. O plano mensal renova sozinho todo mês no cartão e pode ser cancelado
  a qualquer momento em Plano e assinatura, sem multa. Você pode desistir em até 7 dias após o
  pagamento e receber o valor de volta.
</p>
<p style="margin:0;font-size:12px;line-height:1.6;color:{_MUTED};">
  <a href="{_html.escape(link_descadastro, quote=True)}" style="color:{_MUTED};">Não quero mais receber ofertas</a>
</p>"""
    return assunto, _base_layout(inner)


def render_exclusao_aviso_email(
    *, data_exclusao_label: str, link_assinar: str, link_exportar: str,
) -> tuple[str, str]:
    """Aviso (72 h antes, no mínimo) de que os dados da conta vencida serão excluídos."""
    assunto = f"Seus dados no FiscWise serão excluídos em {data_exclusao_label}"
    inner = f"""<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">{_html.escape(assunto)}</h1>
<p style="margin:0 0 12px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  Sua conta no FiscWise está sem assinatura há quase 60 dias e está só para leitura.
  Como previsto nos Termos de Uso, os dados do escritório serão excluídos
  automaticamente a partir de <strong>{_html.escape(data_exclusao_label)}</strong>.
</p>
<p style="margin:0 0 12px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  Serão apagados: clientes, documentos e arquivos enviados, obrigações, contas a
  receber, notas, guias, simulações e mensagens. Os acessos dos usuários serão
  desativados. Ficam guardados apenas o nome e o CNPJ/CPF do escritório e o
  histórico de cobrança, que a lei nos obriga a manter. Depois da exclusão
  <strong>não há como recuperar</strong> os dados.
</p>
<div style="text-align:center;margin:0 0 12px 0;">
  <a href="{_html.escape(link_assinar, quote=True)}" style="display:inline-block;background-color:{_BRAND};color:#ffffff;text-decoration:none;font-weight:600;font-size:14px;padding:12px 24px;border-radius:8px;">Assinar e manter meus dados</a>
</div>
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Prefere só guardar uma cópia? <a href="{_html.escape(link_exportar, quote=True)}" style="color:{_BRAND};">Exporte seus dados</a> antes dessa data.
</p>"""
    return assunto, _base_layout(inner)


def render_exclusao_confirmacao_email() -> tuple[str, str]:
    """Confirmação de que os dados da conta vencida foram excluídos."""
    assunto = "Seus dados no FiscWise foram excluídos"
    inner = f"""<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">{_html.escape(assunto)}</h1>
<p style="margin:0 0 12px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  Conforme avisamos, os dados do seu escritório no FiscWise foram excluídos e os
  acessos foram desativados. Guardamos apenas o nome e o CNPJ/CPF do escritório
  e o histórico de cobrança, como a lei exige. Cópias de segurança criptografadas
  deixam de existir em até 30 dias.
</p>
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Se quiser voltar a usar o FiscWise, fale com a nossa equipe.
</p>"""
    return assunto, _base_layout(inner)


def portal_magic_link_subject(office_name: Optional[str], *, convite: bool = True) -> str:
    """Assunto do link do portal (EML-02): diz quem convidou."""
    escritorio = (office_name or "").strip() or "Seu escritório contábil"
    if convite:
        return f"{escritorio} convidou você para o portal do cliente"
    return f"Seu link de acesso ao portal do cliente de {escritorio}"


def render_portal_magic_link_email(
    link: str, office_name: Optional[str] = None, *, convite: bool = True, validade_horas: int = 24,
) -> str:
    """HTML com o link de acesso (uso único) ao portal do cliente.

    convite=True: o escritório enviou (EML-02). False: o cliente pediu o link.
    """
    escritorio = _html.escape((office_name or "").strip() or "Seu escritório contábil")
    if convite:
        titulo = f"{escritorio} convidou você para o portal do cliente"
        abertura = (
            f"No portal você envia documentos para {escritorio}, acompanha o fechamento "
            "do mês e baixa as suas guias, sem depender de e-mail."
        )
    else:
        titulo = "Seu link de acesso ao portal do cliente"
        abertura = (
            f"Recebemos um pedido de link para entrar no portal de {escritorio} "
            "com este e-mail."
        )
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">{titulo}</h1>
<p style="margin:0 0 16px 0;font-size:14px;line-height:1.6;color:{_MUTED};">{abertura}</p>
<p style="margin:0 0 20px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  O link abaixo é de uso único e expira em {validade_horas} horas. Depois disso,
  peça um novo na tela de entrada do portal.
</p>
{_button(link, "Acessar o portal")}
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Se você não esperava este e-mail, ignore. Não compartilhe este link: ele dá acesso aos seus documentos.
</p>"""
    return _base_layout(inner)


def render_email_verification_email(link: str, validade_dias: int) -> str:
    """HTML do link de confirmação de e-mail (SEC-M5)."""
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">Confirme o seu e-mail</h1>
<p style="margin:0 0 20px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  Clique no botão abaixo para confirmar que este e-mail é seu. O link vale por
  {validade_dias} dias.
</p>
{_button(link, "Confirmar e-mail")}
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Se você não criou uma conta no FiscWise, ignore este e-mail.
</p>"""
    return _base_layout(inner)


def render_boas_vindas_email(
    nome: str,
    link_painel: str,
    dias_teste: int = 14,
    plano_teste: str | None = "Premium",
) -> tuple[str, str]:
    """Assunto e HTML das boas-vindas ao concluir o cadastro (EML-03).

    Texto aprovado pelo dono em 14/12/2026 (D-09). `plano_teste` é o nome do
    plano do teste grátis da pessoa; None quando a conta não está em teste
    (aí o e-mail não fala de teste nem de escolher plano).
    """
    primeiro_nome = _html.escape((nome or "").strip().split(" ")[0]) if (nome or "").strip() else ""
    saudacao = f"Olá, {primeiro_nome}!" if primeiro_nome else "Olá!"
    assunto = "Bem-vindo ao FiscWise"
    if plano_teste:
        abertura = (
            f"Sua conta no FiscWise está pronta. Você tem {dias_teste} dias de teste grátis com\n"
            f"  tudo do {_html.escape(plano_teste)}, sem cartão."
        )
        fecho = f"""
<p style="margin:0;font-size:13px;line-height:1.6;color:{_MUTED};">
  Antes do fim do teste, escolha um plano para continuar cadastrando e editando.
</p>"""
    else:
        abertura = "Sua conta no FiscWise está pronta."
        fecho = ""
    inner = f"""\
<h1 style="margin:0 0 12px 0;font-size:18px;color:{_INK};">{saudacao}</h1>
<p style="margin:0 0 16px 0;font-size:14px;line-height:1.6;color:{_MUTED};">
  {abertura}
</p>
<p style="margin:0 0 8px 0;font-size:14px;line-height:1.6;color:{_INK};">Para começar:</p>
<ul style="margin:0 0 20px 0;padding-left:18px;font-size:14px;line-height:1.6;color:{_MUTED};">
  <li>Cadastre seus clientes, um a um ou por planilha.</li>
  <li>Confira o calendário de obrigações de cada cliente.</li>
  <li>Convide seus clientes para o portal, para receberem e enviarem documentos.</li>
</ul>
{_button(link_painel, "Abrir o FiscWise")}{fecho}"""
    return assunto, _base_layout(inner)


async def _send_test_email(to: str) -> bool:
    """E-mail de teste para validar o Resend (uso manual, nunca no request)."""
    return await send_email(
        to=to,
        subject="Teste de envio — FiscWise",
        html=(
            "<p>Este é um e-mail de teste do FiscWise.</p>"
            "<p>Se você recebeu, o envio pelo Resend está funcionando.</p>"
        ),
    )


if __name__ == "__main__":  # python -m app.services.email_service destino@exemplo.com
    import asyncio
    import sys

    if len(sys.argv) != 2:
        print("Uso: python -m app.services.email_service destino@exemplo.com")
        raise SystemExit(2)
    logging.basicConfig(level=logging.INFO)
    if not is_configured():
        print("Envio desligado: defina RESEND_ENABLED=true e RESEND_API_KEY.")
        raise SystemExit(1)
    ok = asyncio.run(_send_test_email(sys.argv[1]))
    print("Enviado." if ok else "Falhou: veja o log acima.")
    raise SystemExit(0 if ok else 1)
