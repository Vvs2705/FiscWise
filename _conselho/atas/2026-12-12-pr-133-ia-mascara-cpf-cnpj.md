# Ata do Conselho — PR #133: CPF/CNPJ mascarados em toda chamada à IA, inclusive no chat

- **Data:** 2026-12-12
- **Modo:** B
- **Projeto / repositório:** Vvs2705/FiscWise · **PR:** #133
- **Pedido literal:** "Corrija como for melhor sobre CPF e CNPJ" (dono, 12/12), com o Conselho validando e aplicando sem a
  revisão dele.
- **Estado:** APROVADA

## 1. Triagem
SEGUIR: o chat fiscal mandava à OpenAI a mensagem, o histórico, os trechos do RAG e o contexto de simulação sem mascarar CPF/CNPJ
(só algumas funções mascaravam). Correção no ponto único `_call_openai` (`backend/app/services/ai_fiscal.py`), que agora mascara
cópias de todas as mensagens, com CNPJ numérico, CNPJ alfanumérico pontuado e CPF, com e sem pontuação. Sem banco, migração ou
variável de ambiente. Merge publica o backend (Cloud Run) e o frontend (Cloudflare Pages).

## 2–4. Pareceres (independentes)
- Ciclo 1 (d6e051a): 3 × APROVA. Técnico rodou `tests/unit` (118) e 30 casos de falso positivo (valores, datas, CNAE, CEP,
  telefone); ruff sem aviso novo no código de produção. Os 5 testes novos falham sem a correção e passam com ela; suíte do backend
  803 passando, 2 pulados.
- O CI falhou em "Security Scans" por um aviso crítico novo do `cross-spawn` no `npm audit` do frontend, sem relação com o diff.
  Ciclo 2 (b87ae9a): `npm audit fix` sem `--force`, só `frontend/package-lock.json`; todas as entradas alteradas são `dev: true`,
  nenhum salto de versão maior em pacote existente; audit crítico 0; lint, type-check, vitest 162 e build ok. Segue a regra do
  ESTADO.md ("CVE alto sobe na hora").
- Não bloqueantes (próxima rodada): avisar no `_SYSTEM_PROMPT` que CPF/CNPJ chegam mascarados; `str(result)[:500]` corta antes de
  mascarar; CNPJ alfanumérico sem pontuação e números separados por espaço não são mascarados; 4 avisos moderados do npm pedem
  upgrade maior do vite-plugin-pwa; atualizar o texto do FAQ do site sobre a máscara e o item #30 de COMPLIANCE-40-juridico.md.

## 6. Votos (Modo B — revisão do PR)
Commit revisado: b87ae9a6db57f869fea2140f0bd18925148892ec

| Diretor | Voto | Motivo / evidência |
|---|---|---|
| diretor-tecnico | APROVA | máscara única em `_call_openai`; testes novos e suíte verdes; lock só com ferramentas de dev; frontend ok |
| diretor-produto | APROVA | dado do cliente protegido em todo envio à IA; dependências sem efeito no app do contador |
| produtor | APROVA | escopo do pedido; commit de dependências isolado e explicado, necessário para o CI |

**Veredito final:** APROVADO
