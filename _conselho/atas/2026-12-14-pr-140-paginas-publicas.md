# Ata do Conselho — PR #140: páginas públicas só prometem o que o sistema faz (Lote S)

- **Data:** 2026-12-14
- **Modo:** B (uma rodada, ajustes aplicados em seguida)
- **Projeto / repositório:** Vvs2705/FiscWise · **PR:** #140
- **Itens:** SITE-02, SITE-03, PUB-01, PUB-02, PUB-03, PUB-04, PUB-06 (documento único de correções, Lote S)
- **Estado:** APROVADA COM AJUSTES (ajustes feitos no commit seguinte à revisão)

## Pareceres
- Conferido contra o código: cofre A1 com AES-256-GCM, registro de cada uso e sem download (`domain/certificados/cofre.py`); destaque dos que vencem em 30 dias (`endpoints/focus.py`). Contraste do CTA da FAQ 5,76:1 (claro) e 6,93:1 (escuro).
- Ajuste 1 (produto): Termos e Privacidade diziam "alerta de validade" para o A3; não há alerta, só o destaque no painel. Trocado. Nenhum prazo, canal ou cláusula alterado (D-07).
- Ajuste 2 (técnico): o e2e do "Voltar" abria /termos por carga completa e não passava pelo `navigate(-1)`. Agora chega por link e volta ao /login.

## Fica para depois (não bloqueia)
- Privacidade diz que o A1 é usado "para emitir notas fiscais"; a emissão ainda está em homologação. Texto jurídico: fica para a revisão do advogado (D-07).

## Votos
| Diretor | Voto |
|---|---|
| diretor-tecnico | APROVA COM AJUSTE (e2e do Voltar) |
| diretor-produto | APROVA COM AJUSTE ("alerta" nos textos legais) |
| produtor | APROVA |
