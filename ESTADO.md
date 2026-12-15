---
projeto: FiscWise
repo: Vvs2705/FiscWise
conferido_em: 2026-11-22
---

# ESTADO — FiscWise

## Onde paramos
- A auditoria de segurança, LGPD e consumidor (40 itens) foi aplicada e está na `main`; o redesign do login, do menu e do painel (PR #131) também entrou hoje.
- Pagamento real pelo Mercado Pago, backup diário do banco e teste grátis de 14 dias estão configurados e documentados.
- Lote S do documento único de correções (14/12/2026): FAQ pública, preços, Termos, Privacidade, README, landing e 404 descrevem o produto como ele é (cofre A1 cifrado, A3 só cadastrado, destaque dos certificados que vencem em 30 dias, nota fiscal "ainda não"); e2e 360×740 nas rotas públicas. A página do FiscWise no site V-STACK foi corrigida no repositório `vstack-site-v2` (SITE-01).
- Lote E do documento único (14/12/2026, PR #146): notas seguras de senhas retiradas (só exportar e apagar; logout apaga `fw_secure_*`); registrar aparelho offline exige login de menos de 5 min ou senha (claim `auth_time`), logout revoga o aparelho no servidor e aparelho novo manda e-mail; cache offline sem conta, certificados e portal, validade 24 h; service worker só com sessão, após o load.
- Lote I do documento único (14/12/2026, PRs #150 e #153): Foco de hoje ordenado por regra (risco, prazo, cliente; nada de "IA prioriza") com "Ordenar por"; certificado com até 15 dias é crítico no Foco, no painel e no selo do cofre (16 a 30 dias, atenção); painel sem pontuação de risco (só contagens reais) e com card "Primeiros passos" (`GET /focus/first-steps`); Certificados em abas "Cofre A1" e "Vencimentos". O aviso por e-mail de certificado é o N4 (CER-03, abaixo). O roteiro de gravação do Minicurso ainda clica em "Novo certificado" (agora "Registrar vencimento", na aba Vencimentos).
- Lote N4 (CER-03, PR #158): aviso de certificado por e-mail. Rotina `avisar_certificados_vencendo` todo dia às 08:00 de Brasília no tick horário que já existe (sem tarefa nova no Cloud Scheduler); um resumo por escritório ao dono e aos administradores com os certificados do cofre A1 e dos vencimentos registrados a 30 e a 15 dias do fim, um aviso por marco (marca em `billing_webhook_events`, sem migração). Só sai e-mail com o Resend ligado em produção.
- Lote N6 (14/12/2026, PRI-01): o Foco ordena por pontuação de regra fixa, de 0 a 100: prazo (até 50), multa estimada por tipo de obrigação (até 30, tabela com base legal em `backend/app/domain/obligations/prioridade.py`) e outros atrasos do mesmo cliente (até 20). Cada item mostra "Por que está aqui"; `GET /focus/score-rules` expõe a tabela. O Foco passa a listar também as obrigações do calendário (`obligation_instances`). Multa é estimativa para ordenar, não cálculo de débito; ISS e EFD ICMS/IPI dependem de lei local e entram sem valor.
- Lote N5 (módulo Equipe, EQP-01): aba Equipe em Configurações (listar, convidar por e-mail como administrador ou contador, reenviar, cancelar convite, remover), tela pública `/convite-equipe` e limite `max_users` contando convites pendentes. Planos voltam a mostrar "Até N usuários" e a aba Plano mostra a barra de usuários (PLA-03, D-03). Migração aditiva `n5eqp1` (tabela `team_invites`, RLS forçada). Sem Resend configurado, o convite é criado e a tela mostra o link para o dono enviar por outro canal.
- Lote H do documento único (14/12/2026, PRs #154 e #161): login, cadastro, senhas e concluir cadastro numa casca só (`AuthPage` em `features/auth/components/LoginShell.tsx`); erro do login no formulário, sem toasts; volta à página pedida via `?next=` (só caminho interno); vitrine sem a nota inventada; texto do 2FA da D-08; FormField liga erro ao campo pelo contexto (`ui/formFieldContext.ts`); aceite cita Termos, DPA e Privacidade. Portal: nome do escritório (`office.name` na API), abas acessíveis, estados de erro e vazio. Página `/confirmar-email` no ar e `ENVIAR_CONFIRMACAO_NO_CADASTRO` ligado. E-mails com #B8501A, parte texto e rodapé da VStack (dados de `lib/company.ts`, espelhados em `email_service.py`); convite do portal diz quem convidou. Boas-vindas aprovadas pelo dono e ligadas (`ENVIAR_BOAS_VINDAS_NO_CADASTRO`, D-09), citando o plano do teste de cada pessoa. Nome empresarial "VStack Solutions" e contato contato@vstack-solutions.com.br confirmados pelo dono (D-07).
- Lote N3 (14/12/2026, WPP-01 a WPP-03): WhatsApp oficial pela Cloud API da Meta, desligado (`WHATSAPP_PROVIDER=simulado`) e fora do menu. Webhook único `/whatsapp/webhooks/meta` assinado com o segredo do app; cada escritório conecta o próprio número pelo Embedded Signup v4 (tabela `whatsapp_connections`, token cifrado, migração aditiva `n3wpp1`); texto só na janela de 24 h, fora dela modelo aprovado; mídia e assistente pela fila de jobs. Assistente (WPP-03) só responde sobre o atendimento do escritório e fica desligado (`WHATSAPP_ASSISTENTE_ATIVO`). Falta do dono: verificar a V-STACK na Meta, Tech Provider, revisão do app com 2 vídeos, modelos, segredos e CSP (DEPLOY.md seção 14).
- Lote N2 (14/12/2026, ECAC-01, ECAC-02, CXP-01; PRs #167 e #168): e-CAC (SITFIS em duas etapas, protocolo e relatório em PDF) e Caixa Postal (indicador de mensagens novas antes de listar) pelo SERPRO Integra Contador, sem robô nem raspagem. Consulta do e-CAC roda na fila (`ecac.sitfis`). Credenciais SERPRO por escritório em Configurações > Integração SERPRO (só com `feature_ecac`), tabela `serpro_credenciais` (migração aditiva `n2serpro1`, RLS forçada), Consumer Key e Secret cifrados com a chave do cofre A1 e TLS com o e-CNPJ do cofre. `SERPRO_AMBIENTE=trial` usa o ambiente de demonstração público e é recusado em produção. Produção segue em mock (`ECAC_PROVIDER`, `FISCAL_MAILBOX_PROVIDER`) até cada escritório ter contrato com o SERPRO (D-15) e procuração dos clientes; os códigos de serviço vieram de pacote aberto porque o host do SERPRO é bloqueado na nuvem de desenvolvimento: conferir no catálogo antes de ligar (DEPLOY.md, seção e-CAC e Caixa Postal).
- IA (14/12/2026): modelo trocado de gpt-4o-mini (sai do ar na API em 14/01/2027) para gpt-6-luna, configurável por `OPENAI_MODEL`; pedido usa `max_completion_tokens` e `reasoning_effort=none` (modelo de raciocínio não aceita `max_tokens` nem `temperature`). Dono decidiu manter todos os usos de IA; modelo local foi avaliado e descartado (custo fixo de GPU).
- Troca de plano (14/12/2026): subir vale na hora pelo checkout; descer vale no fim do período pago. No mensal, `POST /billing/subscription/troca` muda o valor da mesma recorrência no Mercado Pago (nada cobrado agora; `DELETE` desfaz); pré-pago mais barato pago com o plano atual em curso começa no fim dele e emenda o período. Troca agendada em `tenant_subscriptions.pending_*` (migração aditiva `t1troca1`), aplicada pela cobrança com o valor novo ou pela rotina horária `aplicar_trocas_de_plano` (`services/troca_plano.py`). A tela avisa o que muda (limite passado, IA, PDF). Contrato manual (Enterprise e a conta de teste do dono) não troca pelo checkout: é pela equipe.
- Plano Essencial (14/12/2026, decisão do dono após pesquisa de mercado): faixa de entrada a R$ 79 com até 20 clientes, 2 usuários, 50 documentos por cliente, obrigações, Foco e cofre A1; sem portal, sem IA e sem PDF. Ficam três faixas pagas (79, 149, 349) mais o Enterprise sob consulta. Migração `e1essencial1` (só insere a linha em `plans`); nível 1 em `_PLAN_RANK`, Intermediário passou a 2, Premium a 3, Enterprise a 4. Pesquisa e fontes no thread "Avaliar faixas de preço dos planos".
- Emissão de nota (NFS-e), e-CAC e WhatsApp oficial ainda dependem de contrato ou homologação externa: o sistema não finge que são oficiais.
- Lote N1 (NFS-01 a NFS-03, 14/12/2026): antes de emitir, a NFS-e consulta o convênio do município no ADN (`/parametrizacao/{IBGE}/convenio`) e bloqueia com mensagem clara quem não usa o Emissor Nacional (D-14). Versão da DPS por ambiente (`leiaute.py`): produção na 1.01 em `/SefinNacional`, produção restrita na 1.02 (NT 009, em produção desde 08/12 só no `/v2`); IBSCBS só na 1.02 e exigido a partir de 01/01/2027. O XSD 1.02 oficial (pacote de 08/12/2026) está versionado em `nfse_nacional/esquemas_v1_02/` e a DPS 1.02 já valida nele (`indDest` em `infDPS`). Roteiro e comando de homologação em `docs/audit/HOMOLOGACAO_NFSE_NACIONAL.md` (`python -m app.domain.nfse_nacional.homologacao`). Depende de você: escolher o e-CNPJ A1 e rodar a homologação; o módulo segue com a flag desligada.
- Lote G do documento único de correções (14/12) na `main`: NFS-e, e-CAC, Caixa Postal e WhatsApp saem do menu, da busca, do Foco e do widget do cliente em produção (rota direta volta ao painel); erros da API em português; busca no topo; "Pular para o conteúdo"; procurações só em `/procuracoes`.
- PERF-01 (Lote M) pendente: LCP de `/login` 5,3 s e `/register` 5,7 s no `npm run e2e:mobile` (Slow 4G, CPU 4x), meta de 4 s. O preview local é HTTP/1.1; medir no Cloudflare (HTTP/2) antes de mexer mais. Próximo passo provável: separar o CSS das telas públicas.
- O job "Frontend E2E (Playwright)" não está nos checks obrigatórios do ruleset; só o dono pode incluí-lo.
- Em aberto: 8 PRs automáticos de atualização de dependências, sem ninguém olhando ainda.
- Próximo passo: decidir quais atualizações aceitar e fechar as pendências manuais da seção 4 do `COMPLIANCE-40.md`.
- Depende de você: essas pendências manuais, a revisão dos textos legais por advogado e liberar merges que mexem em `backend/` (disparam deploy).
- Lote M do documento único (14/12/2026, PRs #163 e o da segunda parte): sistema de design aplicado (peso 600, texto mínimo de 12px, raio até 8px, aliases antigos apagados, só `ui/Skeleton` e `LoadingState`, sem pulse nem bounce fora do esqueleto, transições curtas e sem `transition-all`); botões de ícone, campos e cliques acessíveis (`lib/a11y.ts`); título do topo só no celular, `useConfirm` e `ui/Table` em Procurações e Caixa Postal; teste WCAG A/AA bloqueante em todas as rotas e e2e obrigatório no CI; `read-excel-file` sob demanda. Trava DS-07: `frontend/src/designTokens.test.ts`.
- Chave secreta do Supabase trocada (14/12/2026, SEC-C1): versão 2 de `SUPABASE_SECRET_KEY` em uso desde a revisão 00065; a chave só serve ao Storage. Falta o dono testar um documento e revogar a antiga. No mesmo dia: pool do banco por instância caiu para 5 + 2 (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`) porque o pooler aceita 15 e no deploy duas revisões rodam juntas; `/api/v1/subscription/plans` liberado no middleware (a página de preços pública dava 400).
- Telas cortadas (15/12/2026): painel lateral (`DrawerContent side="right"`) abre à direita com altura cheia; antes ficava preso à esquerda e cortado (cliente, documento, nova obrigação). Abas do cliente quebram em linhas a partir do tablet. Menu lateral vira trilho de ícones abaixo de 1024 px (`lg:`), senão o topo cortava "Sair" no tablet. Tabelas de clientes e financeiro escondem colunas secundárias em telas menores para a coluna de ações caber. `dateBR` aceita data-hora (o "Pago em" mostrava "Invalid Date"). Auditoria visual feita com a API de demonstração do minicurso (`e2e/minicurso-demo-api.ts`) em 1440, 1280, 1024, 768 e 390 px.
- Portal do cliente testado de ponta a ponta (15/12/2026) com API e Postgres locais: link de uso único, JWT do cliente barrado em todas as rotas do escritório, upload só no próprio cliente, tipos perigosos e arquivos acima de 20 MB recusados, nenhum vazamento. Corrigido: o arquivo de um pedido do checklist fica ligado ao pedido (`client_documents.checklist_item_id`, migração aditiva `p1portal1`, regras em `services/pedido_documento.py`), então conferir ou pedir reenvio vale nas duas telas e o portal mostra um item só; botão "Pedir reenvio" com motivo em Documentos; o Foco lista "Conferir documento recebido" (antes filtrava um status que documento não usa e nunca mostrava nada); o portal diz "Aguardando envio", "Em análise", "Enviar de novo" (com motivo) ou "Conferido"; o envio do cliente entra na leitura automática da fila; nome do arquivo sem pastas.
- Lote K (14/12/2026): respostas da API só em português e sem texto de exceção (`detail=str(exc)` proibido), e-mail/telefone/CNPJ mascarados ou trocados por id nos logs (`app/core/log_seguro.py`); o teste `backend/tests/test_lote_k_mensagens_logs.py` varre o código e reprova regressão.

## Stack
- Backend: Python 3.12, FastAPI, SQLAlchemy 2 async + asyncpg, Alembic, Pydantic v2, pytest. Em `backend/`.
- Banco e arquivos: Supabase (Postgres + Storage), com RLS forçada. Redis (Upstash) só para rate limit.
- Frontend: React 18, TypeScript, Vite 6, Tailwind 3, TanStack Query, Zustand, React Hook Form + Zod 4, PWA offline (Dexie). Em `frontend/`.
- Testes: pytest (backend), vitest, Playwright e2e e checagem de contraste (frontend).
- Hospedagem: API no Google Cloud Run (São Paulo), front no Cloudflare Pages, e-mail Resend, erros no Sentry.
- CI em `.github/workflows/`: `ci.yml`, `deploy-cloudrun.yml`, `db-backup.yml`, `perf-probe.yml`, `security-review.yml`.

## Rodar e publicar
- Local, variáveis e testes: [README.md](README.md) seções 5 a 7. Banco, Redis e API juntos: `docker compose up` (usa `docker-compose.yml`).
- Backend: `cd backend && uvicorn app.main:app --reload --port 8000` e `pytest`.
- Frontend: `cd frontend && npm run dev`; antes de subir: `npm run lint`, `npm run type-check`, `npm test`, `npm run e2e`.
- Publicar, segredos, Cloud Scheduler, Cloudflare e backup: [DEPLOY.md](DEPLOY.md).
- Incidente (inclui aviso à ANPD): [RUNBOOK-INCIDENTE.md](RUNBOOK-INCIDENTE.md).
- Auditoria dos 40 itens, pendências do dono e lacunas: [COMPLIANCE-40.md](COMPLIANCE-40.md).
- Mais notas: `docs/arquitetura/OFFLINE_SYNC.md` e `docs/audit/` (prontidão de release, homologação do Mercado Pago, sistema de design).

## Em andamento
- Documento único de correções (14/12/2026): leva 0 (Lote F, PR #138) e leva 1 (lotes A a D, PR #139) na `main`. Deploy do backend agora só roda depois do CI verde (`workflow_run`). As levas 2 em diante rodam em threads separadas. PR #142 (rascunho) guarda as migrações SEC-B14, índice único de e-mail (SEC-A3) e textos dos planos (PLA-02): só mesclar com o sim do dono. Ao mesclar o #142, re-apontar o `down_revision` dele para o head atual (`p1portal1`, do portal do cliente), senão a cadeia fica com duas heads.
- Lote J (telas de clientes, obrigações, guias, financeiro e calculadora) na `main` (PRs #144 e do lote). Ficou para outra thread: `moneyBRL` no painel e no Modo Foco (I). Moeda nova: `formatBRL`/`<Money>` de `lib/format.ts`; confirmação: `useConfirm()` de `ui/ConfirmDialog`.
- PRs #117, #118, #119: atualização de GitHub Actions (checkout/upload-artifact, auth e setup-gcloud do Google). Abertos pelo Dependabot.
- PRs #120, #124: backend, `pydantic >= 2.14.3` e `google-auth 2.62.2`. Dependabot.
- PRs #121, #122, #123: frontend, `framer-motion` 12 para 14 (salto de versão maior), `postcss` e `react-hook-form`. Dependabot.
- Branch `docs/estado-md`: este arquivo.
- Há dezenas de branches antigas `claude/*`, `fix/*` e `feat/*` no remoto; ver Armadilhas antes de apagar.

## Decisões
- Trabalho entra na `main` só por fast-forward, na pasta central, sem worktree nem clone paralelo (regra do `CLAUDE.md`).
- Sem Redis de fila nem worker fixo: trabalho em segundo plano vai para uma tabela no Postgres e o relógio vem de um tick externo (custo ocioso zero).
- Nunca mostrar dado governamental simulado como oficial; módulos dependentes de contrato externo ficam marcados como roadmap no README.
- Arrependimento com devolução integral em 7 dias para todo novo contratante (termos v1.6); a devolução é feita à mão no Mercado Pago.
- Teste grátis de 14 dias no lugar do plano Gratuito; 1 teste por CNPJ/CPF.
- Dados de exemplo no login e na landing são aceitos se estiverem rotulados como exemplo (decisão do dono, `docs/audit/SISTEMA_DE_DESIGN.md`).
- Textos legais foram gerados por IA e precisam de revisão de advogado antes de valerem como definitivos.
- Dependências com CVE alto sobem na hora; salto de versão maior só com o build e os testes passando.

## Armadilhas
- `frontend/src/designTokens.test.ts` reprova classe fora do sistema (`font-bold`, `text-[10px]`, `rounded-xl`, `transition-all`, `duration-300`, cinza do Tailwind, `backdrop-blur`, gradiente fora da Logo). Use os tokens; não afrouxe a regra.
- Módulos em homologação (NFS-e, e-CAC, Caixa Postal, WhatsApp) só aparecem no `npm run dev` ou num build com `VITE_MODULOS_EM_HOMOLOGACAO=true` (`frontend/src/lib/featureFlags.ts`). Menu e busca saem de `frontend/src/lib/navigation.ts`.
- Token de acesso sem `auth_time` (emitido antes do Lote E) ou renovado pelo token de dispositivo não registra aparelho novo: `POST /sync/devices` devolve 403 `RECENT_LOGIN_REQUIRED`. Basta entrar de novo.
- A `main` tem ruleset: só entra por PR com os 5 checks verdes e histórico linear (mesclar pela API com `merge_method=rebase`; depois, nova branch a partir da `main`).
- Checagem de unicidade global (e-mail, CNPJ) dentro de requisição autenticada precisa de `executar_sem_escritorio` (deps.py): com o escritório no contexto, a RLS esconde os outros escritórios e o SELECT nunca acha nada.
- Sem `CERT_ENCRYPTION_KEY` em produção, gravar 2FA/certificado responde 503 e o boot loga CRITICAL (não aborta).
- Confirmação de e-mail (SEC-M5): envio desligado por `ENVIAR_CONFIRMACAO_NO_CADASTRO` em `auth.py` até existir a página `/confirmar-email` no front.
- Push na `main` que toque `backend/**` ou `cloudrun.env.yaml` dispara deploy no Cloud Run. Mudança só de docs ou de `frontend/` não dispara o deploy do backend.
- No Cloud Run a instância desliga: APScheduler interno e `BackgroundTasks` não servem; use `SCHEDULER_MODE=external` e a fila `background_jobs` (DEPLOY.md).
- O tick horário também impede o Supabase Free de pausar por inatividade.
- A API não tem domínio próprio ainda (DEPLOY.md seção 10); não presumir `api.fiscwise.com.br`.
- `CERT_ENCRYPTION_KEY` não pode ser trocada: invalida os certificados A1 e os segredos de 2FA cifrados (não há recifragem pronta).
- Testes de RLS só rodam num Postgres real com `RUN_PG_RLS=1`; o CI cobre.
- README está parcialmente desatualizado (diz React Router 6 e cofre de certificado inexistente; o código já usa v7 e tem cofre A1). Confie no `package.json`, no `DEPLOY.md` e no código.
- Existe um segundo clone local (`FiscWise`) além deste; edite só a pasta central e não apague branch antes de `git merge-base --is-ancestor`.
- Nunca commitar `.claude/settings.local.json`, `.env` nem chaves; o repositório é público.

## Melhorias replicáveis
- Fila de trabalho em Postgres sem worker (`SKIP LOCKED`, retry 1/5/25 min, chave de idempotência) · `2a9155b` · `backend/app/services/job_queue.py`, `job_handlers.py`, `models/background_job.py`, `api/v1/endpoints/jobs.py`, `backend/tests/test_job_queue.py`
- Scheduler externo por tick (Cloud Scheduler chama endpoint interno com segredo; rotinas devidas por hora) · `1b0fe9a` · `services/scheduler.py`, `api/v1/endpoints/internal.py`, `backend/tests/test_scheduler_tick.py`
- Backup diário criptografado com `age` para R2, conferido antes de cifrar, com restauração documentada · `f164647` · `.github/workflows/db-backup.yml`, `DEPLOY.md` seção 11
- Rate limit por usuário em toda a API (Redis) · `7d29043` · `backend/app/core/rate_limit.py`, `backend/tests/test_rate_limit_api.py`
- Webhook de saída com assinatura HMAC verificável, sessão própria e retry · `d13981b` · `services/webhook_service.py`, `backend/tests/test_webhook_delivery.py`
- Billing Mercado Pago idempotente (aviso em dobro aplica uma vez, checkout não sobrescreve o pago) e roteiro de homologação · `d393789`, `028e41a` · `api/v1/endpoints/billing.py`, `services/mercadopago.py`, `backend/tests/test_mp_troca_e_duplicados.py`, `docs/audit/HOMOLOGACAO_MERCADO_PAGO.md`
- RLS que vale também para o dono das tabelas (`FORCE`), testada em Postgres real · `2d24f9d` · `backend/alembic/versions/u7w8forcerls_rls_vale_para_o_dono.py`, `backend/tests/test_rls_postgres.py`
- Log JSON por requisição, Web Vitals, e2e mobile (Pixel 5, 4G lento) e sonda de latência · `36b5595` · `backend/app/core/request_log.py`, `.github/workflows/perf-probe.yml`, `frontend/e2e/fixtures.ts`
- Campo sensível cifrado no banco (segredo do 2FA) · `10e9c40` · `backend/app/core/campo_cifrado.py`, `backend/tests/test_totp_cifrado.py`
- App offline-first: sincronização, dispositivos e PWA · `9cd1d3e`, `d8e6544` · `backend/app/api/v1/endpoints/sync.py`, `backend/app/models/sync.py`, `docs/arquitetura/OFFLINE_SYNC.md`
- Guarda de mensagens e logs por varredura do código (AST): reprova `detail=` em inglês, `detail=str(exc)` e log com e-mail/CPF/CNPJ/telefone sem máscara · Lote K · `backend/app/core/log_seguro.py`, `backend/tests/test_lote_k_mensagens_logs.py`
- Trava do sistema de design por varredura do código-fonte (`import.meta.glob` com `?raw`) e clique acessível por teclado em elemento que não é botão · Lote M · `frontend/src/designTokens.test.ts`, `frontend/src/lib/a11y.ts`

delta: git log --oneline $(git log -1 --format=%H -- ESTADO.md)..HEAD
