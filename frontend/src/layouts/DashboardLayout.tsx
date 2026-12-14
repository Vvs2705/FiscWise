import { useEffect } from 'react';
import { useLocation, useNavigate, Outlet } from 'react-router-dom';
import { Sidebar } from '@/components/Sidebar';
import { Header } from '@/components/Header';
import { TrialBanner } from '@/components/TrialBanner';
import { useAuthStore } from '@/stores/authStore';
import { maybeStartWelcomeTour } from '@/lib/welcomeTour';
import { ErrorBoundary } from '@/components/ErrorBoundary';

export function DashboardLayout() {
  const location = useLocation();
  const navigate = useNavigate();
  const role = useAuthStore((state) => state.user?.role);

  // Primeiro acesso do escritório: tour de boas-vindas pelas partes principais.
  // Espera a primeira tela pintar para o tour encontrar o menu e o botão Ajuda.
  useEffect(() => {
    if (!role || role === 'client') return;
    const timer = window.setTimeout(() => void maybeStartWelcomeTour(navigate), 900);
    return () => window.clearTimeout(timer);
  }, [role, navigate]);

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      {/* Primeiro Tab da página: pula o menu e vai direto ao conteúdo. */}
      <a
        href="#conteudo"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-md focus:bg-card focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-foreground focus:shadow-md focus:outline-none focus:ring-2 focus:ring-ring"
      >
        Pular para o conteúdo
      </a>
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <Header />
        <TrialBanner />
        {/* key no pathname re-monta o conteúdo e dispara a entrada (fade + 6px, 250 ms) */}
        <main
          id="conteudo"
          tabIndex={-1}
          key={location.pathname}
          className="page-enter flex-1 overflow-y-auto bg-background p-4 outline-none md:p-6"
        >
          {/* Erro numa tela não derruba o menu; trocar de rota zera o erro (key acima). */}
          <ErrorBoundary variant="inline">
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}
