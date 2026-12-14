// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios';

const registerMock = vi.fn();

vi.mock('@/lib/hooks/useAuth', () => ({
  useAuth: () => ({
    register: registerMock,
    registerWithGoogle: vi.fn(),
    loginWithGoogle: vi.fn(),
    reportGoogleError: vi.fn(),
    authError: null,
    isLoading: false,
  }),
}));

vi.mock('@/components/ThemeToggle', () => ({ ThemeToggle: () => null }));

vi.mock('@react-oauth/google', () => ({ GoogleLogin: () => null }));

import { RegisterPage } from './RegisterPage';

function erroDoServidor(codigo: string): AxiosError {
  const headers = new AxiosHeaders({ 'x-error-code': codigo });
  const response = {
    data: { detail: 'Este e-mail já tem conta. Entre ou recupere a senha.' },
    status: 400,
    statusText: 'Bad Request',
    headers,
    config: { headers } as never,
  } as AxiosResponse;
  return new AxiosError('400', 'ERR_BAD_REQUEST', undefined, undefined, response);
}

function preencher(id: string, valor: string) {
  fireEvent.input(document.getElementById(id) as HTMLInputElement, { target: { value: valor } });
}

afterEach(() => {
  cleanup();
  registerMock.mockReset();
});

describe('RegisterPage — e-mail já cadastrado (CAD-01)', () => {
  it('volta ao passo 2, marca o campo e-mail e oferece "Entrar"', async () => {
    registerMock.mockRejectedValueOnce(erroDoServidor('EMAIL_ALREADY_EXISTS'));
    render(
      <MemoryRouter>
        <RegisterPage />
      </MemoryRouter>,
    );

    // Passo 1: escritório (CNPJ de exemplo, válido pelo dígito verificador).
    preencher('company_name', 'Escritório Exemplo');
    preencher('document', '11.222.333/0001-81');
    fireEvent.click(screen.getByRole('button', { name: /continuar/i }));

    // Passo 2: dados do responsável.
    await waitFor(() => expect(document.getElementById('owner_email')).not.toBeNull());
    preencher('owner_full_name', 'Pessoa Exemplo');
    preencher('owner_email', 'existe@example.com');
    preencher('owner_password', 'SenhaForte123');
    preencher('confirm_password', 'SenhaForte123');
    fireEvent.click(screen.getByRole('button', { name: /continuar/i }));

    // Passo 3: aceita os termos e conclui.
    const termos = await screen.findByRole('checkbox');
    fireEvent.click(termos);
    fireEvent.click(screen.getByRole('button', { name: /começar teste grátis/i }));

    await waitFor(() => expect(registerMock).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('Este e-mail já tem conta.')).toBeTruthy();
    expect(document.getElementById('owner_email')).not.toBeNull();
    const entrar = screen.getByRole('link', { name: 'Entrar' });
    expect(entrar.getAttribute('href')).toBe('/login');
  });
});

describe('RegisterPage — acessibilidade e aceite (CAD-03, CAD-04)', () => {
  it('liga o erro ao campo e lista os três documentos no aceite', async () => {
    render(
      <MemoryRouter>
        <RegisterPage />
      </MemoryRouter>,
    );

    // Passo 1 sem preencher: o erro fica ligado ao campo.
    fireEvent.click(screen.getByRole('button', { name: /continuar/i }));
    await waitFor(() => {
      const campo = document.getElementById('company_name') as HTMLInputElement;
      expect(campo.getAttribute('aria-invalid')).toBe('true');
      expect(campo.getAttribute('aria-describedby')).toBe('company_name-error');
    });
    expect(document.getElementById('company_name')?.getAttribute('autocomplete')).toBe('organization');

    // Indicador de passos abaixo do título (PUB-06).
    const h1 = screen.getByRole('heading', { level: 1, name: 'Criar conta' });
    expect(h1.nextElementSibling?.textContent).toContain('Passo 1 de 3');

    // Vai ao passo 3.
    preencher('company_name', 'Escritório Exemplo');
    preencher('document', '11.222.333/0001-81');
    fireEvent.click(screen.getByRole('button', { name: /continuar/i }));
    await waitFor(() => expect(document.getElementById('owner_email')).not.toBeNull());
    expect(document.getElementById('owner_password')?.getAttribute('autocomplete')).toBe('new-password');
    // O botão de mostrar a senha entra no Tab.
    expect(screen.getByRole('button', { name: 'Mostrar senha' }).getAttribute('tabindex')).toBeNull();
    preencher('owner_full_name', 'Pessoa Exemplo');
    preencher('owner_email', 'pessoa@example.com');
    preencher('owner_password', 'SenhaForte123');
    preencher('confirm_password', 'SenhaForte123');
    fireEvent.click(screen.getByRole('button', { name: /continuar/i }));

    const termos = await screen.findByRole('checkbox');
    const rotulo = termos.closest('label');
    expect(rotulo?.textContent).toContain(
      'Li e aceito os Termos de Uso, o Acordo de Tratamento de Dados e a Política de Privacidade.',
    );
    const hrefs = Array.from(rotulo?.querySelectorAll('a') ?? []).map((a) => a.getAttribute('href'));
    expect(hrefs).toEqual(['/termos', '/dpa', '/privacidade']);

    // Sem aceitar: o aviso fica ligado à caixa.
    fireEvent.click(screen.getByRole('button', { name: /começar teste grátis/i }));
    await waitFor(() => expect(termos.getAttribute('aria-invalid')).toBe('true'));
    expect(registerMock).not.toHaveBeenCalled();
  });
});
