# Deploy — FiscWise (stack gratuita, servidores em São Paulo)

Tudo que guarda ou processa dado fica em São Paulo. Todos os serviços têm plano
gratuito agora e plano pago na mesma ferramenta para quando houver clientes.

| Camada | Serviço | Região |
|---|---|---|
| Backend (FastAPI) | Google Cloud Run | `southamerica-east1` |
| Rotinas agendadas | Google Cloud Scheduler → `POST /api/v1/internal/tick` | `southamerica-east1` |
| Segredos | Google Secret Manager | — |
| Banco + arquivos | Supabase (Postgres + Storage) | `sa-east-1` |
| Redis (rate limit) | Upstash | `sa-east-1` |
| Frontend | Cloudflare Pages | CDN |
| DNS / WAF / captcha | Cloudflare | — |
| E-mail | Resend | — |
| Erros / uptime | Sentry / Better Stack | — |
| Backup do banco | GitHub Actions → Cloudflare R2 (criptografado com `age`) | — |

## Como as rotinas agendadas funcionam

No Cloud Run a instância desliga quando não há tráfego, então o APScheduler
dentro do processo não serve. Com `SCHEDULER_MODE=external`:

- o APScheduler não sobe;
- o Cloud Scheduler chama `POST /api/v1/internal/tick` de hora em hora, com o
  header `X-Cron-Secret`;
- o tick roda as rotinas devidas naquela hora (mesmos horários de antes, em
  UTC, definidos em `backend/app/services/scheduler.py`);
- a chamada horária também mantém o Supabase Free ativo (ele pausa após 7 dias
  sem uso).

Em desenvolvimento e no `docker-compose`, o padrão continua `SCHEDULER_MODE=internal`.

Aviso de certificado por e-mail (CER-03): a rotina `avisar_certificados_vencendo`
roda todo dia às 08:00 de Brasília **dentro desse mesmo tick**, então não precisa
de tarefa nova no Cloud Scheduler. Ela manda a cada escritório um resumo (ao dono
e aos administradores) dos certificados do cofre A1 e dos vencimentos registrados
que chegaram a 30 ou a 15 dias do fim, um aviso por marco. Só sai e-mail com o
Resend ligado (`RESEND_ENABLED=true` e `RESEND_API_KEY`); sem ele a rotina loga
`failed` e tenta de novo no dia seguinte. Código: `backend/app/services/aviso_certificados.py`.

## Fila de trabalho em segundo plano (`background_jobs`)

Trabalho que não cabe na requisição (parse de documento, emissão de NFS-e) vai
para a tabela `background_jobs` no Postgres, não para o `BackgroundTasks` do
FastAPI (que morre quando o Cloud Run desliga a instância). Sem Redis, sem
worker fixo, custo zero. Código: `backend/app/services/job_queue.py`.

- **Disparo:** logo após o commit do `enqueue`, a API tenta processar numa task
  própria (best-effort). O que sobrar é processado pela rotina
  `process_job_queue` em todo tick horário (orçamento de 5 min; o deadline do
  Scheduler é 900 s).
- **Concorrência:** `SELECT ... FOR UPDATE SKIP LOCKED`; job `running` há mais de
  15 min é considerado abandonado e volta a rodar.
- **Status:** `GET /api/v1/jobs/{id}` e `GET /api/v1/jobs?status=&limit=` (só do
  escritório do usuário). Front: `useJob(id)` / `useJobs()` em
  `frontend/src/lib/hooks/useJobs.ts`.

Contrato para registrar um novo tipo de job:

```python
from app.services.job_queue import JobContext, job_handler

@job_handler("dominio.acao")
async def handler(ctx: JobContext) -> dict | None:
    ...  # ctx.db já tem o contexto RLS de ctx.tenant_id
```

| Regra | Valor |
|---|---|
| `kind` | `"<domínio>.<ação>"`; o módulo do handler entra em `HANDLER_MODULES` |
| `payload` | JSON pequeno, só IDs |
| `idempotency_key` | `"<kind>:<id>"`; repetir o `enqueue` devolve o mesmo job |
| Retry | exceção → nova tentativa em 1 min, 5 min, 25 min (`max_attempts` = 3); `JobRetry(delay_s)` escolhe o atraso; `PermanentJobError` falha sem retry |
| Idempotência do handler | obrigatória: o job pode rodar de novo se a instância morrer no meio |

Kinds existentes:

| kind | payload | chave | o que faz |
|---|---|---|---|
| `document.parse` | `{"document_id", "storage_path", "file_name", "tmp_path"}` | `document.parse:<document_id>` | parse do upload em `POST /clients/{id}/documents` (a resposta traz `job_id`) |
| `invoice.emit` | `{"invoice_id", "tenant_id"}` | `invoice.emit:<invoice_id>` | emite a nota que está em status **`queued`** pelo `InvoiceService.process_emission_sync` (provedor atual: simulação). Nota fora de `queued` é ignorada. Falha de conexão com o provedor devolve a nota para `queued` (evento `emit_retry`) e agenda retry; rejeição segue o domínio (`invoice_rejections` + evento) |

