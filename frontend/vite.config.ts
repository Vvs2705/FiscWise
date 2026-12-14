/// <reference types="vitest/config" />
import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'
import path from 'path'
import fs from 'node:fs'
import { createHash } from 'node:crypto'
import type { OutputChunk } from 'rollup'
import { renderPlanCards, renderPlansFallback } from './src/features/subscription/precosHtml'
import type { Plan } from './src/lib/hooks/useSubscription'

/**
 * Cloudflare Web Analytics (grátis, sem cookies, inclui Core Web Vitals).
 * Injeta o beacon no index.html SÓ quando VITE_CF_BEACON_TOKEN existe no
 * build (variável do projeto no Cloudflare Pages — ver DEPLOY.md, passo 9).
 * Sem token, o HTML sai idêntico. O token é validado (hex de 32) para não
 * permitir injeção de HTML por variável mal preenchida.
 */
function cloudflareBeacon(): Plugin {
  let token = ''
  return {
    name: 'fiscwise:cloudflare-beacon',
    apply: 'build',
    configResolved(config) {
      const raw = String(config.env.VITE_CF_BEACON_TOKEN ?? '').trim()
      if (raw && !/^[a-f0-9]{32}$/i.test(raw)) {
        config.logger.warn('[cloudflare-beacon] VITE_CF_BEACON_TOKEN inválido (esperado hex de 32); beacon não injetado.')
        return
      }
      token = raw
    },
    transformIndexHtml() {
      if (!token) return
      return [
        {
          tag: 'script',
          attrs: {
            defer: true,
            src: 'https://static.cloudflareinsights.com/beacon.min.js',
            'data-cf-beacon': JSON.stringify({ token }),
          },
          injectTo: 'body',
        },
      ]
    },
  }
}

/**
 * Trava de segurança do build (docs/audit/PROTECAO_CONTRA_COPIA.md).
 * Derruba o build — e com ele o deploy no Cloudflare Pages — se o dist sair
 * com source map (que entregaria o código-fonte original) ou com algo que
 * parece segredo de servidor. Tudo que vai para o navegador é público.
 */
const SEGREDOS_PROIBIDOS: Array<[string, RegExp]> = [
  ['chave secreta do Stripe', /\b[sr]k_(live|test)_[0-9A-Za-z]{10,}/],
  ['chave privada', /-----BEGIN [A-Z ]*PRIVATE KEY-----/],
  ['chave da API do Resend', /\bre_[A-Za-z0-9]{8,}_[A-Za-z0-9]{10,}/],
  ['chave service_role do Supabase', /SUPABASE_SERVICE_ROLE|SERVICE_ROLE_KEY/],
  ['segredo do JWT', /JWT_SECRET_KEY/],
]

