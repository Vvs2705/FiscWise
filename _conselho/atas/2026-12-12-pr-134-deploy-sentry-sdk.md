# Ata do Conselho — PR #134: sentry-sdk abaixo da 3.0 para destravar o deploy do backend

- **Data:** 2026-12-12
- **Modo:** B
- **Projeto / repositório:** Vvs2705/FiscWise · **PR:** #134
- **Pedido literal:** "Corrija como for melhor sobre CPF e CNPJ" (dono, 12/12). O deploy do PR #133, que traz essa correção,
  falhou, e este PR é o que falta para ela entrar no ar.
- **Estado:** APROVADA

## 1. Triagem
SEGUIR: no deploy de 12/12 a revisão nova do Cloud Run não subiu ("failed to start and listen on port 8000"). A revisão
anterior continua no ar. A causa é que `sentry-sdk[fastapi]>=2.0.0` instalou a 3.1.0 (no build de 21/11 era a 2.75.0), e essa
versão recusa `profiles_sample_rate` em `app/main.py` (`TypeError: Unknown option`); com `SENTRY_DSN` em produção, o boot cai.
A única mudança neste PR é o limite `<3` no requirements.

## 2–4. Pareceres (independentes)
- Técnico: reproduziu a queda com a 3.1.0. Com `<3` (2.78.0), aparece "Sentry initialized", `/live` responde 200 e o
  `pip check` passa limpo. O único uso do Sentry é o de `app/main.py`. A 3.x também remove `send_default_pii`.
- Produto: nada muda para o contador, o monitoramento de erros continua e o PR destrava a máscara do PR #133. Segue a regra
  do ESTADO.md sobre saltos de versão maior.
- Produtor: o diff tem 1 arquivo e 1 linha mais comentário, e o commit e a descrição explicam a causa e a verificação.
- Fica para a próxima rodada (não bloqueia): migrar para a sentry-sdk 3.x, tirando `profiles_sample_rate` e
  `send_default_pii`, revendo a política de PII e o extra `[fastapi]`; registrar a pendência no ESTADO.md; e conferir
  no Cloud Run que a revisão nova subiu.

## 6. Votos (Modo B — revisão do PR)
Commit revisado: d0ed35d

| Diretor | Voto | Motivo / evidência |
|---|---|---|
| diretor-tecnico | APROVA | erro reproduzido com a 3.1.0; com <3 a API sobe e /live responde 200 |
| diretor-produto | APROVA | sem efeito para o contador; Sentry mantido; destrava a máscara do #133 |
| produtor | APROVA | escopo mínimo; motivo e verificação descritos |

**Veredito final:** APROVADO
