"""Storage: tipo do arquivo pelo mapa fixo de extensão (SEC-M8), path escapado
(SEC-B16), referência de documento só no formato <tenant>/<nome> (SEC-M11),
teto de 20 MB nas guias (SEC-B18) e parser com limites (SEC-M9)."""

import io
import uuid
import zipfile

import httpx
import pytest

from app.core import document_links, storage
from app.core.config import settings

BASE = "https://proj.supabase.co"


@pytest.fixture
def supa(monkeypatch):
    monkeypatch.setattr(settings, "SUPABASE_URL", BASE)
    monkeypatch.setattr(settings, "SUPABASE_SECRET_KEY", "x")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "/object/sign/" in request.url.path:
            return httpx.Response(200, json={"signedURL": "/object/sign/documents/t/a.pdf?token=1"})
        return httpx.Response(200, json={})

    real = storage.request_with_retry

    async def with_mock_client(method, url, **kw):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await real(method, url, client=c, **kw)

    monkeypatch.setattr(storage, "request_with_retry", with_mock_client)
    return seen


# ── SEC-M8: tipo pelo mapa fixo ──────────────────────────────────────────────

@pytest.mark.parametrize("path,esperado", [
    ("t/a.pdf", "application/pdf"),
    ("t/a.PNG", "image/png"),
    ("t/a.jpeg", "image/jpeg"),
    ("t/a.xml", "text/plain; charset=utf-8"),
    ("t/a.html", "application/octet-stream"),
    ("t/a.svg", "application/octet-stream"),
    ("t/semextensao", "application/octet-stream"),
])
def test_mapa_fixo(path, esperado):
    assert storage.content_type_for(path) == esperado


@pytest.mark.parametrize("declarado", ["text/html", "image/svg+xml", "application/xhtml+xml"])
async def test_upload_ignora_tipo_do_cliente(supa, declarado):
    await storage.upload_bytes("documents", "t/arquivo.pdf", b"%PDF-1.4", declarado)
    assert supa[0].headers["content-type"] == "application/pdf"


async def test_upload_html_disfarcado_vira_octet_stream(supa):
    await storage.upload_bytes("documents", "t/x.html", b"<script>alert(1)</script>", "text/html")
    assert supa[0].headers["content-type"] == "application/octet-stream"


# ── SEC-B16: path escapado ───────────────────────────────────────────────────

async def test_path_escapado_na_url(supa):
    await storage.upload_bytes("documents", "t/a b#c?.pdf", b"%PDF-1.4")
    await storage.get_signed_url("documents", "t/a b#c?.pdf")
    await storage.download_bytes("documents", "t/a b#c?.pdf")
    for req in supa:
        assert req.url.raw_path.decode().endswith("/documents/t/a%20b%23c%3F.pdf")
        assert not req.url.query


async def test_link_de_documento_nao_inline_forca_download(monkeypatch):
    tenant = uuid.uuid4()

    async def fake_sign_many(bucket, paths, ttl=300):
        return {p: f"{BASE}/storage/v1/object/sign/{bucket}/{p}?token=1" for p in paths}

    monkeypatch.setattr(storage, "get_signed_urls", fake_sign_many)

    class Item:
        def __init__(self, f):
            self.file_url = f

    pdf, xml = Item(f"documents/{tenant}/a.pdf"), Item(f"documents/{tenant}/b.xml")
    await document_links.sign_file_urls([pdf, xml], tenant)
    assert "download=" not in pdf.file_url
    assert xml.file_url.endswith("&download=")


# ── SEC-M11: referência só <tenant>/<nome simples> ───────────────────────────

@pytest.mark.parametrize("resto,ok", [
    ("abc123.pdf", True),
    ("a-b_c.1.xlsx", True),
    ("sub/abc.pdf", False),
    ("..", False),
    ("a b.pdf", False),
    ("a%2F..%2Fb.pdf", False),
    ("a.pdf?x=1", False),
    ("", False),
])
def test_object_path_formato_estrito(resto, ok):
    tenant = uuid.uuid4()
    got = document_links.object_path_for(f"documents/{tenant}/{resto}", tenant)
    assert (got == f"{tenant}/{resto}") if ok else got is None


def test_object_path_de_outro_escritorio_recusado():
    a, b = uuid.uuid4(), uuid.uuid4()
    assert document_links.object_path_for(f"documents/{b}/x.pdf", a) is None


# ── SEC-B18: guia com teto de 20 MB ──────────────────────────────────────────