| `ecac.sitfis` | `{"client_id", "tenant_id"}` | `ecac.sitfis:<client_id>` | consulta a situação fiscal no SERPRO (SITFIS: protocolo e relatório em PDF) pedida em `POST /ecac/fiscal-situation/{id}/refresh`. Quando o SERPRO pede espera maior que 20 s, `JobRetry` com o tempo pedido; sem procuração grava `sem_autorizacao` com o aviso. Handler em `backend/app/domain/ecac/jobs.py` |

Varredor: em todo tick, `drain_queued_invoices` enfileira `invoice.emit` para
toda nota em `queued` há mais de 10 min sem job pendente (a chave impede
duplicar). Quem põe a nota em `queued` (ex.: `/sync/push` offline) não precisa
enfileirar: basta deixá-la em `queued`. Offline nunca autoriza a emissão.

## e-CAC e Caixa Postal (SERPRO Integra Contador)

Só pela API oficial do SERPRO; robô ou raspagem do e-CAC é proibido. Cada
escritório contrata o próprio Integra Contador (decisão D-15) e cadastra em
Configurações > Integração SERPRO a Consumer Key, o Consumer Secret e qual
e-CNPJ do cofre A1 usar no TLS mútuo (`PUT /api/v1/ecac/serpro/credenciais`,
só responsável/administrador). Chave e segredo ficam cifrados com a mesma
`CERT_ENCRYPTION_KEY` do cofre (tabela `serpro_credenciais`, RLS forçada).
Nenhum segredo novo no Secret Manager.

| Variável | Valor hoje | Para ligar em produção |
|---|---|---|
| `ECAC_PROVIDER` | `mock` (desligado em produção: 503) | `integra_contador` |
| `FISCAL_MAILBOX_PROVIDER` | `mock` (desligado em produção: 503) | `serpro` |
| `SERPRO_AMBIENTE` | vazio | continua vazio. `trial` usa o ambiente de demonstração público do SERPRO (dados simulados, marcados como simulação) e é recusado em produção/staging |
| `SERPRO_CONSUMER_KEY`, `SERPRO_CONSUMER_SECRET`, `SERPRO_CONTRATANTE_CNPJ`, `SERPRO_AUTOR_PEDIDO_CNPJ`, `SERPRO_CERT_PATH` | vazios | legado: credencial única do ambiente, usada só se o escritório não cadastrou a própria |

Desenvolvimento: `SERPRO_AMBIENTE=trial ECAC_PROVIDER=integra_contador
FISCAL_MAILBOX_PROVIDER=serpro` fala com o trial (sem custo, sem credencial).
Caixa Postal: chama primeiro o indicador de mensagens novas (`INNOVAMSG63`) e
só lista (`MSGCONTRIBUINTE61`, não lidas) quando há novidade. DTE estadual não
existe por API oficial e não é prometido. Antes de ligar em produção: contrato
do escritório com o SERPRO, procuração eletrônica de cada cliente para o
escritório e conferir os códigos de serviço no catálogo do SERPRO.

## E-mail transacional (Resend)

Tudo o que o sistema envia passa por `backend/app/services/email_service.py`:
código de acesso (2FA), ativação do 2FA, redefinição de senha, pedido de
exclusão de dados (LGPD), link de acesso do portal do cliente, aviso de
documentos pendentes, lembrete de pagamento e alerta de certificado vencendo.
Sem `RESEND_ENABLED=true` e `RESEND_API_KEY`, nada é enviado: o envio só fica
no log e as telas que dependem dele avisam ou escondem a opção.

| Variável | Onde fica | Valor |
|---|---|---|
| `RESEND_ENABLED` | `cloudrun.env.yaml` | `"true"` |
| `RESEND_API_KEY` | Secret Manager (`RESEND_API_KEY`) | chave `fiscwise-api`, Sending access, domínio fiscwise.com.br |
| `RESEND_FROM` | opcional | padrão `FiscWise <nao-responda@fiscwise.com.br>` |

O domínio fiscwise.com.br está verificado no Resend (região sa-east-1), com
DKIM, SPF e DMARC no Cloudflare. Para trocar a chave, crie uma versão nova do
segredo e faça um deploy:

```
printf '%s' 'NOVA_CHAVE' | gcloud secrets versions add RESEND_API_KEY --data-file=- --project fiscwise-prod-da9a
```

Teste manual com a chave no ambiente local:
`cd backend && RESEND_ENABLED=true RESEND_API_KEY=... python -m app.services.email_service voce@exemplo.com`

## Passo a passo

