import { AxiosError, AxiosHeaders } from 'axios';
import { describe, expect, it } from 'vitest';
import { NETWORK_ERROR_MESSAGE, STATUS_ERROR_MESSAGES, getApiErrorMessage } from './api';

function httpError(status: number, data: unknown): AxiosError {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError(
    `Request failed with status code ${status}`,
    'ERR_BAD_RESPONSE',
    config,
    {},
    { status, statusText: '', data, headers: {}, config },
  );
}

describe('getApiErrorMessage', () => {
  it('usa o texto em português que o servidor mandou', () => {
    expect(getApiErrorMessage(httpError(409, { detail: 'Este CNPJ já está cadastrado.' }))).toBe(
      'Este CNPJ já está cadastrado.',
    );
    expect(getApiErrorMessage(httpError(503, { message: 'Envio de e-mail não configurado.' }))).toBe(
      'Envio de e-mail não configurado.',
    );
  });

  it.each([502, 503, 504])('traduz %i sem texto próprio e nunca mostra a mensagem do axios', (status) => {
    const msg = getApiErrorMessage(httpError(status, '<html>Service Unavailable</html>'));
    expect(msg).toBe(STATUS_ERROR_MESSAGES[status]);
    expect(msg).not.toMatch(/Request failed|status code/i);
  });

  it('troca a frase padrão do HTTP em inglês pela mensagem do status', () => {
    expect(getApiErrorMessage(httpError(503, { detail: 'Service Unavailable' }))).toBe(STATUS_ERROR_MESSAGES[503]);
    expect(getApiErrorMessage(httpError(404, { detail: 'Not Found' }))).toBe(STATUS_ERROR_MESSAGES[404]);
    expect(getApiErrorMessage(httpError(500, 'Internal Server Error'))).toBe(STATUS_ERROR_MESSAGES[500]);
  });

  it('5xx sem mensagem mapeada vira o erro de servidor', () => {
    expect(getApiErrorMessage(httpError(507, null))).toBe(STATUS_ERROR_MESSAGES[500]);
  });

  it('status sem tradução usa o texto de reserva de quem chamou', () => {
    expect(getApiErrorMessage(httpError(422, { detail: [{ msg: 'field required' }] }), 'Confira os campos.')).toBe(
      'Confira os campos.',
    );
  });

  it('sem resposta do servidor avisa da conexão', () => {
    const err = new AxiosError('Network Error', 'ERR_NETWORK', { headers: new AxiosHeaders() });
    expect(getApiErrorMessage(err)).toBe(NETWORK_ERROR_MESSAGE);
  });
});
