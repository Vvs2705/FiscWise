import { describe, expect, it } from 'vitest';
import { lerEventoSignup, opcoesDoLogin, origemDaMeta } from './whatsappEmbeddedSignup';

const FINISH = {
  type: 'WA_EMBEDDED_SIGNUP',
  event: 'FINISH',
  data: { phone_number_id: '100000000000001', waba_id: '200000000000002', business_id: '500000000000005' },
};

describe('Embedded Signup da Meta (WPP-02)', () => {
  it('só aceita mensagens de domínio da Meta em https', () => {
    expect(origemDaMeta('https://www.facebook.com')).toBe(true);
    expect(origemDaMeta('https://web.facebook.com')).toBe(true);
    expect(origemDaMeta('https://facebook.com.atacante.example')).toBe(false);
    expect(origemDaMeta('https://notfacebook.com')).toBe(false);
    expect(origemDaMeta('http://www.facebook.com')).toBe(false);
    expect(origemDaMeta('lixo')).toBe(false);
  });

  it('lê o FINISH em texto ou objeto e ignora outras origens', () => {
    const esperado = {
      tipo: 'finalizado',
      dados: { waba_id: '200000000000002', phone_number_id: '100000000000001', business_id: '500000000000005' },
    };
    expect(lerEventoSignup('https://www.facebook.com', JSON.stringify(FINISH))).toEqual(esperado);
    expect(lerEventoSignup('https://www.facebook.com', FINISH)).toEqual(esperado);
    expect(lerEventoSignup('https://atacante.example', FINISH)).toBeNull();
  });

  it('recusa ids que não são numéricos', () => {
    const ruim = { ...FINISH, data: { phone_number_id: '../x', waba_id: '200000000000002' } };
    expect(lerEventoSignup('https://www.facebook.com', ruim)).toEqual({ tipo: 'erro' });
  });

  it('reconhece cancelamento e erro e ignora mensagens de outro tipo', () => {
    expect(
      lerEventoSignup('https://www.facebook.com', { type: 'WA_EMBEDDED_SIGNUP', event: 'CANCEL', data: { current_step: 'PHONE_NUMBER_SETUP' } })
    ).toEqual({ tipo: 'cancelado', etapa: 'PHONE_NUMBER_SETUP' });
    expect(
      lerEventoSignup('https://www.facebook.com', { type: 'WA_EMBEDDED_SIGNUP', event: 'ERROR', data: { error_message: 'x' } })
    ).toEqual({ tipo: 'erro', mensagem: 'x' });
    expect(lerEventoSignup('https://www.facebook.com', { type: 'OUTRA_COISA' })).toBeNull();
    expect(lerEventoSignup('https://www.facebook.com', '{não é json')).toBeNull();
  });

  it('pede código ao FB.login (troca pelo token só no servidor)', () => {
    expect(opcoesDoLogin('400000000000004')).toEqual({
      config_id: '400000000000004',
      response_type: 'code',
      override_default_response_type: true,
      extras: { setup: {} },
    });
  });
});