Os comandos abaixo usam o `gcloud` (Cloud Shell no navegador já vem com ele).
Troque `PROJECT_ID` pelo ID do projeto criado.

### 1. Contas

Criar no e-mail da empresa, com 2FA por aplicativo e dois administradores:
Google Cloud, Supabase, Upstash, Cloudflare, Resend, Sentry, Better Stack e
Bitwarden (cofre de senhas).

No Google Cloud, criar um alerta de orçamento de US$ 5
(Faturamento → Orçamentos e alertas).

### 2. Supabase

1. Novo projeto na região **South America (São Paulo)**. Deixe o Supabase gerar
   a senha do banco e guarde-a no cofre.
2. Storage: criar o bucket de documentos como **privado**.
3. Copiar a connection string do **Session pooler** (porta 5432, IPv4). Ela é
   usada em `DATABASE_URL` e em `BACKUP_DATABASE_URL`. O Cloud Run não tem saída
   IPv6, então a conexão direta do Supabase não funciona.
4. Copiar `SUPABASE_URL` e a chave secreta (service role) para `SUPABASE_SECRET_KEY`.

### 3. Upstash (opcional)

Só quando o Cloud Run passar de uma instância: com uma instância o rate limit
conta em memória. Banco Redis na região **São Paulo (sa-east-1)**. Copiar a URL
`rediss://...` para `REDIS_URL`.

### 4. Google Cloud

```bash
gcloud config set project PROJECT_ID
gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com cloudscheduler.googleapis.com \
  iamcredentials.googleapis.com

# Repositório de imagens em São Paulo
gcloud artifacts repositories create fiscwise \
  --repository-format=docker --location=southamerica-east1

# Conta de serviço que o backend usa em produção (só lê segredos)
gcloud iam service-accounts create fiscwise-api
gcloud projects add-iam-policy-binding PROJECT_ID \
  --member="serviceAccount:fiscwise-api@PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor"

# Conta de serviço que o GitHub Actions usa para deploy
gcloud iam service-accounts create fiscwise-deployer
# secretmanager.viewer: só vê se o segredo existe (não lê o valor). O deploy
# usa isso para montar os segredos do Mercado Pago sozinho.
for ROLE in roles/run.admin roles/artifactregistry.writer roles/secretmanager.viewer; do
  gcloud projects add-iam-policy-binding PROJECT_ID \
    --member="serviceAccount:fiscwise-deployer@PROJECT_ID.iam.gserviceaccount.com" \
    --role="$ROLE"
done
gcloud iam service-accounts add-iam-policy-binding \
  fiscwise-api@PROJECT_ID.iam.gserviceaccount.com \
  --member="serviceAccount:fiscwise-deployer@PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/iam.serviceAccountUser"

# Workload Identity Federation: o GitHub entra sem chave JSON guardada
gcloud iam workload-identity-pools create github --location=global
gcloud iam workload-identity-pools providers create-oidc github \
  --location=global --workload-identity-pool=github \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
  --attribute-condition="assertion.repository=='Vvs2705/FiscWise'"
PROJECT_NUMBER=$(gcloud projects describe PROJECT_ID --format='value(projectNumber)')
gcloud iam service-accounts add-iam-policy-binding \
  fiscwise-deployer@PROJECT_ID.iam.gserviceaccount.com \
  --role="roles/iam.workloadIdentityUser" \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/attribute.repository/Vvs2705/FiscWise"
```

### 5. Segredos (Secret Manager)

Obrigatórios para o deploy:

```bash
printf '%s' 'postgresql://...pooler.supabase.com:5432/postgres' | gcloud secrets create DATABASE_URL --data-file=-
openssl rand -hex 64 | tr -d '\n' | gcloud secrets create JWT_SECRET_KEY --data-file=-
printf '%s' 'CHAVE_SERVICE_ROLE'  | gcloud secrets create SUPABASE_SECRET_KEY --data-file=-
openssl rand -hex 32 | tr -d '\n' | gcloud secrets create CRON_SECRET --data-file=-
```

Opcionais (crie quando for usar e liste em `CLOUD_RUN_EXTRA_SECRETS`, passo 6):
`REDIS_URL` (só quando o serviço passar de uma instância; sem ele o rate limit da API inteira conta em memória do processo), `OPENAI_API_KEY`, `SENTRY_DSN`, `RESEND_API_KEY`, `WHATSAPP_WEBHOOK_SECRET`.
`WHATSAPP_WEBHOOK_SECRET` (modo simulado, antes do WhatsApp oficial) é o segredo-mestre (crie um novo com `openssl rand -hex 32`): cada escritório configura no provedor o segredo próprio que aparece em `GET /api/v1/whatsapp/webhook-secret` (o mestre sozinho é recusado).
Os três do Mercado Pago (`MERCADO_PAGO_ACCESS_TOKEN`, `MERCADO_PAGO_PUBLIC_KEY`,
`MERCADO_PAGO_WEBHOOK_SECRET`) não precisam entrar na lista: ver passo 10.

