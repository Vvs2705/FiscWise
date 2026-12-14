# Homologação da NFS-e nacional (produção restrita)

Objetivo: provar, com um certificado e-CNPJ A1 real, que o FiscWise emite,
consulta e cancela NFS-e no Sistema Nacional **antes** de ligar o módulo para
qualquer escritório. Durante todo este roteiro a produção continua com
`NFSE_PROVIDER: "mock"` e a flag do módulo desligada (GER-01): a tela de notas
fiscais não aparece para ninguém.

A produção restrita é o ambiente de testes do governo: as notas emitidas lá
**não têm valor fiscal**. O roteiro de linha de comando recusa rodar em
produção.

## O que o código já faz (Lote N1)

- **Convênio do município (NFS-01).** Antes de montar a DPS, o FiscWise consulta
  o convênio do município na API de Parâmetros Municipais do ADN
  (`https://adn[.producaorestrita].nfse.gov.br/parametrizacao/{código IBGE}/convenio`).
  Só emite quando `aderenteAmbienteNacional = 1` e `aderenteEmissorNacional = 1`.
  Município sem convênio (404), conveniado com sistema próprio
  (`aderenteEmissorNacional = 0`) ou sem a informação (`-1`) é bloqueado com a
  mensagem "a nota desse município é emitida no sistema da prefeitura", sem
  enviar nada (decisão D-14: só o emissor próprio do padrão nacional). Se o ADN
  estiver fora do ar, a emissão volta para a fila e tenta de novo. O resultado
  fica 6 horas em cache por município (`NFSE_CONVENIO_CACHE_SEGUNDOS`).
- **Versão da DPS por ambiente (NFS-02).** Desde 08/12/2026 a produção tem dois
  endpoints: `/SefinNacional` (leiaute 1.01, NT 004 + NT 007, mantido na
  transição) e `/v2` (só 1.02, NT 009). A produção restrita tem um endpoint só e
  já está na 1.02. Padrão do FiscWise:

  | Ambiente | Variável | Padrão | Endpoint |
  |---|---|---|---|
  | Produção | `NFSE_VERSAO_DPS_PRODUCAO` | `1.01` | `https://sefin.nfse.gov.br/SefinNacional` (com `1.02`: `NFSE_SEFIN_URL_PRODUCAO_V102`, padrão `https://sefin.nfse.gov.br/v2`) |
  | Produção restrita | `NFSE_VERSAO_DPS_RESTRITA` | `1.02` | `https://sefin.producaorestrita.nfse.gov.br/API/SefinNacional` |

  O grupo IBSCBS (IBS/CBS) só vai na 1.02; na 1.01 de produção ele dá a
  rejeição E1235, então é omitido com aviso. A partir da competência
  01/01/2027 a DPS 1.02 sem IBS/CBS é recusada antes do envio; a 1.01 sai com
  aviso para migrar. O cancelamento segue a mesma versão.
