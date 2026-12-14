import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { initTheme } from '@/lib/hooks/useTheme';

// Aplica o tema salvo antes do primeiro render para evitar flash
initTheme();

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ProtectedRoute } from '@/components/ProtectedRoute';
import { RouteTitle } from '@/lib/RouteTitle';
import { OfflineProvider } from '@/lib/offline/OfflineProvider';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Logo } from '@/components/Logo';
import { isFeatureEnabled } from '@/lib/featureFlags';
import { installPreloadRecovery } from '@/lib/preloadRecovery';

// Deploy novo com a aba aberta: chunk antigo some; recarrega uma única vez.
installPreloadRecovery();

// ─── Casca e provedores sob demanda (fora do chunk index) ────────────────────
// AppShell = MotionConfig (framer-motion) + DashboardLayout + busca global.
const AppShell           = lazy(() => import('@/components/AppShell'));
// Provider do Google só nas rotas com GoogleLogin; evita o script do Google no resto.
const GoogleAuthProvider = lazy(() => import('@/components/GoogleAuthProvider'));
// sonner em chunk próprio; baixa em paralelo com a página.
const Toaster            = lazy(() => import('sonner').then(m => ({ default: m.Toaster })));

// ─── Existing pages (lazy) ──────────────────────────────────────────────────
const LandingPage      = lazy(() => import('@/pages/LandingPage').then(m => ({ default: m.LandingPage })));
const LoginPage        = lazy(() => import('@/pages/LoginPage').then(m => ({ default: m.LoginPage })));
const RegisterPage     = lazy(() => import('@/pages/RegisterPage').then(m => ({ default: m.RegisterPage })));
const CompleteSignupPage = lazy(() => import('@/pages/CompleteSignupPage').then(m => ({ default: m.CompleteSignupPage })));
const NotFoundPage     = lazy(() => import('@/pages/NotFoundPage').then(m => ({ default: m.NotFoundPage })));
const DashboardPage    = lazy(() => import('@/pages/DashboardPage').then(m => ({ default: m.DashboardPage })));
const ClientsPage      = lazy(() => import('@/pages/ClientsPage').then(m => ({ default: m.ClientsPage })));
const DocumentsPage    = lazy(() => import('@/pages/DocumentsPage').then(m => ({ default: m.DocumentsPage })));
const CertificatesPage = lazy(() => import('@/pages/CertificatesPage').then(m => ({ default: m.CertificatesPage })));
const FinancePage      = lazy(() => import('@/pages/FinancePage').then(m => ({ default: m.FinancePage })));
const SettingsPage     = lazy(() => import('@/pages/SettingsPage').then(m => ({ default: m.SettingsPage })));
const CalculatorPage   = lazy(() => import('@/pages/Calculator').then(m => ({ default: m.CalculatorPage })));
const ObrigacoesPage   = lazy(() => import('@/pages/ObrigacoesPage').then(m => ({ default: m.ObrigacoesPage })));
const PortalLoginPage  = lazy(() => import('@/pages/PortalLoginPage').then(m => ({ default: m.PortalLoginPage })));
const ForgotPasswordPage = lazy(() => import('@/pages/ForgotPasswordPage').then(m => ({ default: m.ForgotPasswordPage })));
const ResetPasswordPage  = lazy(() => import('@/pages/ResetPasswordPage').then(m => ({ default: m.ResetPasswordPage })));
const AceitarConviteEquipePage = lazy(() => import('@/pages/AceitarConviteEquipePage').then(m => ({ default: m.AceitarConviteEquipePage })));
const ConfirmEmailPage   = lazy(() => import('@/pages/ConfirmEmailPage').then(m => ({ default: m.ConfirmEmailPage })));
const TermsPage        = lazy(() => import('@/pages/TermsPage').then(m => ({ default: m.TermsPage })));
const PrivacyPage      = lazy(() => import('@/pages/PrivacyPage').then(m => ({ default: m.PrivacyPage })));
const DpaPage          = lazy(() => import('@/pages/DpaPage').then(m => ({ default: m.DpaPage })));
const ClientDetailPage = lazy(() => import('@/pages/ClientDetailPage'));
const MinicursoPage    = lazy(() => import('@/pages/MinicursoPage').then(m => ({ default: m.MinicursoPage })));
const SyncPage          = lazy(() => import('@/pages/SyncPage').then(m => ({ default: m.SyncPage })));
const WhatsAppInboxPage = lazy(() => import('@/pages/WhatsAppInboxPage').then(m => ({ default: m.WhatsAppInboxPage })));