async def test_guia_maior_que_20mb_da_413(client_with_auth_a, monkeypatch):
    from datetime import date, timedelta

    from app.api.v1.endpoints import guias

    monkeypatch.setattr(guias, "GUIA_UPLOAD_MAX_BYTES", 16)
    c, _, cliente, _ = client_with_auth_a
    g = c.post("/api/v1/guias", json={
        "client_id": str(cliente.id), "tipo": "DAS", "competencia": date.today().isoformat(),
        "valor": 10.0, "vencimento": (date.today() + timedelta(days=10)).isoformat(),
    }).json()
    grande = b"%PDF-1.4" + b"0" * 64
    for rota in ("upload-pdf", "upload-comprovante"):
        r = c.post(f"/api/v1/guias/{g['id']}/{rota}", files={"file": ("g.pdf", grande, "application/pdf")})
        assert r.status_code == 413, r.text


async def test_guia_grava_nome_uuid_e_tipo_do_mapa(client_with_auth_a, monkeypatch):
    from datetime import date, timedelta

    gravados = []

    async def fake_upload(bucket, path, data, content_type=None, *, upsert=False):
        gravados.append((bucket, path))
        return path

    monkeypatch.setattr("app.domain.guias.service.upload_bytes", fake_upload)
    c, _, cliente, _ = client_with_auth_a
    g = c.post("/api/v1/guias", json={
        "client_id": str(cliente.id), "tipo": "DAS", "competencia": date.today().isoformat(),
        "valor": 10.0, "vencimento": (date.today() + timedelta(days=10)).isoformat(),
    }).json()
    r = c.post(f"/api/v1/guias/{g['id']}/upload-pdf",
               files={"file": ("../../x <b>.html", b"%PDF-1.4 x", "text/html")})
    assert r.status_code == 200, r.text
    r = c.post(f"/api/v1/guias/{g['id']}/upload-comprovante",
               files={"file": ("foto.svg", b"\x89PNG\r\n\x1a\nabc", "image/svg+xml")})
    assert r.status_code == 200, r.text
    (b1, p1), (b2, p2) = gravados
    import re
    assert b1 == "guides" and re.fullmatch(rf"{g['id']}/guide_[0-9a-f]{{32}}\.pdf", p1)
    assert b2 == "receipts" and re.fullmatch(rf"{g['id']}/receipt_[0-9a-f]{{32}}\.png", p2)


# ── SEC-M9: parser com limites ───────────────────────────────────────────────

def _xlsx_bytes() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.append(["a", 1])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def test_parser_usa_extensao_do_arquivo_salvo(tmp_path):
    from app.services.document_parser import parse_document

    p = tmp_path / "salvo.xlsx"
    p.write_bytes(_xlsx_bytes())
    data, err = await parse_document(str(p), "nome-do-cliente.pdf")
    assert err is None and data["type"] == "excel"


async def test_parser_recusa_zip_bomba(tmp_path, monkeypatch):
    from app.services import document_parser

    monkeypatch.setattr(document_parser, "MAX_UNCOMPRESSED_BYTES", 1000)
    p = tmp_path / "bomba.xlsx"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", b"0" * 5000)
    p.write_bytes(buf.getvalue())
    data, err = await document_parser.parse_document(str(p), "bomba.xlsx")
    assert data is None and "100 MB" in err


async def test_parser_excel_em_modo_somente_leitura(tmp_path, monkeypatch):
    from app.services import document_parser
    import openpyxl

    chamadas = []
    real = openpyxl.load_workbook

    def espia(*a, **k):
        chamadas.append(k)
        return real(*a, **k)

    monkeypatch.setattr(openpyxl, "load_workbook", espia)
    p = tmp_path / "a.xlsx"
    p.write_bytes(_xlsx_bytes())
    data, err = await document_parser.parse_document(str(p), "a.xlsx")
    assert err is None and data["sheets"][0]["rows"][0]["values"] == ["a", "1"]
    assert chamadas and chamadas[0].get("read_only") is True


async def test_parser_pdf_le_no_maximo_50_paginas(tmp_path, monkeypatch):
    from app.services import document_parser

    class Pagina:
        def __init__(self):
            self.lidas = 0

        def extract_text(self):
            self.lidas += 1
            return "x"

    paginas = [Pagina() for _ in range(80)]

    class Pdf:
        pages = paginas

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    import pdfplumber
    monkeypatch.setattr(pdfplumber, "open", lambda *a, **k: Pdf())
    p = tmp_path / "a.pdf"
    p.write_bytes(b"%PDF-1.4")
    data, err = await document_parser.parse_document(str(p), "a.pdf")
    assert err is None and data["total_pages"] == 80
    assert sum(pg.lidas for pg in paginas) == 50


async def test_parser_com_timeout(tmp_path, monkeypatch):
    import time

    from app.services import document_parser

    monkeypatch.setattr(document_parser, "PARSE_TIMEOUT_S", 0.05)
    monkeypatch.setattr(document_parser, "_parse_text_sync", lambda path: time.sleep(0.5))
    p = tmp_path / "a.txt"
    p.write_text("oi")
    data, err = await document_parser.parse_document(str(p), "a.txt")
    assert data is None and "tempo" in err