- **Esquema 1.02.** O XSD 1.01 vem no pacote `nfelib`. O XSD 1.02 oficial ainda
  não está em pacote nenhum: sem ele, a DPS 1.02 **não sai** ("o esquema oficial
  da versão 1.02 não está instalado"). O passo 2 instala.

## 1. Escolher o certificado (pendente com você)

Use um e-CNPJ **A1** (.pfx) ICP-Brasil dentro da validade, de uma de duas
origens:

- **Da V-STACK**: a empresa emite notas de teste em nome próprio. É o caminho
  mais simples.
- **De um cliente piloto**: precisa da autorização por escrito do cliente para
  usar o certificado dele em testes.

O município do CNPJ precisa usar o Emissor Nacional. Confira no passo 3 antes
de qualquer emissão. O certificado fica só no seu computador: nada deste
roteiro sobe para o banco, o cofre ou o Cloud Run, e nada vai para o
repositório (que é público).

## 2. Instalar o esquema 1.02 (uma vez)

1. Baixe o pacote **"Esquemas XSD v1.02"** na página
   [Documentação Atual](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual)
   do Portal NFS-e (arquivo `esquemas-xsd-v1.02-AAAAMMDD.zip`).
2. Descompacte os `.xsd` em `backend/app/domain/nfse_nacional/esquemas_v1_02/`.
   Precisam ficar lá, entre outros, `DPS_v1.02.xsd`, `pedRegEvento_v1.02.xsd`,
   `tiposComplexos_v1.02.xsd`, `tiposSimples_v1.02.xsd` e
   `xmldsig-core-schema.xsd`.
3. Rode `pytest tests/test_nfse_n1_convenio_versao.py` para conferir que nada
   quebrou. Os esquemas são públicos e podem ir para o repositório num PR
   próprio ("NFS-03: esquemas oficiais 1.02"), para o servidor ter os mesmos
   arquivos. Outra opção é apontar `NFSE_XSD_DIR_V102` para a pasta onde eles
   estão.

Se preferir homologar primeiro na 1.01, use `NFSE_VERSAO_DPS_RESTRITA=1.01`,
mas a produção restrita já recebeu o release 3 da NT 009 e pode recusar a 1.01.

## 3. Testar a conexão e o convênio

No PC, dentro de `backend/` com o ambiente Python do projeto
(`NFSE_AMBIENTE` vazio ou `producao_restrita`):

```
python -m app.domain.nfse_nacional.homologacao conexao --pfx C:\caminho\empresa.pfx --municipio <código IBGE>
```

A senha do certificado é pedida no terminal e não aparece na tela. Esperado:

- `"ok": true` e "Conexão aceita: o Sistema Nacional NFS-e reconheceu o
  certificado";
- `"versao_leiaute": "1.02"`;
- `"convenio": {"pode_emitir": true, ...}`.

Se vier `pode_emitir: false`, o município não usa o Emissor Nacional: troque
de CNPJ. Se o certificado for recusado, confira se é A1 ICP-Brasil, se está na
validade e se o .pfx tem a cadeia completa.

## 4. Emitir, consultar e cancelar uma nota de teste

```
python -m app.domain.nfse_nacional.homologacao emitir --pfx ... --municipio <IBGE> --im <inscrição municipal> --servico <cTribNac, ex. 010701> --regime simples --numero 1 --salvar-xml nota1.xml
```

- `--numero` precisa ser novo a cada emissão (série 900, só de homologação).
- `--servico`: prefira o código de tributação nacional com 6 dígitos (item,
  subitem e desdobro). Com o item da LC 116 (ex. `01.07`) o desdobro vira
  `01` e a saída avisa.
- Para testar IBS/CBS na 1.02, acrescente
  `--ibscbs "{\"cst\":\"000\",\"cclasstrib\":\"000001\",\"cindop\":\"<6 dígitos>\",\"ind_dest\":\"0\"}"`
  com os códigos que o contador indicar (tabela cIndOp no Anexo C e
  cClassTrib da Reforma).

Esperado: `"status": "issued"`, com `protocol` (a chave de acesso de 50
posições) e `numero`. Depois:

```
python -m app.domain.nfse_nacional.homologacao consultar --pfx ... --chave <chave>
python -m app.domain.nfse_nacional.homologacao cancelar  --pfx ... --chave <chave>
```

Esperado: `issued` na consulta e `cancelled` no cancelamento.

Anote cada rejeição (código e descrição) na tabela abaixo. Rejeição de regra de
negócio (código diferente de E1235) quase sempre é dado do emissor: inscrição
municipal, código do serviço, alíquota ou regime. E1235 é falha de esquema:
mande o XML e a mensagem para a thread de NFS-e corrigir a montagem.

| Data | Município | Versão | Passo | Resultado | Rejeição |
|---|---|---|---|---|---|
| | | | | | |

## 5. Ligar o módulo, município por município

Só depois dos passos 3 e 4 verdes no município:

1. Cloud Run (`cloudrun.env.yaml` ou Secret Manager, pelo `DEPLOY.md`):
   `NFSE_PROVIDER: "nacional"` e `NFSE_AMBIENTE: "producao_restrita"` primeiro;
   `producao` só depois de uma rodada completa em restrita com o certificado
   do escritório.
2. Front: build com `VITE_MODULOS_EM_HOMOLOGACAO=true` só no ambiente de teste.
   Em produção o módulo continua fora do menu até a decisão de liberar.
3. Produção começa na 1.01 (`NFSE_VERSAO_DPS_PRODUCAO=1.01`). Para passar para a
   1.02: instalar o esquema 1.02 (passo 2), trocar para `1.02` (vai para o
   endpoint `/v2`) e repetir os passos 3 e 4 em restrita. A NT 009 recomenda a
   adequação até 01/01/2027; o desligamento do endpoint 1.01 ainda não tem data.
4. A trava do convênio continua ligada (`NFSE_VERIFICAR_CONVENIO=true`):
   escritório de município fora do Emissor Nacional vê a mensagem clara e
   nenhuma DPS sai.

## Fontes

- Portal NFS-e, "Releases 1, 2 e 3 da Nota Técnica 009 são disponibilizadas em
  Ambiente de Produção" (08/12/2026): endpoints `/v2` só aceitam a 1.02; os
  antigos seguem na 1.01 durante a transição.
- Portal NFS-e, "APIs - Prod. Restrita e Produção": endereços da Sefin, do ADN
  e da API de Parâmetros Municipais (`/parametrizacao`).
- Portal NFS-e, "Documentação Atual": esquemas XSD 1.01 e 1.02 e Anexo I.
- Manual dos Contribuintes, Emissor Público Nacional (API): rota
  "GET /parametros_municipais/{codigoMunicipio}/convenio", servida no ADN em
  `/parametrizacao/{codigoMunicipio}/convenio`.
