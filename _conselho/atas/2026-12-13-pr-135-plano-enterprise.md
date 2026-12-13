# Ata do Conselho — PR #135: o sistema reconhece o plano Enterprise

- **Data:** 2026-12-13
- **Modo:** B (duas rodadas)
- **Projeto / repositório:** Vvs2705/FiscWise · **PR:** #135
- **Pedido literal:** "Se as correções passarem pelo conselho siga automaticamente com a publicação." (dono, 13/12, tarefa "Deixar o FiscWise pronto para vender")
- **Estado:** APROVADA

## 1. Triagem
SEGUIR: o slug `enterprise` não estava em `_PLAN_RANK` (rank 0 = sem plano, conta só leitura, sem chat e sem PDF), o admin
`set-plan-by-email` recusava `enterprise` e o front tratava Enterprise como Gratuito na calculadora.

## 2–4. Pareceres
- 1ª rodada: técnico REPROVA (2 bloqueantes), produto e produtor APROVAM COM RESSALVAS.
  - B1: `POST /billing/subscription` deixava o dono gravar qualquer `plan_id`; com o Enterprise reconhecido viraria escalada.
  - B2: ativar o contrato mantinha o id da recorrência do Mercado Pago; um aviso antigo podia suspender o contrato.
  - Ressalvas: cancelamento em um clique derrubava o contrato; estorno antigo suspendia; cadastro dava teste de Enterprise.
- Correções (commit fd93d65): rota removida; vínculo com o MP zerado e recusa se houver cobrança viva; 409 no cancelamento de
  contrato manual e tela sem Cancelar/Trocar; estorno não suspende contrato manual; cadastro só com plano com preço. Testes novos.
- 2ª rodada: técnico, produto e produtor APROVAM. CI verde (backend, frontend, e2e, segurança).

## 5. Fica para a próxima rodada (não bloqueia)
- `POST /billing/checkout` ainda aceita contrato manual (só a tela esconde); corrida checkout × ativação pelo admin.
- Rebaixar pelo admin não encerra o contrato manual; troca de plano pelo admin só vai para o log (sem `audit_events`).
- `trial_ends_at` antigo fica na assinatura do contrato.

## 6. Votos (2ª rodada)
| Diretor | Voto |
|---|---|
| diretor-tecnico | APROVA |
| diretor-produto | APROVA |
| produtor | APROVA |

**Veredito final:** APROVADO
