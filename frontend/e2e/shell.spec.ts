import { test, expect } from '@playwright/test'
import { installDemoApi } from './minicurso-demo-api'

/**
 * Casca do app no build de produção (Lote G): módulos em homologação fora do
 * menu e das rotas, busca no topo, atalho para o conteúdo e erros em português.
 */

const MODULOS_EM_HOMOLOGACAO = ['/notas-fiscais', '/notas-fiscais/nova', '/ecac', '/caixa-postal-fiscal', '/whatsapp']

test.describe('módulos em homologação (D-04)', () => {
  for (const path of MODULOS_EM_HOMOLOGACAO) {
    test(`${path} volta ao painel sem chamar a API do módulo`, async ({ browser }) => {
      const context = await browser.newContext()
      await installDemoApi(context)
      const page = await context.newPage()
      const chamadas: string[] = []
      page.on('request', (r) => {
        const url = r.url()
        if (/\/api\/v1\/(invoices|ecac|fiscal-mailbox|whatsapp)/.test(url)) chamadas.push(url)
      })
      await page.goto(path)
      await expect(page).toHaveURL(/\/painel$/)
      await expect(page.locator('main')).toBeVisible()
      expect(chamadas).toEqual([])
      await context.close()
    })
  }

  test('menu e busca não mostram os módulos; Calculadora e IA aparece', async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } })
    await installDemoApi(context)
    const page = await context.newPage()
    await page.goto('/painel')
    const nav = page.getByRole('navigation', { name: 'Navegação principal' })
    await expect(nav.getByRole('link', { name: 'Painel' })).toBeVisible()
    for (const nome of ['Notas fiscais', 'Central e-CAC', 'Caixa postal fiscal', 'WhatsApp']) {
      await expect(nav.getByRole('link', { name: nome })).toHaveCount(0)
    }
    await expect(nav.getByRole('link', { name: 'Calculadora e IA' })).toBeVisible()

    await page.getByRole('button', { name: 'Buscar (Ctrl+K)' }).click()
    const dialog = page.getByRole('dialog', { name: 'Buscar' })
    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('option', { name: 'Obrigações', exact: true })).toBeVisible()
    await expect(dialog.getByRole('option', { name: /WhatsApp/ })).toHaveCount(0)
    await expect(dialog.getByRole('option', { name: 'Notas fiscais' })).toHaveCount(0)
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await context.close()
  })
})

test('primeiro Tab mostra "Pular para o conteúdo" e leva ao <main>', async ({ browser }) => {
  const context = await browser.newContext()
  await installDemoApi(context)
  const page = await context.newPage()
  await page.goto('/painel')
  await expect(page.locator('main')).toBeVisible()
  await page.keyboard.press('Tab')
  const skip = page.getByRole('link', { name: 'Pular para o conteúdo' })
  await expect(skip).toBeFocused()
  await expect(skip).toBeVisible()
  await page.keyboard.press('Enter')
  await expect(page.locator('main#conteudo')).toBeFocused()
  await context.close()
})
