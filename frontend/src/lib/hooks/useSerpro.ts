import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';

/** Credenciais do SERPRO Integra Contador do escritório (Lote N2, ECAC-02).
 *  A chave e o segredo nunca voltam da API: só os 4 últimos caracteres da chave. */
export interface SerproResumo {
  configurado: boolean;
  /** Ambiente de demonstração do SERPRO ativo (só fora de produção). */
  ambiente_teste: boolean;
  consumer_key_final: string | null;
  certificado_id: string | null;
  certificado_titular: string | null;
  certificado_valido_ate: string | null;
  contratante_cnpj: string | null;
  autor_pedido_cnpj: string | null;
  atualizado_em: string | null;
  ultimo_teste_em: string | null;
  ultimo_teste_ok: boolean | null;
}

export interface SerproEntrada {
  /** Vazio numa troca = manter a atual. */
  consumer_key?: string;
  consumer_secret?: string;
  certificado_id: string;
  contratante_cnpj: string;
  autor_pedido_cnpj: string;
}

export interface SerproTeste {
  ok: boolean;
  mensagem: string;
}

const CHAVE = ['serpro-credenciais'];

export function useSerproCredenciais(habilitado = true) {
  return useQuery({
    queryKey: CHAVE,
    enabled: habilitado,
    queryFn: async () => (await api.get<SerproResumo>('/api/v1/ecac/serpro/credenciais')).data,
  });
}

export function useSalvarSerpro() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (dados: SerproEntrada) =>
      (await api.put<SerproResumo>('/api/v1/ecac/serpro/credenciais', dados)).data,
    onSuccess: (resumo) => qc.setQueryData(CHAVE, resumo),
  });
}

export function useApagarSerpro() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      await api.delete('/api/v1/ecac/serpro/credenciais');
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: CHAVE }),
  });
}

export function useTestarSerpro() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      (await api.post<SerproTeste>('/api/v1/ecac/serpro/credenciais/testar')).data,
    onSettled: () => qc.invalidateQueries({ queryKey: CHAVE }),
  });
}