Nunca coloque esses valores em `.env` versionado, `.mcp.json`, README ou chat.

### 6. Variáveis do repositório no GitHub

Settings → Secrets and variables → Actions → **Variables**:

| Variável | Valor |
|---|---|
| `GCP_PROJECT_ID` | ID do projeto (liga o workflow de deploy) |
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | `projects/PROJECT_NUMBER/locations/global/workloadIdentityPools/github/providers/github` |
| `GCP_DEPLOY_SERVICE_ACCOUNT` | `fiscwise-deployer@PROJECT_ID.iam.gserviceaccount.com` |
| `SUPABASE_URL` | URL do projeto Supabase |
| `GOOGLE_CLIENT_ID` | Client ID do Google OAuth |
| `CLOUD_RUN_EXTRA_SECRETS` | Opcional, ex.: `OPENAI_API_KEY=OPENAI_API_KEY:latest,SENTRY_DSN=SENTRY_DSN:latest` |

Criar também o environment **production** (Settings → Environments), usado
pelos workflows de deploy e backup.

### 7. Primeiro deploy

Actions → **Deploy backend (Cloud Run)** → Run workflow. Ele:

1. constrói a imagem e envia ao Artifact Registry em São Paulo;
2. roda as migrations num Cloud Run Job (`python run_migrations.py`);
3. publica o serviço `fiscwise-api` (`min-instances=0`, `max-instances=1`, 1 vCPU, 1 GiB);
4. testa `/ready`.

Depois disso, o deploy roda sozinho **só depois que o workflow CI termina verde**
num push na `main` (gatilho `workflow_run`). Ele publica exatamente o commit que o
CI aprovou e só segue se `backend/`, `cloudrun.env.yaml` ou o próprio workflow
mudaram desde a revisão que está no ar. Push com pytest vermelho não publica.
"Run workflow" manual continua publicando na hora.

#### Proteção da `main` (CI-03, passo seu no GitHub e no Cloudflare)

O deploy do backend já espera o CI. Situação de cada ponta:

1. GitHub: **já feito.** A `main` tem um ruleset que exige PR, histórico linear,
   bloqueia force push e exige os checks **Backend test and Docker build**,
   **Frontend lint and build**, **Frontend contrast (axe)**, **Semgrep (SAST +
   secrets)** e **Security Scans (SAST, Dependency, Secrets)**. Não afrouxar.
2. Cloudflare Pages publica o frontend direto do push, sem esperar o CI.
   Opções: (a) em Settings → Builds & deployments, desligar o deploy automático
   da produção e publicar pelo `wrangler pages deploy dist` num job depois do CI
   (exige criar o token `CLOUDFLARE_API_TOKEN` no GitHub); ou (b) manter como
   está e confiar na proteção do passo 1. Configure também os *build watch paths*
   (`frontend/**`) para mudança só de docs não republicar o front.

A URL do serviço (`https://fiscwise-api-...run.app`) aparece no fim do workflow
e no console do Cloud Run. Inclua o domínio do frontend em `ALLOWED_ORIGINS`
no `cloudrun.env.yaml` se for diferente dos que já estão lá.

### 8. Cloud Scheduler (tick de hora em hora)

```bash
API_URL=$(gcloud run services describe fiscwise-api --region southamerica-east1 --format 'value(status.url)')
gcloud scheduler jobs create http fiscwise-tick \
  --location=southamerica-east1 \
  --schedule="0 * * * *" --time-zone="Etc/UTC" \
  --uri="${API_URL}/api/v1/internal/tick" --http-method=POST \
  --headers="X-Cron-Secret=$(gcloud secrets versions access latest --secret=CRON_SECRET)" \
  --attempt-deadline=900s
```

Teste com `gcloud scheduler jobs run fiscwise-tick --location=southamerica-east1`
e veja o resultado nos logs do Cloud Run (`Scheduler tick at ...`).

### 9. Frontend (Cloudflare Pages)

Workers & Pages → Create → Pages → conectar o repositório:

- Root directory: `frontend`
- Build command: `npm run build`
- Output: `dist`
- Variáveis: `VITE_API_URL` = URL do Cloud Run (passo 7), `VITE_GOOGLE_CLIENT_ID`

O Pages já serve `index.html` para as rotas do SPA. Depois, apontar
`fiscwise.com.br` e `www` para o projeto do Pages.

**Cloudflare Web Analytics (grátis, inclui Core Web Vitals: LCP, INP, CLS):**

1. Painel do Cloudflare → **Analytics & Logs → Web Analytics → Add a site**.
   Informe `fiscwise.com.br` e escolha a instalação manual (snippet JS).
2. Copie o valor de `token` do snippet (`data-cf-beacon='{"token": "..."}'`,
   32 caracteres hexadecimais).
