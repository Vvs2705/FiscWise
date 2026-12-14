import { test, expect } from './fixtures'

/**
 * Telas de entrada (Lote H): login, cadastro, confirmação de e-mail e portal.
 * Sem backend: as chamadas à API são simuladas com page.route.
 */

test('/login: vitrine sem nota inventada e texto do 2FA por plano (LOG-01, LOG-02)', async ({ page }) => {
  await page.goto('/login')
  await expect(page.getByRole('heading', { name: 'Entrar no FiscWise' })).toBeVisible()
  await expect(page.getByText('3 obrigações · 1 certificado')).toBeVisible()
  await expect(page.getByText('Certificado A1 vencendo')).toBeVisible()
  await expect(page.getByText('Exemplo ilustrativo', { exact: false })).toBeVisible()
  await expect(page.getByText('divergência', { exact: false })).toHaveCount(0)
  await expect(
    page.getByText('Verificação em 2 etapas: opcional nos planos Essencial, Intermediário e Premium, obrigatória no Enterprise.'),
  ).toBeVisible()
})

test('/login: erro aparece no formulário, sem toast (LOG-03)', async ({ page }) => {
  await page.route(/\/api\/v1\/auth\/login$/, (r) =>
    r.fulfill({
      status: 429,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Muitas tentativas. Tente de novo em 5 minutos.' }),
    }),
  )
  await page.goto('/login')
  await page.getByLabel('E-mail').fill('pessoa@example.com')
  await page.getByLabel('Senha', { exact: true }).fill('qualquer-coisa')
  await page.getByRole('button', { name: 'Entrar', exact: true }).click()
  await expect(page.locator('#login-error')).toHaveText('Muitas tentativas. Tente de novo em 5 minutos.')
  await expect(page.locator('[data-sonner-toast]')).toHaveCount(0)
  await expect(page.getByLabel('E-mail')).toHaveAttribute('aria-invalid', 'true')
})

test('rota protegida sem sessão leva ao login guardando a página pedida (LOG-04)', async ({ page }) => {
  await page.goto('/clientes')
  await expect(page).toHaveURL(/\/login\?next=%2Fclientes$/)
})

test('/register em 360 px: passos abaixo do título e sem rolagem lateral (PUB-06, CAD-02)', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 })
  await page.goto('/register')
  const h1 = page.getByRole('heading', { level: 1, name: 'Criar conta' })
  await expect(h1).toBeVisible()
  const passos = page.getByText('Passo 1 de 3', { exact: false })
  const h1Box = await h1.boundingBox()
  const passosBox = await passos.boundingBox()
  expect(passosBox!.y).toBeGreaterThan(h1Box!.y + h1Box!.height - 1)
  const largura = await page.evaluate(() => document.documentElement.scrollWidth)
  expect(largura).toBeLessThanOrEqual(360)
})

test('/confirmar-email: confirma o token e oferece entrar', async ({ page }) => {
  let corpo: unknown = null
  await page.route(/\/api\/v1\/auth\/verify-email$/, async (r) => {
    corpo = r.request().postDataJSON()
    await r.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ email_verified: true, message: 'E-mail confirmado.' }),
    })
  })
  await page.goto('/confirmar-email?token=abc.def.ghi')
  await expect(page.getByRole('heading', { name: 'E-mail confirmado' })).toBeVisible()
  expect(corpo).toEqual({ token: 'abc.def.ghi' })
  await expect(page.getByRole('link', { name: 'Entrar no FiscWise' })).toHaveAttribute('href', '/login')
})

test('/confirmar-email: link vencido mostra o motivo', async ({ page }) => {
  await page.route(/\/api\/v1\/auth\/verify-email$/, (r) =>
    r.fulfill({
      status: 400,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Link de confirmação inválido ou expirado. Peça um novo na sua conta.' }),
    }),
  )
  await page.goto('/confirmar-email?token=vencido')
  await expect(page.getByRole('heading', { name: 'Não deu para confirmar' })).toBeVisible()
  await expect(page.getByText('Link de confirmação inválido ou expirado', { exact: false })).toBeVisible()
})

test('/portal/login: rótulo ligado ao campo e aviso de uso único (PRT-03)', async ({ page }) => {
  await page.goto('/portal/login')
  await expect(page.getByRole('heading', { level: 1, name: 'Receba seu link de acesso' })).toBeVisible()
  await expect(page.getByLabel('E-mail')).toHaveAttribute('type', 'email')
  await expect(page.getByText('Acesso por link enviado ao seu e-mail, de uso único.')).toBeVisible()
})
