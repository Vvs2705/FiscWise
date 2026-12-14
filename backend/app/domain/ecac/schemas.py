import uuid
from datetime import date, datetime
from typing import Optional, List, Any, Dict
from pydantic import BaseModel, ConfigDict, Field, model_validator

class EcacProxyCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    client_id: Optional[uuid.UUID] = None
    outorgante_cpf_cnpj: str = Field(..., min_length=11, max_length=14)
    outorgante_nome: Optional[str] = Field(None, max_length=255)
    procurador_cpf: str = Field(..., min_length=11, max_length=11)
    tipo: Optional[str] = Field("e-CAC", max_length=50)
    servicos_autorizados: Optional[List[str]] = []
    data_inicio: Optional[date] = None
    data_validade: Optional[date] = None


class EcacProxyUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    outorgante_cpf_cnpj: Optional[str] = Field(None, min_length=11, max_length=14)
    outorgante_nome: Optional[str] = Field(None, max_length=255)
    procurador_cpf: Optional[str] = Field(None, min_length=11, max_length=11)
    tipo: Optional[str] = Field(None, max_length=50)
    servicos_autorizados: Optional[List[str]] = None
    data_inicio: Optional[date] = None
    data_validade: Optional[date] = None
    status: Optional[str] = Field(None, max_length=20)


class EcacProxyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    client_id: Optional[uuid.UUID]
    outorgante_cpf_cnpj: str
    outorgante_nome: Optional[str]
    procurador_cpf: str
    tipo: Optional[str]
    servicos_autorizados: Optional[List[str]]
    data_inicio: Optional[date]
    data_validade: Optional[date]
    status: str
    ultima_verificacao: Optional[datetime]
    created_at: datetime


class EcacFiscalSituationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    client_id: Optional[uuid.UUID]
    cpf_cnpj: str
    status_geral: Optional[str]
    pendencias: Optional[List[Any]]
    debitos: Optional[List[Any]]
    certidao_status: Optional[str]
    certidao_validade: Optional[date]
    consultado_em: datetime
    raw_response: Optional[Dict[str, Any]] = Field(default=None, exclude=True)
    # True quando a consulta foi feita pelo provider simulado (mock) ou no
    # ambiente de demonstração do SERPRO (trial): nada disso é dado oficial.
    simulated: bool = False
    # Relatório oficial do SITFIS (PDF) disponível em /relatorio.
    tem_relatorio: bool = False
    # Texto para a tela quando a consulta não pôde ser feita (ex.: sem procuração).
    aviso: Optional[str] = None

    @model_validator(mode="after")
    def _derive_simulated(self) -> "EcacFiscalSituationResponse":
        raw = self.raw_response or {}
        self.simulated = raw.get("provider") == "mock" or bool(raw.get("simulado"))
        self.tem_relatorio = bool(raw.get("relatorio_pdf_base64"))
        self.aviso = raw.get("aviso") if isinstance(raw.get("aviso"), str) else None
        return self


class SerproCredencialEntrada(BaseModel):
    """Cadastro das credenciais do SERPRO (ECAC-02). Chave e segredo vazios na
    troca mantêm os atuais; nunca voltam na resposta."""

    consumer_key: Optional[str] = Field(default=None, max_length=200)
    consumer_secret: Optional[str] = Field(default=None, max_length=200)
    certificado_id: uuid.UUID
    contratante_cnpj: str = Field(min_length=14, max_length=18)
    autor_pedido_cnpj: str = Field(min_length=14, max_length=18)

    def __repr__(self) -> str:  # nunca expor segredo em log/traceback
        return f"SerproCredencialEntrada(certificado_id={self.certificado_id})"


class SerproCredencialResumo(BaseModel):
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


class SerproTesteResultado(BaseModel):
    ok: bool
    mensagem: str
