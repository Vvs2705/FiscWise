import type { NavigateFunction } from 'react-router-dom';

// driver.js (JS + CSS) só é baixado quando o usuário inicia um tour:
// o import dinâmico tira a biblioteca do chunk das páginas que só exibem o botão.
export async function loadDriver() {
  const [mod] = await Promise.all([import('driver.js'), import('driver.js/dist/driver.css')]);
  // Textos dos botões em português em todos os tours.
  return (config: Parameters<typeof mod.driver>[0] = {}) =>
    mod.driver({
      nextBtnText: 'Próximo',
      prevBtnText: 'Voltar',
      doneBtnText: 'Concluir',
      progressText: 'Passo {{current}} de {{total}}',
      popoverClass: 'fiscwise-tour',
      ...config,
    });
}

export async function runDashboardTour() {
  const driver = await loadDriver();
  const d = driver({
    showProgress: true,
    steps: [
      {
        element: '#tour-welcome',
        popover: {
          title: 'Painel',
          description: 'Seu resumo do dia. Em poucos passos você vê onde está cada informação.',
          side: 'bottom',
          align: 'start',
        },
      },
      {
        element: '#tour-focus',
        popover: {
          title: 'Foco de hoje',
          description: 'As pendências que pedem ação hoje: obrigações vencendo ou em atraso, documentos para conferir e certificados perto de vencer. Comece o dia por aqui.',
          side: 'bottom',
          align: 'start',
        },
      },
      {
        element: '#tour-risk',
        popover: {
          title: 'Saúde da carteira',
          description: 'Quantos itens de cada tipo pedem ação: obrigações em atraso, certificados vencendo, honorários atrasados e documentos para conferir. Cada linha leva à tela certa.',
          side: 'left',
          align: 'start',
        },
      },
      {
        element: '#tour-deadlines',
        popover: {
          title: 'Agenda da semana',
          description: 'Os vencimentos de impostos e obrigações dos próximos dias.',
          side: 'top',
          align: 'start',
        },
      },
      {
        element: '#tour-attention',
        popover: {
          title: 'Clientes que precisam de atenção',
          description: 'Os clientes com mais pendências abertas ou honorários em atraso, do que tem mais para o que tem menos.',
          side: 'top',
          align: 'start',
        },
      },
    ],
  });
  d.drive();
}

export async function runClientsTour() {
  const driver = await loadDriver();
  const d = driver({
    showProgress: true,
    steps: [
      {
        element: '#tour-clients-title',
        popover: {
          title: 'Carteira de clientes',
          description: 'Gerencie todos os dados de contato, regimes tributários e status operacionais dos seus clientes.',
          side: 'bottom',
          align: 'start',
        },
      },
      {
        element: '#tour-clients-search',
        popover: {
          title: 'Busca e filtros',
          description: 'Procure clientes por nome ou CNPJ/CPF e filtre por regime tributário.',
          side: 'bottom',
          align: 'start',
        },
      },
      {
        element: '#tour-clients-table',
        popover: {
          title: 'Lista de clientes',
          description: 'Veja a situação de cada cliente e clique em "Gerenciar" para abrir a central do cliente.',
          side: 'top',
          align: 'start',
        },
      },
    ],
  });
  d.drive();
}

export async function runDocumentsTour() {
  const driver = await loadDriver();
  const d = driver({
    showProgress: true,
    steps: [
      {
        element: '#tour-docs-upload',
        popover: {
          title: 'Enviar documentos',
          description: 'Envie ou peça arquivos ao cliente. A IA lê e classifica cada documento; você confere antes de usar.',
          side: 'bottom',
          align: 'start',
        },
      },
      {
        element: '#tour-docs-table',
        popover: {
          title: 'Documentos recebidos',
          description: 'Todos os documentos dos clientes. Abra PDFs e imagens sem sair do FiscWise.',
          side: 'top',
          align: 'start',
        },
      },
    ],
  });
  d.drive();
}

export function startTour(tourName: 'dashboard' | 'clients' | 'documents', navigate: NavigateFunction, currentPath: string) {
  if (tourName === 'dashboard') {
    if (currentPath !== '/painel') {
      navigate('/painel');
      setTimeout(() => {
        void runDashboardTour();
      }, 500);
    } else {
      void runDashboardTour();
    }
  } else if (tourName === 'clients') {
    if (currentPath !== '/clientes') {
      navigate('/clientes');
      setTimeout(() => {
        void runClientsTour();
      }, 500);
    } else {
      void runClientsTour();
    }
  } else if (tourName === 'documents') {
    if (currentPath !== '/documentos') {
      navigate('/documentos');
      setTimeout(() => {
        void runDocumentsTour();
      }, 500);
    } else {
      void runDocumentsTour();
    }
  }
}