function guardaBuild(): Plugin {
  return {
    name: 'fiscwise:guarda-build',
    apply: 'build',
    generateBundle(_options, bundle) {
      const problemas: string[] = []
      for (const [nome, item] of Object.entries(bundle)) {
        if (nome.endsWith('.map')) problemas.push(`${nome}: source map no build`)
        const codigo = item.type === 'chunk' ? item.code : typeof item.source === 'string' ? item.source : ''
        if (!codigo) continue
        if (/[#@] sourceMappingURL=/.test(codigo)) problemas.push(`${nome}: aponta para source map`)
        for (const [rotulo, re] of SEGREDOS_PROIBIDOS) {
          if (re.test(codigo)) problemas.push(`${nome}: parece conter ${rotulo}`)
        }
      }
      if (problemas.length) {
        this.error(`Build bloqueado para não expor código ou segredo:\n- ${problemas.join('\n- ')}`)
      }
    },
  }
}

/**
 * Pré-renderiza a página estática /precos (precos.html) com o catálogo que a
 * API devolve no momento do build (GET /api/v1/subscription/plans), para
 * buscadores e prévias de link lerem os planos sem rodar JavaScript. No
 * navegador, src/precos.ts busca de novo e substitui: o preço exibido é sempre
 * o do banco. Se a API não responder no build, sai o aviso de carregamento e
 * o script preenche depois; o build não falha por isso.
 */
function precosPrerender(): Plugin {
  let apiUrl = ''
  let logger: { info(msg: string): void; warn(msg: string): void } = console
  return {
    name: 'fiscwise:precos-prerender',
    apply: 'build',
    configResolved(config) {
      apiUrl = String(config.env.VITE_API_URL || 'https://fiscwise-api-45ckqevl6a-rj.a.run.app').replace(/\/+$/, '')
      logger = config.logger
    },
    transformIndexHtml: {
      order: 'pre',
      async handler(html, ctx) {
        if (!html.includes('<!--precos:planos-->')) return html
        let cards = ''
        try {
          const res = await fetch(`${apiUrl}/api/v1/subscription/plans`, { signal: AbortSignal.timeout(8000) })
          if (!res.ok) throw new Error(`HTTP ${res.status}`)
          cards = renderPlanCards((await res.json()) as Plan[])
          logger.info(`[precos] ${path.basename(ctx.filename)} pré-renderizado com o catálogo de ${apiUrl}`)
        } catch (err) {
          logger.warn(`[precos] catálogo indisponível no build (${String(err)}); a página carrega os preços no navegador.`)
        }
        return html.replace('<!--precos:planos-->', cards || renderPlansFallback('loading'))
      },
    },
  }
}

/**
 * LCP do /login e do /register (docs/audit/DIAGNOSTICO_A0_PERFORMANCE.md):
 * as páginas são lazy, então o navegador só descobria o chunk da tela DEPOIS
 * de baixar e rodar a entrada (uma ida e volta a mais em rede lenta). Este
 * plugin põe no index.html um script mínimo que, só nessas rotas, cria
 * <link rel="modulepreload"> para o chunk da página e os imports estáticos
 * dele, em paralelo com a entrada. O hash do script vai para a CSP do
 * _headers gerado (script-src), para valer também quando a CSP sair do
 * Report-Only.
 */
function preloadRotasPublicas(): Plugin {
  // PERF-01: o GoogleAuthProvider também é lazy e envolve as duas telas; sem
  // preload ele só era pedido depois do React rodar (mais uma ida e volta).
  const ROTAS: Record<string, string[]> = {
    '/login': ['src/pages/LoginPage.tsx', 'src/components/GoogleAuthProvider.tsx'],
    '/register': ['src/pages/RegisterPage.tsx', 'src/components/GoogleAuthProvider.tsx'],
  }
  let outDir = ''
  let hashScript = ''
  return {
    name: 'fiscwise:preload-rotas-publicas',
    apply: 'build',
    configResolved(config) {
      outDir = path.resolve(config.root, config.build.outDir)
    },
    transformIndexHtml: {
      order: 'post',
      handler(html, ctx) {
        if (!ctx.bundle || !ctx.filename.replace(/\\/g, '/').endsWith('/index.html')) return html
        const chunks = Object.values(ctx.bundle).filter((c): c is OutputChunk => c.type === 'chunk')
        const porArquivo = new Map(chunks.map((c) => [c.fileName, c]))
        const mapa: Record<string, string[]> = {}
        for (const [rota, modulos] of Object.entries(ROTAS)) {
          const paginas = modulos
            .map((modulo) => chunks.find((c) => (c.facadeModuleId ?? '').replace(/\\/g, '/').endsWith(modulo)))
            .filter((c): c is OutputChunk => Boolean(c))
          if (!paginas.length) continue
          const arquivos = new Set<string>()
          const visitar = (c: OutputChunk) => {
            if (arquivos.has(c.fileName)) return
            arquivos.add(c.fileName)
            for (const f of c.imports) {
              const dep = porArquivo.get(f)
              if (dep) visitar(dep)
            }
          }
          paginas.forEach(visitar)
          // O que o index.html já pré-carrega não precisa de outro link.
          mapa[rota] = [...arquivos].filter((f) => !html.includes(f))
        }
        // PERF-01: a fonte da interface (Geist, latin) é pedida junto com a
        // entrada. Sem isso ela só saía depois do CSS aplicado e a troca de
        // fonte virava o LCP do /login, ~0,7 s depois do primeiro desenho.
        const geist = Object.keys(ctx.bundle).find((f) => /geist-latin-wght-normal-[^/]+\.woff2$/.test(f))
        if (geist && !html.includes(geist)) {
          html = html.replace(
            '</title>',
            `</title>\n    <link rel="preload" as="font" type="font/woff2" crossorigin href="/${geist}" />`,
          )
        }
        if (!Object.keys(mapa).length) return html
        const js =
          `(function(){var m=${JSON.stringify(mapa)};var p=location.pathname.replace(/\\/+$/,'');var l=m[p];if(!l)return;` +
          `for(var i=0;i<l.length;i++){var e=document.createElement('link');e.rel='modulepreload';e.crossOrigin='';e.href='/'+l[i];document.head.appendChild(e)}})()`
        hashScript = createHash('sha256').update(js).digest('base64')
        // Antes de qualquer <link rel="stylesheet">: um script embutido depois
        // de uma folha de estilo espera o CSS baixar para rodar, e os chunks da
        // tela só começavam a baixar ~2 s depois em 4G lento.
        const css = html.search(/<link rel="stylesheet"/)
        return css >= 0 ? `${html.slice(0, css)}<script>${js}</script>\n    ${html.slice(css)}` : html.replace('</head>', `<script>${js}</script></head>`)
      },
    },
    closeBundle() {
      // Recalcula os hashes de TODOS os scripts embutidos (tema, este preload)
      // das páginas geradas e grava no script-src do _headers. Um hash fixo à
      // mão ficava velho quando o script do tema mudava.
      const arquivo = path.join(outDir, '_headers')
      if (!fs.existsSync(arquivo)) return
      const hashes = new Set<string>()
      for (const pagina of ['index.html', 'precos.html']) {
        const f = path.join(outDir, pagina)
        if (!fs.existsSync(f)) continue
        const html = fs.readFileSync(f, 'utf8')
        for (const m of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) {
          hashes.add(`'sha256-${createHash('sha256').update(m[1]).digest('base64')}'`)
        }
      }
      if (hashScript) hashes.add(`'sha256-${hashScript}'`)
      const texto = fs.readFileSync(arquivo, 'utf8')
      const novo = texto.replace(/script-src 'self'((?: 'sha256-[^']+')*)/g, `script-src 'self' ${[...hashes].join(' ')}`)
      fs.writeFileSync(arquivo, novo)
    },
  }
}

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [
    react(),
    cloudflareBeacon(),
    guardaBuild(),
    precosPrerender(),
    preloadRotasPublicas(),
    // PWA offline-first (docs/arquitetura/OFFLINE_SYNC.md, seção 7.1).
    // registerType 'prompt': a versão nova do app só assume quando o usuário
    // clica em "Atualizar" (src/lib/offline/pwa.ts). 'autoUpdate' recarregaria a
    // aba sozinho e poderia descartar um formulário em preenchimento; os dados
    // da outbox ficam no IndexedDB de qualquer forma.
    VitePWA({
      registerType: 'prompt',
      injectRegister: false,
      includeAssets: ['favicon.svg', 'apple-touch-icon.png', 'robots.txt'],
      manifest: {
        name: 'FiscWise',
        short_name: 'FiscWise',
        description: 'Gestão contábil e fiscal para escritórios de contabilidade.',
        lang: 'pt-BR',
        dir: 'ltr',
        display: 'standalone',
        start_url: '/painel',
        scope: '/',
        theme_color: '#e05e18',
        background_color: '#0b1020',
        icons: [
          { src: '/pwa-192x192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
          { src: '/pwa-512x512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
          { src: '/pwa-maskable-512x512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      workbox: {
        // App shell: HTML, JS, CSS, fontes e ícones do build.
        globPatterns: ['**/*.{js,css,html,svg,png,ico,woff,woff2}'],
        maximumFileSizeToCacheInBytes: 5 * 1024 * 1024,
        navigateFallback: '/index.html',
        navigateFallbackDenylist: [/^\/api\//],
        cleanupOutdatedCaches: true,
        // Background Sync: o SW só avisa as abas (public/sw-sync.js).
        importScripts: ['/sw-sync.js'],
        runtimeCaching: [
          {
            // Leituras da API para as telas de consulta (seção 3.2). Só GET e
            // nunca /sync/*, /auth/*, nem dados de conta, certificados ou do
            // portal do cliente (SEG-05): esses não ficam em disco. Validade de
            // 24 h (decisão D-10). A API fica em outra origem em produção, por
            // isso o teste é pelo caminho. A lista fica aqui dentro porque o
            // workbox copia o corpo desta função para o service worker.
            urlPattern: ({ url, request }) =>
              request.method === 'GET' &&
              url.pathname.startsWith('/api/v1/') &&
              ![
                '/api/v1/sync/',
                '/api/v1/auth/',
                '/api/v1/account/',
                '/api/v1/certificados',
                '/api/v1/portal/',
              ].some((prefixo) => url.pathname.startsWith(prefixo)),
            handler: 'NetworkFirst',
            method: 'GET',
            options: {
              // Mesmo nome de API_CACHE_NAME (src/lib/offline/db.ts): apagado no logout.
              cacheName: 'fiscwise-api',
              networkTimeoutSeconds: 8,
              expiration: { maxEntries: 300, maxAgeSeconds: 24 * 60 * 60 },
              cacheableResponse: { statuses: [200] },
            },
          },
          // As fontes são servidas pelo próprio site (PERF-04): sem cache do Google Fonts.
        ],
      },
      devOptions: { enabled: false },
    }),
  ],
  test: {
    // e2e/ holds Playwright specs (run separately) — vitest must not collect them.
    exclude: ['e2e/**', 'node_modules/**', 'dist/**'],
    // Testes da camada offline usam IndexedDB falso (fake-indexeddb).
    setupFiles: ['./src/lib/offline/test-setup.ts'],
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  // Proteção contra cópia (docs/audit/PROTECAO_CONTRA_COPIA.md): o build de
  // produção sai minificado, sem `debugger` e sem source map. Não ligar
  // `sourcemap` aqui: ele publicaria o código-fonte original junto com o site.
  // Se um dia os mapas forem para o Sentry, usar 'hidden' + upload + apagar os
  // .map do dist (o plugin guardaBuild abaixo barra .map no deploy).
  esbuild: { drop: ['debugger'] },
  build: {
    // Navegadores alvo já suportam ES2020; evita transpilar/polyfills extras.
    target: 'es2020',
    cssCodeSplit: true,
    sourcemap: false,
    minify: 'esbuild',
    // Todos os navegadores alvo suportam <link rel="modulepreload">; o polyfill
    // só adicionaria bytes ao chunk de entrada.
    modulePreload: { polyfill: false },
    // Raise warning threshold — each individual chunk should still be small
    // but the total app may legitimately exceed 500 kB after splitting.
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      // Duas páginas: o app (index.html) e a página estática de preços.
      input: {
        main: path.resolve(__dirname, 'index.html'),
        precos: path.resolve(__dirname, 'precos.html'),
      },
      output: {
        // Aviso de autoria em cada arquivo JS do app (comentário /*! sobrevive à
        // minificação). Serve de prova de origem se o código aparecer copiado.
        banner: (chunk) =>
          chunk.name.startsWith('vendor-')
            ? ''
            : `/*! FiscWise (c) ${new Date().getFullYear()} VStack Solutions. Software proprietario, todos os direitos reservados. Copia, engenharia reversa e redistribuicao proibidas (Lei 9.609/1998). */`,
        manualChunks(id) {
          const m = id.replace(/\\/g, '/')
          // Core React ecosystem — cached independently from app code
          if (/\/node_modules\/(react|react-dom|react-router|react-router-dom|scheduler)\//.test(m)) return 'vendor-react'
          // Data fetching
          if (m.includes('/node_modules/@tanstack/')) return 'vendor-query'
          // Heavy UI libraries
          if (/\/node_modules\/(framer-motion|motion-dom|motion-utils)\//.test(m)) return 'vendor-motion'
          // Form handling
          if (/\/node_modules\/(react-hook-form|@hookform|zod)\//.test(m)) return 'vendor-form'
          // Utilities
          if (/\/node_modules\/(axios|zustand|class-variance-authority|clsx|tailwind-merge)\//.test(m)) return 'vendor-utils'
          // PERF-01: a base visual da entrada (botão, campo, casca do login e do
          // cadastro) num chunk só. Em 4G lento cada arquivo a mais é uma ida e
          // volta de 400 ms disputando as 6 conexões do navegador.
          if (
            /\/src\/(components\/ui\/(Button|Input|formFieldContext)|components\/ThemeToggle|lib\/company)\.tsx?$/.test(m) ||
            /\/src\/features\/auth\/components\//.test(m)
          )
            return 'entrada'
          return undefined
        },
      },
    },
  },
})