3. Workers & Pages → projeto `fiscwise` → Settings → Environment variables →
   **Production**: `VITE_CF_BEACON_TOKEN` = o token. Refaça o deploy.

O `vite.config.ts` injeta o beacon (`static.cloudflareinsights.com/beacon.min.js`,
`defer`) no `index.html` só quando a variável existe e tem formato válido; sem
ela o HTML não muda. Não ative também o "Enable Web Analytics" automático do
Pages, senão as visitas contam em dobro.

Privacidade/LGPD: o beacon do Cloudflare não usa cookies nem localStorage,
não faz fingerprinting e não exige banner de consentimento; envia URL da
página, referrer, user agent e tempos de carregamento. A página `/privacidade`
pode citar o Cloudflare como operador de métricas de desempenho.

**Web Vitals próprios (opcional):** `src/lib/vitals.ts` mede LCP, CLS, INP,
FCP e TTFB e, se `VITE_VITALS_ENDPOINT` estiver definido no build, envia um
JSON por `navigator.sendBeacon` quando a aba fica oculta. Sem a variável o
código nem entra no bundle de produção. Não há coletor hoje: o Cloudflare Web
Analytics acima já cobre os Core Web Vitals.

**E2E (Playwright):** `npm run e2e` (desktop, Pixel 5 e Pixel 5 + Slow 4G) e
`npm run e2e:mobile`. Primeira vez: `npx playwright install chromium` (ou
`PW_CHROMIUM_PATH=/caminho/do/chromium`). Os testes sobem `vite build` +
`vite preview` na porta 4173 sozinhos. `E2E_BASE_URL` testa outra URL (ex.: um
preview do Pages); `E2E_API_URL` habilita os specs que dependem de API real.

### 10. Domínio da API e webhook do Mercado Pago

O mapeamento de domínio nativo do Cloud Run não existe em São Paulo, e
`api.fiscwise.com.br` **não existe**. A API responde em
`https://fiscwise-api-45ckqevl6a-rj.a.run.app` (essa URL não muda enquanto o
serviço `fiscwise-api` existir no mesmo projeto e região).

**URL do webhook do Mercado Pago (cadastrar no painel):**

```
https://fiscwise-api-45ckqevl6a-rj.a.run.app/api/v1/billing/webhook/mercadopago
```

No painel do MP (Suas integrações → aplicação → Webhooks → Configurar
notificações, aba **Modo produtivo**), marque os eventos **Pagamentos**
(`payment`) e, em **Planos e assinaturas**, a assinatura
(`subscription_preapproval`) e o pagamento recorrente
(`subscription_authorized_payment`). A assinatura mensal só avisa pelo painel
(o preapproval não usa o `notification_url`), então esse cadastro é obrigatório. A "assinatura secreta" gerada ali vai para
o segredo `MERCADO_PAGO_WEBHOOK_SECRET`. O `notification_url` enviado em cada
checkout sai de `PUBLIC_URL` (`cloudrun.env.yaml`) e aponta para a mesma URL.

Segredos (Secret Manager, nomes exatos — o deploy monta sozinho quando existem):

```bash
printf '%s' 'APP_USR-...' | gcloud secrets create MERCADO_PAGO_ACCESS_TOKEN --data-file=-
printf '%s' 'APP_USR-...' | gcloud secrets create MERCADO_PAGO_PUBLIC_KEY --data-file=-
printf '%s' 'ASSINATURA_SECRETA_DO_PAINEL' | gcloud secrets create MERCADO_PAGO_WEBHOOK_SECRET --data-file=-
```

Para trocar um valor: `gcloud secrets versions add NOME --data-file=-` e rodar o
deploy de novo. Se o log do deploy disser "Sem permissão para ver o segredo",
dê `roles/secretmanager.viewer` à `fiscwise-deployer` (passo 4).
Com `PAGAMENTOS_GO_LIVE: "true"`, faltar qualquer um dos três segredos derruba
o deploy de propósito.

Roteiro de homologação no sandbox: `docs/audit/HOMOLOGACAO_MERCADO_PAGO.md`.

**Domínio próprio depois (opcional):** um Cloudflare Worker na rota
`api.fiscwise.com.br/*` que repassa tudo para o Cloud Run, mantendo método,
corpo, query string e os cabeçalhos `x-signature` e `x-request-id`:

```js
export default {
  async fetch(request) {
    const url = new URL(request.url);
    url.hostname = "fiscwise-api-45ckqevl6a-rj.a.run.app";
    return fetch(new Request(url, request));
  },
};
```

Depois: DNS `api` com proxy laranja, `PUBLIC_URL` e `VITE_API_URL` para
`https://api.fiscwise.com.br`, e trocar a URL no painel do Mercado Pago.

### 11. Backup (GitHub Actions → R2)

