# Plano: cobrança única do Mercado Pago de Preferences para Orders (PLA-08)

Status: **plano, nada mudou no fluxo.** O checkout de hoje continua como está até
alguém executar este roteiro e o dono aprovar. Escrito em 14/12/2026 (Lote B).

## 1. O que existe hoje

Arquivo único de integração: `backend/app/services/mercadopago.py` (httpx direto,
sem SDK). Chamadas à API do Mercado Pago:

| Uso no FiscWise | Endpoint de hoje | Muda neste plano? |
| --- | --- | --- |
| Ciclos pré-pagos (trimestral, semestral, anual; Pix ou cartão até 6x) e anual da oferta de reconquista | `POST /checkout/preferences` (`criar_cobranca_unica`, `montar_preference`) | **Sim**, é o alvo |
| Conferir o pagamento único no webhook | `GET /v1/payments/{id}` (`obter_pagamento`) | Só se a Orders passar a avisar pela ordem (ver passo 2) |
| Mensal recorrente no cartão | `POST/GET/PUT /preapproval` | Não: assinatura fica fora |
| Cobrança do mês | `GET /authorized_payments/{id}` | Não |

Regras que a troca tem de manter (todas com teste hoje):

- valor sempre calculado no servidor (`app/core/pricing.py`) e conferido no
  webhook contra `valores_aceitos` + oferta vigente (SEC-B8, SEC-B9);
- só `currency_id == "BRL"`; valor zero ou ausente é divergente;
- `external_reference = <id da assinatura>|<plano>|<ciclo>[|<id da oferta>]`;
- aviso duplicado aplica uma vez (`_aplicar_uma_vez`), estorno suspende,
  contrato manual nunca muda (`_RevisaoManual`);
- webhook com assinatura HMAC (`validar_assinatura_webhook`) e reconciliação no
  gateway, nunca pelo corpo do aviso.

Testes que cobrem esse fluxo: `tests/test_mercadopago.py`,
`test_mp_troca_e_duplicados.py`, `test_mp_webhook_retry.py`,
`test_oferta_reconquista.py`, `test_plan_enforcement.py`,
`test_cobranca_planos_lote_b.py`.

## 2. Antes de escrever código (conferir, não presumir)

Conferir na documentação oficial do Mercado Pago (developers) e anotar aqui, com
a data da consulta:

1. Se a API de Orders atende o **Checkout Pro** (página hospedada, sem cartão
   passando pelo nosso servidor) ou só o checkout transparente. O FiscWise não
   pode receber dado de cartão (`_CAMPOS_CARTAO` em `billing.py`): se a Orders
   exigir tokenizar cartão no nosso front, a troca muda o escopo PCI e volta
   para o dono decidir.
2. Equivalentes de: `external_reference`, `notification_url`, vencimento do
   link (`expiration_date_to`, usado na oferta), parcelas máximas e meio de
   pagamento excluído (Pix só no Pix, cartão até 6x).
3. Qual tópico de webhook chega (`order` ou `payment`) e qual `data.id` entra
   no manifesto assinado.
4. Se o painel do Mercado Pago da conta FiscWise já tem a Orders liberada e se
   existe prazo de descontinuação das Preferences (sem prazo oficial, não há
   pressa: este plano fica na fila).

## 3. Roteiro de troca (quando o passo 2 confirmar)

1. **Adaptador novo, mesmo contrato.** Em `mercadopago.py`, `criar_cobranca_unica`
   ganha a montagem da ordem ao lado de `montar_preference`, devolvendo o mesmo
   `{"tipo", "id", "init_point"}`. Nenhuma mudança em `billing.py` nem no front.
2. **Chave de configuração**, desligada por padrão (ex.: `MP_COBRANCA_UNICA_API`
   = `preferences` | `orders` em `config.py`). Troca e volta sem deploy de código.
3. **Webhook.** Se a Orders avisar por `order`, acrescentar o processador em
   `processadores` (`billing.py`) que lê a ordem, acha o pagamento e chama a
   mesma conferência de `_processar_pagamento_avulso`. Manter `payment` ativo
   durante a transição: links de Preferences já emitidos continuam pagáveis.
4. **Testes primeiro** (TDD): espelhar cada teste de cobrança única para a ordem
   (valor, moeda, oferta vencida, duplicado, estorno, contrato manual) com o
   gateway falso.
5. **Homologação** no sandbox, seguindo `HOMOLOGACAO_MERCADO_PAGO.md`: Pix,
   cartão 1x e 6x, anual da oferta, estorno, aviso repetido.
6. **Virada**: ligar a chave em produção, acompanhar `billing_webhook_events`
   (`error_message` com "Para revisão manual") por um ciclo de cobrança; só
   então remover o caminho das Preferences.

## 4. Riscos

- Escopo de cartão (passo 2.1): a troca não pode trazer dado de cartão ao servidor.
- Dois formatos de aviso na transição: a idempotência por recurso + status
  (`_aplicar_uma_vez`) tem de valer também para a ordem.
- Preço e regras comerciais não mudam neste trabalho; qualquer mudança de preço,
  parcela ou desconto é decisão do dono.

## 5. Fora de escopo

A assinatura mensal (`/preapproval`). A migração dela, se um dia existir, é outro
plano.
