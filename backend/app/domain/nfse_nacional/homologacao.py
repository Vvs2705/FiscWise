"""Roteiro de homologação da NFS-e nacional na produção restrita (NFS-03).

Roda no computador de quem homologa, com o certificado A1 (.pfx) local; nada
passa pelo banco, pelo cofre nem pelo Cloud Run. Só fala com a produção
restrita (sem valor fiscal): recusa rodar com NFSE_AMBIENTE=producao.

Uso (a partir de ``backend/``; a senha do .pfx é pedida no terminal):

    python -m app.domain.nfse_nacional.homologacao conexao --pfx C:/certs/empresa.pfx --municipio 3550308
    python -m app.domain.nfse_nacional.homologacao emitir  --pfx ... --municipio 3550308 \\
        --im 123456 --servico 01.07.01 --regime simples --numero 1
    python -m app.domain.nfse_nacional.homologacao consultar --pfx ... --chave <chave de 50>
    python -m app.domain.nfse_nacional.homologacao cancelar  --pfx ... --chave <chave de 50>

O passo a passo completo está em ``docs/audit/HOMOLOGACAO_NFSE_NACIONAL.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import getpass
import json
import os
import sys
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization

from app.core.config import settings
from app.domain.nfse_nacional.dps import TZ_BR

SERIE_HOMOLOGACAO = "900"


def _material(caminho_pfx: str) -> Any:
    from app.domain.certificados.cofre import MaterialCertificado
    from app.domain.certificados.validacao import abrir_pkcs12, conferir

    conteudo = Path(caminho_pfx).read_bytes()
    senha = os.environ.get("NFSE_PFX_SENHA") or getpass.getpass("Senha do certificado: ")
    dados = conferir(conteudo, senha)
    chave, cert, cadeia = abrir_pkcs12(conteudo, senha)
    return MaterialCertificado(
        certificado_id=None,  # type: ignore[arg-type]
        documento=dados.documento,
        cert_pem=cert.public_bytes(serialization.Encoding.PEM),
        chave_pem=chave.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ),
        cadeia_pem=b"".join(c.public_bytes(serialization.Encoding.PEM) for c in cadeia),
    )


def _mostrar(titulo: str, dados: dict) -> None:
    seguro = {k: v for k, v in dados.items() if k != "xml"}
    if dados.get("xml"):
        seguro["xml"] = f"<{len(dados['xml'])} caracteres; use --salvar-xml para gravar>"
    print(f"\n== {titulo} ==")
    print(json.dumps(seguro, ensure_ascii=False, indent=2, default=str))


async def _rodar(args: argparse.Namespace) -> int:
    from app.domain.invoices.providers.nfse_nacional import NfseNacionalProvider

    if (settings.NFSE_AMBIENTE or "").lower() == "producao":
        print("Recusado: este roteiro só roda na produção restrita (NFSE_AMBIENTE=producao_restrita).")
        return 2
    from app.domain.certificados.validacao import CertificadoInvalido

    try:
        material = _material(args.pfx)
    except (OSError, CertificadoInvalido) as exc:
        print(f"Certificado não pôde ser usado: {exc}")
        return 1
    cnpj = args.cnpj or material.documento
    provider = NfseNacionalProvider()

    if args.comando == "conexao":
        res = await provider.testar_conexao(material, {"cnpj": cnpj, "municipio_ibge": args.municipio})
        _mostrar("Conexão e convênio", res)
        return 0 if res.get("ok") else 1

    if args.comando == "emitir":
        dados = {
            "cnpj_emissor": cnpj,
            "inscricao_municipal": args.im,
            "municipio_ibge": args.municipio,
            "regime_tributario": args.regime,
            "cod_servico_lc116": args.servico,
            "aliquota_iss": args.aliquota,
            "retencao_iss": False,
            "competencia": dt.datetime.now(TZ_BR).date(),
            "valor_servico": args.valor,
            "descricao_servico": "Nota de homologação do FiscWise na produção restrita, sem valor fiscal.",
            "serie_dps": args.serie,
            "numero_dps": str(args.numero),
        }
        if args.ibscbs:
            dados["ibscbs"] = json.loads(args.ibscbs)
        res = await provider.emit(dados, material)
        _mostrar("Emissão", res)
        if res.get("xml") and args.salvar_xml:
            Path(args.salvar_xml).write_text(res["xml"], encoding="utf-8")
            print(f"XML gravado em {args.salvar_xml}")
        return 0 if res.get("status") == "issued" else 1

    if args.comando == "consultar":
        res = await provider.query_status(args.chave, material)
        _mostrar("Consulta", res)
        return 0 if res.get("status") == "issued" else 1

    if args.comando == "cancelar":
        res = await provider.cancel(
            args.chave, "Cancelamento de nota emitida em teste de homologação", material, codigo_motivo="1"
        )
        _mostrar("Cancelamento", res)
        return 0 if res.get("status") == "cancelled" else 1
    return 2


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Homologação da NFS-e nacional (produção restrita).")
    sub = p.add_subparsers(dest="comando", required=True)
    for nome in ("conexao", "emitir", "consultar", "cancelar"):
        s = sub.add_parser(nome)
        s.add_argument("--pfx", required=True, help="Caminho do certificado A1 (.pfx/.p12)")
        s.add_argument("--cnpj", help="CNPJ do emissor (padrão: o do certificado)")
        if nome in ("conexao", "emitir"):
            s.add_argument("--municipio", required=True, help="Código IBGE do município (7 dígitos)")
        if nome == "emitir":
            s.add_argument("--im", default="", help="Inscrição municipal")
            s.add_argument("--servico", required=True, help="cTribNac (6 dígitos) ou item da LC 116")
            s.add_argument("--regime", default="simples", help="mei | simples | lucro_presumido | lucro_real")
            s.add_argument("--aliquota", default="2", help="Alíquota do ISS em %% (ignorada no MEI)")
            s.add_argument("--valor", default="1.00")
            s.add_argument("--serie", default=SERIE_HOMOLOGACAO)
            s.add_argument("--numero", type=int, required=True, help="Número da DPS, novo a cada emissão")
            s.add_argument("--ibscbs", help='JSON: {"cst":"000","cclasstrib":"000001","cindop":"...","ind_dest":"0"}')
            s.add_argument("--salvar-xml", dest="salvar_xml", help="Arquivo para gravar o XML da NFS-e")
        if nome in ("consultar", "cancelar"):
            s.add_argument("--chave", required=True, help="Chave de acesso da NFS-e (50 posições)")
    return asyncio.run(_rodar(p.parse_args(argv)))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