1. No Cloudflare: R2 → criar bucket `fiscwise-backups`, com regra de ciclo de
   vida apagando objetos após 30 dias. Criar um token de API do R2 com permissão
   de escrita só nesse bucket.
2. Gerar o par de chaves do `age` no seu computador: `age-keygen -o fiscwise-backup.key`.
   Guardar o arquivo **inteiro** no cofre (é a única forma de abrir os backups).
   A linha `public key: age1...` vai para o GitHub.
3. GitHub → Variables: `BACKUP_AGE_RECIPIENT` (a chave pública `age1...`),
   `R2_BUCKET`, `R2_ACCOUNT_ID`.
   GitHub → Secrets: `BACKUP_DATABASE_URL` (Session pooler), `R2_ACCESS_KEY_ID`,
   `R2_SECRET_ACCESS_KEY`.
4. Actions → **Database backup** → Run workflow para testar. Depois roda todo
   dia às 03:00 de Brasília.

O backup cobre o schema `public` (dados do sistema). Antes de cifrar, o
workflow confere com `pg_restore --list` que o dump abre e traz os dados de
pelo menos 40 tabelas; um dump truncado falha ali, e não no dia de restaurar.

**Arquivos do Supabase Storage** (documentos dos clientes, guias e
comprovantes): o mesmo workflow copia os buckets pelo endpoint S3 do Supabase,
empacota, cifra com a mesma chave `age` e envia para `storage/` no R2. Fica
desligado até você configurar:

1. Supabase → Storage → S3 Connection: ligar o protocolo S3 e gerar um par de
   chaves de acesso. Anotar o endpoint (`https://<ref>.supabase.co/storage/v1/s3`)
   e a região.
2. GitHub → Variables: `SUPABASE_S3_ENDPOINT`, `SUPABASE_S3_REGION` e, se os
   buckets mudarem, `SUPABASE_BUCKETS` (padrão: `documents guides receipts`).
   GitHub → Secrets: `SUPABASE_S3_ACCESS_KEY_ID`, `SUPABASE_S3_SECRET_ACCESS_KEY`.
3. Actions → **Database backup** → Run workflow, e conferir o arquivo
   `storage/fiscwise-storage-*.tar.age` no bucket.

O que o backup não cobre: o schema `auth` do Supabase (o FiscWise não usa o
Supabase Auth; usuários e senhas ficam em `public.users`) e os segredos, que
ficam no Secret Manager. Sem a chave privada do `age` nenhum backup abre:
guarde-a em dois lugares (cofre de senhas e uma cópia offline).

#### Restaurar (teste mensal, num banco descartável)

```bash
# 1. Baixar e abrir
aws s3 cp "s3://fiscwise-backups/postgres/fiscwise-AAAAMMDDTHHMMZ.dump.age" . \
  --endpoint-url "https://<R2_ACCOUNT_ID>.r2.cloudflarestorage.com"
age -d -i fiscwise-backup.key fiscwise-AAAAMMDDTHHMMZ.dump.age > fiscwise.dump

# 2. Restaurar num Postgres vazio (local: docker run -e POSTGRES_PASSWORD=x -p 5433:5432 postgres:17)
pg_restore --no-owner --no-privileges -d "postgresql://postgres:x@localhost:5433/postgres" fiscwise.dump
#    Um único erro "schema public already exists" é esperado e pode ser ignorado.

# 3. Conferir
psql "postgresql://postgres:x@localhost:5433/postgres" -c "SELECT version_num FROM alembic_version" \
  -c "SELECT count(*) FROM tenants" -c "SELECT count(*) FROM accounting_clients" \
  -c "SELECT count(*) FROM pg_class WHERE relforcerowsecurity"
```

A versão em `alembic_version` deve ser a última migração do deploy daquele
dia, e a última consulta deve dar o número de tabelas com RLS (47 em
21/11/2026): as policies e o FORCE voltam junto com o dump. Arquivos:
`age -d -i fiscwise-backup.key fiscwise-storage-*.tar.age | tar -x -C ./storage`.

#### Restaurar em produção (incidente)

1. Pausar a escrita: Cloud Run → `fiscwise-api` → escalar para 0 instâncias
   (ou publicar a revisão anterior), para ninguém gravar no banco no meio.
2. Se o projeto estiver no Supabase Pro, preferir o backup gerenciado do
   próprio Supabase (Database → Backups), que restaura o projeto inteiro,
   inclusive o Storage.
3. Sem o backup do Supabase: criar um projeto novo, restaurar o dump do R2
   (passo 2 acima) com a URL de conexão dele, subir os arquivos do Storage
   para os mesmos buckets e trocar `DATABASE_URL`, `SUPABASE_URL` e
   `SUPABASE_SECRET_KEY` no Secret Manager. Depois `alembic upgrade head`
   (não deve haver nada a aplicar).