// ─── Feature pages (new) ────────────────────────────────────────────────────
const FocoPage                  = lazy(() => import('@/pages/FocoPage').then(m => ({ default: m.FocoPage })));
const FiscalMailboxPage         = lazy(() => import('@/pages/FiscalMailboxPage').then(m => ({ default: m.FiscalMailboxPage })));
const MonthlyClosingsPage       = lazy(() => import('@/pages/MonthlyClosingsPage').then(m => ({ default: m.MonthlyClosingsPage })));
const MonthlyClosingDetailPage  = lazy(() => import('@/pages/MonthlyClosingDetailPage').then(m => ({ default: m.MonthlyClosingDetailPage })));
const PowersOfAttorneyPage      = lazy(() => import('@/pages/PowersOfAttorneyPage').then(m => ({ default: m.PowersOfAttorneyPage })));
const ReportsPage               = lazy(() => import('@/pages/ReportsPage').then(m => ({ default: m.ReportsPage })));
const PortalDashboardPage       = lazy(() => import('@/pages/PortalDashboardPage').then(m => ({ default: m.PortalDashboardPage })));
const PortalClientePage         = lazy(() => import('@/pages/PortalClientePage').then(m => ({ default: m.PortalClientePage })));
const AjustesFiscaisPage        = lazy(() => import('@/pages/AjustesFiscaisPage').then(m => ({ default: m.AjustesFiscaisPage })));
const EquipeAjustesPage         = lazy(() => import('@/pages/EquipeAjustesPage').then(m => ({ default: m.EquipeAjustesPage })));

// ─── Feature module pages ───────────────────────────────────────────────────
const InvoicesListPage  = lazy(() => import('@/features/invoices/pages/InvoicesListPage').then(m => ({ default: m.InvoicesListPage })));
const InvoiceDetailPage = lazy(() => import('@/features/invoices/pages/InvoiceDetailPage').then(m => ({ default: m.InvoiceDetailPage })));
const InvoiceNewPage    = lazy(() => import('@/features/invoices/pages/InvoiceNewPage').then(m => ({ default: m.InvoiceNewPage })));
const InvoiceEmitPage   = lazy(() => import('@/features/invoices/pages/InvoiceEmitPage').then(m => ({ default: m.InvoiceEmitPage })));
const EcacCentralPage   = lazy(() => import('@/features/ecac/pages/EcacCentralPage').then(m => ({ default: m.EcacCentralPage })));
const GuiasListPage     = lazy(() => import('@/features/guias/pages/GuiasListPage').then(m => ({ default: m.GuiasListPage })));
const GuiaDetailPage    = lazy(() => import('@/features/guias/pages/GuiaDetailPage').then(m => ({ default: m.GuiaDetailPage })));

// Skeleton do painel exibido enquanto uma tela do app carrega. Só classes
// Tailwind, sem componentes de ui/, para não puxar dependências para o chunk index.
function PageLoader() {
  return (
    <div
      className="min-h-screen bg-background p-5 md:p-6"
      role="status"
      aria-busy="true"
      aria-label="Carregando"
    >
      <div className="mx-auto max-w-5xl animate-pulse space-y-4">
        <div className="h-7 w-48 rounded-md bg-muted" />
        <div className="h-4 w-72 max-w-full rounded-md bg-muted" />
        <div className="grid gap-4 pt-2 sm:grid-cols-3">
          <div className="h-24 rounded-lg bg-muted" />
          <div className="h-24 rounded-lg bg-muted" />
          <div className="h-24 rounded-lg bg-muted" />
        </div>
        <div className="h-64 rounded-lg bg-muted" />
      </div>
    </div>
  );
}

