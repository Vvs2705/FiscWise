import { test, expect, measureVitals } from './fixtures'

/**
 * Páginas públicas, sem backend: renderizam, mostram o formulário e não
 * "pulam" (CLS <= 0,1, meta do Google). LCP só é registrado, não reprova:
 * a meta de LCP é da Frente C. Os valores vão para as anotações do
 * relatório do Playwright (e para o stdout, para colar no PR).
 */

const CLS_LIMIT = 0.1

const pages = [
  {
    path: '/login',
    title: /Entrar/,
    ready: (p: import('@playwright/test').Page) => p.getByRole('heading', { name: 'Entrar no FiscWise' }),
    field: (p: import('@playwright/test').Page) => p.getByLabel('E-mail'),
  },
  {
    path: '/register',
    title: /Criar conta/,
    ready: (p: import('@playwright/test').Page) => p.getByRole('heading', { name: 'Criar conta' }),
    field: (p: import('@playwright/test').Page) => p.getByLabel(/Nome do escritório/),
  },
]

for (const spec of pages) {
  test(`${spec.path}: renderiza o formulário e mantém CLS <= ${CLS_LIMIT}`, async ({ page }, testInfo) => {
    await page.goto(spec.path, { waitUntil: 'load' })

    await expect(page).toHaveTitle(spec.title)
    await expect(spec.ready(page)).toBeVisible()
    await expect(spec.field(page)).toBeVisible()
    await expect(page.locator('form button[type="submit"]').first()).toBeVisible()

    const vitals = await measureVitals(page)
    const project = testInfo.project.name
    testInfo.annotations.push(
      { type: 'FCP (ms)', description: String(vitals.fcp) },
      { type: 'LCP (ms)', description: String(vitals.lcp) },
      { type: 'CLS', description: String(vitals.cls) },
    )
    console.log(`[vitals] ${project} ${spec.path} FCP=${vitals.fcp}ms LCP=${vitals.lcp}ms CLS=${vitals.cls}`)

    expect(vitals.lcp, 'LCP precisa ser observado').not.toBeNull()
    expect(vitals.cls, `CLS ${vitals.cls} acima de ${CLS_LIMIT}`).toBeLessThanOrEqual(CLS_LIMIT)
  })
}

test('/: página inicial pública mostra o H1 e o cadastro', async ({ page }) => {
  await page.goto('/', { waitUntil: 'load' })

  await expect(page).toHaveTitle(/obrigações e carteira de clientes/)
  const h1 = page.getByRole('heading', { level: 1 })
  await expect(h1).toHaveCount(1)
  await expect(h1).toHaveText('Sua carteira de clientes em dia, sem planilha e sem prazo perdido.')
  await expect(page.getByRole('link', { name: 'Testar grátis por 14 dias' }).first()).toBeVisible()
})

test('/: planos e preços sem plano Gratuito e com o teste grátis em cada plano', async ({ page }) => {
  const { DEMO_PLANS } = await import('./minicurso-demo-api')
  await page.route(/\/api\/v1\/subscription\/plans/, (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(DEMO_PLANS) }),
  )
  await page.goto('/')
  await page.getByRole('link', { name: 'Ver planos e preços' }).click()
  await expect(page.getByRole('heading', { name: 'Planos e preços' })).toBeInViewport()
  const teste = page.getByRole('link', { name: 'Começar teste grátis' }).first()
  await expect(teste).toBeVisible()
  await expect(teste).toHaveAttribute('href', '/register')
  await expect(page.getByRole('heading', { name: 'Gratuito' })).toHaveCount(0)
  await expect(page.getByText('Sem multa', { exact: false }).first()).toBeVisible()
})

/* PUB-06: celular estreito (360×740). Nada pode vazar na horizontal e o
   convite ao teste grátis precisa aparecer sem rolar de lado. */
test.describe('rotas públicas em 360×740', () => {
  test.use({ viewport: { width: 360, height: 740 } })

  const rotas: Array<{ path: string; cta?: string }> = [
    { path: '/', cta: 'Testar grátis por 14 dias' },
    { path: '/precos', cta: 'Testar grátis por 14 dias' },
    { path: '/faq/', cta: 'Testar grátis por 14 dias' },
    { path: '/termos' },
    { path: '/privacidade' },
    { path: '/dpa' },
    { path: '/login' },
    { path: '/register' },
    { path: '/esqueci-senha' },
    { path: '/rota-que-nao-existe' },
  ]

  for (const { path, cta } of rotas) {
    test(`${path}: sem rolagem horizontal${cta ? ' e com o CTA visível' : ''}`, async ({ page }) => {
      await page.goto(path, { waitUntil: 'load' })
      await expect(page.locator('body')).not.toBeEmpty()
      const largura = await page.evaluate(() => document.documentElement.scrollWidth)
      expect(largura, `scrollWidth ${largura} em ${path}`).toBeLessThanOrEqual(360)
      if (cta) await expect(page.getByRole('link', { name: cta }).first()).toBeVisible()
    })
  }
})

test('FAQ pública: diz que ainda não emite nota e volta para a página inicial', async ({ page }) => {
  await page.goto('/faq/')
  await expect(page.getByText('Ainda não. A emissão de NFS-e', { exact: false })).toBeVisible()
  const jsonLd = await page.locator('script[type="application/ld+json"]').textContent()
  expect(jsonLd).toContain('Ainda não. A emissão de NFS-e')
  await expect(page.getByRole('link', { name: '← FiscWise' })).toHaveAttribute('href', '/')
})

test('404: leva à página inicial e oferece entrar a quem não tem sessão', async ({ page }) => {
  await page.goto('/rota-que-nao-existe')
  await expect(page.getByRole('heading', { name: 'Página não encontrada' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Ir para a página inicial' })).toHaveAttribute('href', '/')
  await expect(page.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/login')
})

test('Termos: a logo leva ao início e "Voltar" retorna à página anterior', async ({ page }) => {
  await page.goto('/login')
  await page.getByRole('link', { name: 'Termos' }).first().click()
  await expect(page).toHaveURL(/\/termos$/)
  await expect(page.getByRole('link', { name: 'FiscWise, página inicial' })).toHaveAttribute('href', '/')
  // Chegou por um link da aplicação: "Voltar" usa navigate(-1) e volta ao login.
  await page.getByRole('button', { name: 'Voltar' }).click()
  await expect(page).toHaveURL(/\/login$/)
})
