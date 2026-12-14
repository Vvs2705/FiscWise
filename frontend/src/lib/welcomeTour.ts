import type { NavigateFunction } from 'react-router-dom';
import { loadDriver } from '@/lib/tours';
import { getCurrentUser } from '@/lib/auth';
import { api } from '@/lib/api';

/**
 * Tour de boas-vindas: aparece uma única vez, no primeiro acesso depois do
 * cadastro, e mostra passo a passo as partes mais importantes do FiscWise
 * (menu, ajuda e minicurso). Concluído ou pulado, fica marcado na conta
 * (servidor, vale em qualquer aparelho) e no navegador (para não perguntar ao
 * servidor a cada página). Dá para rever quando quiser pelo botão Ajuda.
 */

const KEY_PREFIX = 'fiscwise:tour-boas-vindas:';

function storageKey(): string {
  return `${KEY_PREFIX}${getCurrentUser()?.id ?? 'anon'}`;
}

export function hasSeenWelcomeTour(): boolean {
  try {
    return localStorage.getItem(storageKey()) === 'done';
  } catch {
    return true;
  }
}

function markSeenLocally() {
  try {
    localStorage.setItem(storageKey(), 'done');
  } catch {
    /* navegador sem storage: o servidor continua sabendo */
  }
}

function markWelcomeTourSeen() {
  markSeenLocally();
  void api.post('/api/v1/auth/me/welcome-tour').catch(() => undefined);
}

/** Pergunta à conta se o tour já foi visto. Na dúvida (offline, erro), não mostra. */
async function seenOnServer(): Promise<boolean> {
  try {
    const { data } = await api.get<{ welcome_tour_seen?: boolean }>('/api/v1/auth/me');
    return data.welcome_tour_seen !== false;
  } catch {
    return true;
  }
}

const nav = (href: string) => `[data-tour="nav-${href}"]`;

let running = false;
let goToClientsOnDone = false;

/** Abre /clientes com o cadastro aberto (mesmo `state` dos atalhos do painel). */
function openClientCreate(navigate?: NavigateFunction) {
  if (navigate) {
    navigate('/clientes', { state: { openCreate: true } });
    return;
  }
  window.location.assign('/clientes');
}

export async function startWelcomeTour(navigate?: NavigateFunction): Promise<void> {
  if (running) return;
  running = true;
  goToClientsOnDone = false;
  const driver = await loadDriver();
  const firstName = getCurrentUser()?.full_name?.split(' ')[0];
  const d = driver({
    showProgress: true,
    smoothScroll: true,
    doneBtnText: 'Começar a usar',
    onDestroyed: () => {
      running = false;
      markWelcomeTourSeen();
      if (goToClientsOnDone) {
        goToClientsOnDone = false;
        openClientCreate(navigate);
      }
    },
    steps: [
      {
        popover: {
          title: firstName ? `Boas-vindas, ${firstName}!` : 'Boas-vindas ao FiscWise!',
          description:
            'Em menos de um minuto você conhece as partes mais importantes da sua central do contador. Pode pular quando quiser e refazer depois pelo botão Ajuda.',
        },
      },
      {
        element: nav('/painel'),
        popover: {
          title: 'Painel',
          description: 'Seu resumo do dia: obrigações em aberto, clientes ativos, documentos para conferir e honorários em atraso.',
          side: 'right',
        },
      },
      {
        element: nav('/foco'),
        popover: {
          title: 'Foco de hoje',
          description: 'Tudo que pede ação hoje, por uma regra fixa: risco, depois prazo, depois cliente. O número vermelho mostra quantos itens são urgentes.',
          side: 'right',
        },
      },
      {
        element: nav('/clientes'),
        popover: {
          title: 'Clientes',
          description: 'Comece por aqui: cadastre seus clientes pelo CNPJ (os dados vêm da Receita) ou importe uma planilha.',
          side: 'right',
        },
      },
      {
        element: nav('/obrigacoes'),
        popover: {
          title: 'Obrigações',
          description: 'O FiscWise gera as obrigações de cada cliente conforme o regime. Você acompanha e dá baixa quando entregar.',
          side: 'right',
        },
      },
      {
        element: nav('/fechamento'),
        popover: {
          title: 'Fechamento mensal',
          description: 'Checklist do fechamento de cada cliente por competência, com o percentual concluído e dossiê em PDF no final.',
          side: 'right',
        },
      },
      {
        element: nav('/certificados'),
        popover: {
          title: 'Certificados',
          description: 'Guarde o A1 no cofre e registre o vencimento dos outros. O painel destaca os que vencem em até 30 dias, e os de até 15 dias aparecem como críticos.',
          side: 'right',
        },
      },
      {
        element: nav('/portal'),
        popover: {
          title: 'Portal do cliente',
          description: 'Seu cliente vê guias, documentos pedidos e o andamento do fechamento, sem ligar nem mandar e-mail.',
          side: 'right',
        },
      },
      {
        element: '[data-tour="ajuda"]',
        popover: {
          title: 'Ajuda em todas as páginas',
          description: 'Ficou com dúvida? Clique em Ajuda: aparece o passo a passo da tela em que você está.',
          side: 'bottom',
          align: 'end',
        },
      },
      {
        element: nav('/minicurso'),
        popover: {
          title: 'Minicurso FiscWise',
          description: 'Aulas em vídeo curtas mostrando cada tarefa sendo feita na tela, do começo ao fim.',
          side: 'right',
        },
      },
      {
        popover: {
          title: 'Primeiro passo: seus clientes',
          description:
            'Tudo no FiscWise parte da carteira. Ao concluir, abrimos o cadastro de cliente para você começar: pelo CNPJ, um a um, ou importando uma planilha.',
          doneBtnText: 'Cadastrar clientes',
          // PAI-01: o último passo leva ao cadastro já aberto.
          onNextClick: () => {
            goToClientsOnDone = true;
            d.destroy();
          },
        },
      },
    ],
  });
  d.drive();
}

/**
 * Abre o tour só se esta conta ainda não o viu (primeiro acesso depois do
 * cadastro), e nunca durante testes automatizados.
 */
export async function maybeStartWelcomeTour(navigate?: NavigateFunction): Promise<void> {
  const forced = new URLSearchParams(window.location.search).get('tour') === '1';
  if (forced) return startWelcomeTour(navigate);
  if (hasSeenWelcomeTour() || navigator.webdriver) return;
  if (await seenOnServer()) {
    markSeenLocally();
    return;
  }
  await startWelcomeTour(navigate);
}