4. Perda máxima de dados (RPO): até 24 h, o intervalo entre backups.
   Registrar no RUNBOOK de incidente o que foi perdido e avisar quem foi
   afetado (LGPD art. 48, se houver dado pessoal envolvido).

### 12. Monitoramento

- Sentry (plano Developer, grátis), organização `vstac-solution`: projetos
  `fiscwise-api` (FastAPI) e `fiscwise-web` (React), criados em 13/11/2026.
  `SENTRY_DSN` fica no `cloudrun.env.yaml` (a DSN é pública: só envia eventos)
  e `VITE_SENTRY_DSN` nas variáveis de Production do Pages. A CSP libera
  `https://*.ingest.us.sentry.io`, que é o host das DSNs novas.
- Log por requisição: em production/staging a API escreve uma linha JSON por
  requisição no stdout (`app/core/request_log.py`), que o Cloud Logging lê como
  log estruturado: `httpRequest` (método, rota, status, latência), `route`
  (template, ex. `/api/v1/clients/{client_id}`), `duration_ms`, `tenant_id` e o
  trace. Nunca grava token, query string, corpo, e-mail, IP ou CPF/CNPJ. Toda
  resposta traz `Server-Timing: app;dur=<ms>` (aparece no DevTools → Network →
  Timing). Em dev: `REQUEST_LOG_JSON=true`.

  Ver p50/p95 no **Logs Explorer** (projeto do Cloud Run), consulta:

  ```
  resource.type="cloud_run_revision"
  resource.labels.service_name="fiscwise-api"
  jsonPayload.message="request"
  ```

  Para percentis: no resultado, **Create metric** (tipo *Distribution*, campo
  `jsonPayload.duration_ms`, label `jsonPayload.route`) e abra no Metrics
  Explorer com agregação 50th/95th percentile, ou use o Log Analytics (grátis):

  ```sql
  SELECT JSON_VALUE(json_payload.route) AS route,
         COUNT(*) AS n,
         APPROX_QUANTILES(CAST(JSON_VALUE(json_payload.duration_ms) AS FLOAT64), 100)[OFFSET(50)] AS p50_ms,
         APPROX_QUANTILES(CAST(JSON_VALUE(json_payload.duration_ms) AS FLOAT64), 100)[OFFSET(95)] AS p95_ms
  FROM `<projeto>.global._Default._AllLogs`
  WHERE timestamp > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY)
    AND JSON_VALUE(json_payload.message) = 'request'
  GROUP BY route ORDER BY n DESC
  ```

  Filtro rápido de lentas: `jsonPayload.duration_ms > 1000`.
- Perf probe: Actions → **Perf probe** → Run workflow. Mede p50/p95/max de
  `/live`, `/health`, `/api/v1/health` e `/api/v1/clients` (401 sem token,
  passa por todos os middlewares sem tocar no banco), mais TTFB e tamanho do
  HTML do front. Para ver o cold start, rode depois de ~15 min sem tráfego.
- Better Stack: monitor HTTP em `<URL do Cloud Run>/ready`. Com a instância
  desligando sem uso, o primeiro acesso leva alguns segundos; configure o
  timeout do monitor para 30 s.

### 13. Ativar um contrato Enterprise (rota de admin, PLA-06)

O Enterprise não passa pelo checkout: é contrato com a equipe e o escritório é
ligado à mão pela rota `POST /api/v1/admin/set-plan-by-email`. Ela grava o plano
e deixa a assinatura como contrato manual ativo (`billing_provider=manual`, sem
data de fim), que nenhum aviso do Mercado Pago nem o cancelamento em um clique
derrubam. Escritório com cobrança ainda ativa no Mercado Pago é recusado (409):
cancele essa cobrança antes. As rotas de admin ficam **desligadas** por padrão
(403) e só devem ficar ligadas durante a operação.

1. Criar o token (uma vez; passo seu, ninguém mais lê o valor):

   ```bash
   openssl rand -hex 32 | tr -d '\n' | gcloud secrets create ADMIN_EMERGENCY_TOKEN --data-file=-
   ```

2. Ligar a rota por um tempo (gera uma revisão nova do serviço):

   ```bash
   gcloud run services update fiscwise-api --region southamerica-east1 \
     --update-secrets ADMIN_EMERGENCY_TOKEN=ADMIN_EMERGENCY_TOKEN:latest \
     --update-env-vars ADMIN_OPERATIONS_ALLOWED=true
   ```

3. Ativar o escritório pelo e-mail de um usuário dele (maiúsculas e espaços nas
   pontas não importam). O token vai numa variável do seu terminal, nunca no
   histórico nem em arquivo:

   ```bash
   read -rs ADMIN_TOKEN   # cole o valor do segredo e Enter
   curl -sS -X POST "<URL do Cloud Run>/api/v1/admin/set-plan-by-email" \
     -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" \
     -d '{"email": "<e-mail do dono do escritório>", "plan_slug": "enterprise"}'
   ```

   Resposta esperada: `"status": "updated"` com `"new_plan": "enterprise"`. Para
   conferir: `GET /api/v1/admin/tenant-by-email?email=...` com o mesmo token.
   Na aba Plano o escritório passa a ver "Contrato ativo", sem preço.

