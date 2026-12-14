"""Chamadas HTTP de saída para URLs vindas de usuário (anti-SSRF).

Usado pelo webhook de saída (services/webhook_service.py) e pela mídia do
WhatsApp (services/whatsapp_service.py). Regras:

  - só https, porta 443, sem usuário/senha na URL;
  - host não pode ser interno (localhost, .local, .internal, nome sem ponto);
  - todos os IPs do host precisam ser públicos (nada de 10.x, 127.x,
    169.254.169.254 de metadados, ::1, fc00::/7...);
  - a conexão vai para o IP já validado (`pinned`), sem resolver o nome de
    novo: um DNS que muda de resposta entre a checagem e a conexão (DNS
    rebinding) não leva a requisição para dentro da rede.

O certificado TLS continua sendo conferido contra o nome original (SNI e
Host vão com o nome; só o endereço de conexão é o IP).
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit

BLOCKED_HOST_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home.arpa")


class UnsafeURL(ValueError):
    """URL recusada. A mensagem é curta, em português e segura para o usuário."""


def ip_is_public(ip_text: str) -> bool:
    ip = ipaddress.ip_address(ip_text)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def resolve_host(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


def _literal_ip(host: str) -> str | None:
    try:
        return str(ipaddress.ip_address(host.strip("[]")))
    except ValueError:
        return None


def check_url_syntax(url: str) -> str:
    """Checagem sem rede (serve para validar schema). Devolve o host em minúsculas."""
    try:
        parts = urlsplit((url or "").strip())
        port = parts.port
    except ValueError:
        raise UnsafeURL("URL inválida")
    if parts.scheme != "https":
        raise UnsafeURL("só https é aceito")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host or parts.username or parts.password:
        raise UnsafeURL("URL inválida")
    if port not in (None, 443):
        raise UnsafeURL("porta não permitida")
    literal = _literal_ip(host)
    if literal is not None:
        if not ip_is_public(literal):
            raise UnsafeURL("endereço privado ou de metadados")
        return host
    if host == "localhost" or host.endswith(BLOCKED_HOST_SUFFIXES) or "." not in host:
        raise UnsafeURL("host interno")
    return host


async def resolve_public_ips(url: str, resolver=None) -> tuple[str, list[str]]:
    """Valida a URL e resolve o host. Devolve (host, IPs públicos).

    Recusa se QUALQUER IP do host for interno: um nome que aponta para um IP
    público e um privado ao mesmo tempo também é recusado.
    """
    host = check_url_syntax(url)
    literal = _literal_ip(host)
    if literal is not None:
        return host, [literal]
    try:
        addrs = await (resolver or resolve_host)(host)
    except OSError:
        raise UnsafeURL("host não resolve")
    if not addrs or not all(ip_is_public(a) for a in addrs):
        raise UnsafeURL("endereço privado ou de metadados")
    return host, list(addrs)


def pinned(url: str, ip: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """(url com o IP no lugar do nome, headers, extensions) para o httpx.

    Conecta no IP; o Host e o SNI (e com ele a conferência do certificado)
    continuam com o nome original.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if _literal_ip(host) is not None:
        return url, {}, {}
    netloc_ip = f"[{ip}]" if ":" in ip else ip
    pinned_url = urlunsplit((parts.scheme, netloc_ip, parts.path or "/", parts.query, ""))
    return pinned_url, {"Host": host}, {"sni_hostname": host}