// Carregamento leve das rotas públicas (landing, login, termos...): a marca
// centralizada no lugar do esqueleto de painel, que não tem nada a ver com elas.
function PublicLoader() {
  return (
    <div
      className="flex min-h-screen items-center justify-center bg-background"
      role="status"
      aria-busy="true"
      aria-label="Carregando"
    >
      <div className="animate-pulse text-foreground motion-reduce:animate-none">
        <Logo variant="full" theme="auto" size={36} />
      </div>
    </div>
  );
}

/** Rota pública com o carregamento leve próprio. */
function Public({ children }: { children: ReactNode }) {
  return <Suspense fallback={<PublicLoader />}>{children}</Suspense>;
}

/**
 * Módulo desligado nesta versão (D-04): a rota direta volta ao painel sem
 * baixar a tela nem chamar a API.
 */
function FeatureRoute({ feature, children }: { feature: string; children: ReactNode }) {
  if (!isFeatureEnabled(feature)) return <Navigate to="/painel" replace />;
  return <>{children}</>;
}

/** Toaster segue o tema claro/escuro da tela (classe `dark` no <html>). */
function ThemedToaster() {
  const [theme, setTheme] = useState<'light' | 'dark'>(() =>
    document.documentElement.classList.contains('dark') ? 'dark' : 'light',
  );
  useEffect(() => {
    const root = document.documentElement;
    const observer = new MutationObserver(() =>
      setTheme(root.classList.contains('dark') ? 'dark' : 'light'),
    );
    observer.observe(root, { attributes: true, attributeFilter: ['class'] });
    return () => observer.disconnect();
  }, []);
  return <Toaster position="top-right" theme={theme} richColors closeButton />;
}

// Defaults de cache: evita refetch a cada navegação (staleTime 0 gerava
// tráfego excessivo no banco). As queryKeys das páginas não mudam.
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      gcTime: 5 * 60_000,
      retry: 1,
      refetchOnWindowFocus: false,
      refetchOnReconnect: true,
    },
  },
});


/** /assinatura: atalho fácil de lembrar para Configurações › Plano (mantém ?plano=). */
function AssinaturaRedirect() {
  const { search } = useLocation();
  const params = new URLSearchParams(search);
  params.set('aba', 'plano');
  return <Navigate to={`/configuracoes?${params.toString()}`} replace />;
}