4. Desligar logo depois:

   ```bash
   gcloud run services update fiscwise-api --region southamerica-east1 \
     --remove-env-vars ADMIN_OPERATIONS_ALLOWED --remove-secrets ADMIN_EMERGENCY_TOKEN
   unset ADMIN_TOKEN
   ```

   O próximo deploy pelo workflow também volta ao estado desligado (ele usa só
   o `cloudrun.env.yaml` e a lista de segredos do passo 6).

Encerrar ou trocar um contrato: mesma rota com outro `plan_slug`. Enquanto a
assinatura for contrato manual, pagamento do Mercado Pago ligado a ela não é
aplicado sozinho: fica em `billing_webhook_events.error_message` como "Para
revisão manual". Toda chamada fica no log (`[ADMIN] plano do escritório ...`,
com o IP).

### 14. WhatsApp oficial da Meta (Lote N3)

O código está pronto e desligado (`WHATSAPP_PROVIDER=simulado`); o módulo também segue fora do menu em produção (flag `feature_whatsapp`, GER-01). Rota escolhida (D-16): a V-STACK vira Tech Provider na Meta, sem provedor pago. Cada escritório conecta o próprio número pelo Embedded Signup e cadastra o próprio cartão no WhatsApp Manager; a Meta cobra as conversas direto dele.

Passos do dono, nesta ordem:

1. Verificar a empresa V-STACK no Business Manager da Meta.
2. Criar o app (tipo Business) com o produto WhatsApp e pedir o acesso de Tech Provider.
3. No app, criar a configuração do Embedded Signup (versão 4) e anotar o ID dela.
4. Cadastrar o webhook do app: URL `<URL da API>/api/v1/whatsapp/webhooks/meta`, campo `messages`, e o token de verificação que você vai criar no passo 6.
5. Pedir a revisão do app (permissões `whatsapp_business_management` e `whatsapp_business_messaging`) com os 2 vídeos: um mostrando a conexão do número e outro enviando um modelo e respondendo dentro da janela. Aprovar os modelos de mensagem que o escritório vai usar (fora da janela de 24 h só modelo aprovado sai).
6. Segredos (Secret Manager, depois listar em `CLOUD_RUN_EXTRA_SECRETS`):
   ```bash
   printf '%s' 'SEGREDO_DO_APP' | gcloud secrets create META_APP_SECRET --data-file=-
   openssl rand -hex 32 | tr -d '\n' | gcloud secrets create META_WEBHOOK_VERIFY_TOKEN --data-file=-
   ```
7. Variáveis comuns (não são segredo) em `cloudrun.env.yaml`: `WHATSAPP_PROVIDER: meta_cloud`, `META_APP_ID`, `META_EMBEDDED_SIGNUP_CONFIG_ID` e, se a Meta mudar, `WHATSAPP_GRAPH_API_VERSION` (padrão `v27.0`).
8. Frontend: liberar na CSP de `frontend/public/_headers` o SDK e a janela da Meta (`script-src https://connect.facebook.net`, `frame-src https://www.facebook.com https://web.facebook.com` e `connect-src https://*.facebook.com`) e ligar o módulo (flag `feature_whatsapp`).

Como funciona depois de ligado:

- O webhook confere `X-Hub-Signature-256` (HMAC-SHA256 do corpo com `META_APP_SECRET`); sem o segredo ele recusa tudo (503). O escritório é achado pelo `phone_number_id` do número conectado. Isso substitui o segredo por escritório do SEG-04: com `meta_cloud` o endereço antigo `/whatsapp/webhooks/{tenant_id}` responde 410.
- O token de cada escritório fica cifrado com `CERT_ENCRYPTION_KEY` (tabela `whatsapp_connections`) e nunca sai pela API.
- Texto livre só até 24 h depois da última mensagem do cliente; fora disso a API responde 409 e a tela oferece o envio de modelo.
- Mídia recebida e resposta do assistente vão para a fila `background_jobs` (`whatsapp.meta_midia`, `whatsapp.assistente`).
- Assistente automático (WPP-03): desligado. Para ligar, `WHATSAPP_ASSISTENTE_ATIVO=true` (precisa de `OPENAI_API_KEY`). Ele só responde sobre o atendimento do escritório; pedido de uso geral recebe uma resposta fixa, sem IA.

## Quando houver clientes

1. Supabase Pro (backup diário gerenciado, sem pausa).
2. Cloud Run com `--min-instances 1` no workflow (sem partida a frio).
3. Resend Pro quando passar de 100 e-mails por dia.
