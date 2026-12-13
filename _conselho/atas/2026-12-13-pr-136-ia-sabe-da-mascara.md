# Ata do Conselho — PR #136: o prompt da IA explica os marcadores de CPF/CNPJ

- **Data:** 2026-12-13
- **Modo:** B (duas rodadas)
- **Projeto / repositório:** Vvs2705/FiscWise · **PR:** #136
- **Pedido literal:** "Se as correções passarem pelo conselho siga automaticamente com a publicação." (dono, 13/12, tarefa "Deixar o FiscWise pronto para vender")
- **Estado:** APROVADA

## 1. Triagem
SEGUIR: desde o #133 a IA recebe `[CPF_MASCARADO]`/`[CNPJ_MASCARADO]`, mas o prompt não explicava; ela podia pedir o número.

## 2–4. Pareceres
- 1ª rodada: APROVA nos três papéis, com 2 ajustes de texto (a máscara também pega telefone/PIS de 11 dígitos; conferir no
  cadastro ou no documento original). Ajustes feitos no commit 30c21fb.
- 2ª rodada: APROVA nos três papéis. O prompt não casa com nenhuma regex da máscara. CI verde.

## 6. Votos (2ª rodada)
| Diretor | Voto |
|---|---|
| diretor-tecnico | APROVA |
| diretor-produto | APROVA |
| produtor | APROVA |

**Veredito final:** APROVADO