function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <OfflineProvider>
        <BrowserRouter>
          <RouteTitle />
          <Suspense fallback={<PageLoader />}>
            <Routes>
              {/* Public routes */}
              <Route path="/"            element={<Public><LandingPage /></Public>} />
              <Route path="/login"       element={<Public><GoogleAuthProvider><LoginPage /></GoogleAuthProvider></Public>} />
              <Route path="/register"    element={<Public><GoogleAuthProvider><RegisterPage /></GoogleAuthProvider></Public>} />
              <Route path="/portal/login" element={<Public><PortalLoginPage /></Public>} />
              <Route path="/esqueci-senha"   element={<Public><ForgotPasswordPage /></Public>} />
              <Route path="/redefinir-senha" element={<Public><ResetPasswordPage /></Public>} />
              <Route path="/convite-equipe" element={<Public><AceitarConviteEquipePage /></Public>} />
              <Route path="/confirmar-email" element={<Public><ConfirmEmailPage /></Public>} />
              <Route path="/concluir-cadastro" element={<Public><CompleteSignupPage /></Public>} />
              <Route path="/termos"      element={<Public><TermsPage /></Public>} />
              <Route path="/privacidade" element={<Public><PrivacyPage /></Public>} />
              <Route path="/dpa"         element={<Public><DpaPage /></Public>} />
              <Route path="/404"         element={<Public><NotFoundPage /></Public>} />

              {/* Portal do cliente final (role client) — fora do layout da equipe */}
              <Route
                path="/portal/dashboard"
                element={
                  <ProtectedRoute area="portal">
                    <PortalDashboardPage />
                  </ProtectedRoute>
                }
              />

              {/* Protected app routes (layout sem caminho; "/" é sempre a página inicial pública) */}
              <Route
                element={
                  <ProtectedRoute>
                    <AppShell />
                  </ProtectedRoute>
                }
              >
                {/* ── Operação diária ──────────────────────────────────── */}
                <Route path="painel"  element={<DashboardPage />} />
                <Route path="foco"    element={<FocoPage />} />

                {/* ── Gestão ───────────────────────────────────────────── */}
                <Route path="clientes"     element={<ClientsPage />} />
                <Route path="clientes/:id" element={<ClientDetailPage />} />
                <Route path="fechamento"   element={<MonthlyClosingsPage />} />
                <Route path="fechamento/:id" element={<MonthlyClosingDetailPage />} />
                <Route path="obrigacoes"   element={<ObrigacoesPage />} />
                <Route path="documentos"   element={<DocumentsPage />} />

                {/* ── Fiscal ───────────────────────────────────────────── */}
                <Route path="notas-fiscais"           element={<FeatureRoute feature="feature_nfse"><InvoicesListPage /></FeatureRoute>} />
                <Route path="notas-fiscais/nova"      element={<FeatureRoute feature="feature_nfse"><InvoiceNewPage /></FeatureRoute>} />
                <Route path="notas-fiscais/:id"       element={<FeatureRoute feature="feature_nfse"><InvoiceDetailPage /></FeatureRoute>} />
                <Route path="notas-fiscais/:id/emitir" element={<FeatureRoute feature="feature_nfse"><InvoiceEmitPage /></FeatureRoute>} />
                <Route path="ecac"                    element={<FeatureRoute feature="feature_ecac"><EcacCentralPage /></FeatureRoute>} />
                <Route path="guias"                   element={<GuiasListPage />} />
                <Route path="guias/:id"               element={<GuiaDetailPage />} />
                <Route path="caixa-postal-fiscal"     element={<FeatureRoute feature="feature_fiscal_mailbox"><FiscalMailboxPage /></FeatureRoute>} />
                <Route path="procuracoes"             element={<PowersOfAttorneyPage />} />
                <Route path="certificados"            element={<CertificatesPage />} />
                <Route path="ajustes-fiscais"         element={<AjustesFiscaisPage />} />
                <Route path="equipe/ajustes-fiscais"  element={<EquipeAjustesPage />} />

                {/* ── Financeiro & Canais ──────────────────────────────── */}
                <Route path="financeiro"   element={<FinancePage />} />
                <Route path="whatsapp"     element={<FeatureRoute feature="feature_whatsapp"><WhatsAppInboxPage /></FeatureRoute>} />
                <Route path="portal"       element={<PortalClientePage />} />
                <Route path="relatorios"   element={<ReportsPage />} />

                {/* ── Sistema ──────────────────────────────────────────── */}
                <Route path="aprender"     element={<Navigate to="/minicurso" replace />} />
                <Route path="minicurso"    element={<MinicursoPage />} />
                <Route path="configuracoes" element={<SettingsPage />} />
                <Route path="sincronizacao" element={<SyncPage />} />
                <Route path="calculadora"  element={<CalculatorPage />} />

                {/* ── Legacy redirects ─────────────────────────────────── */}
                <Route path="dashboard"    element={<Navigate to="/painel" replace />} />
                <Route path="mensagens"    element={<Navigate to="/whatsapp" replace />} />
                <Route path="agenda-prazos" element={<Navigate to="/obrigacoes" replace />} />
                <Route path="das-mensal"   element={<Navigate to="/guias" replace />} />
                <Route path="billing"      element={<Navigate to="/financeiro" replace />} />
                <Route path="assinatura"   element={<AssinaturaRedirect />} />
                <Route path="planos"       element={<AssinaturaRedirect />} />
                <Route path="settings"     element={<Navigate to="/configuracoes" replace />} />
              </Route>

              {/* Rota inexistente: página 404 (noindex via RouteTitle) */}
              <Route path="*" element={<Public><NotFoundPage /></Public>} />
            </Routes>
          </Suspense>
        </BrowserRouter>
        </OfflineProvider>
        <Suspense fallback={null}>
          <ThemedToaster />
        </Suspense>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

export default App;
