import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';

/** Módulo Equipe (Lote N5): GET/POST/DELETE em /api/v1/equipe. */

export type PapelConvite = 'admin' | 'member';

export interface MembroEquipe {
  id: string;
  email: string;
  full_name: string | null;
  role: 'owner' | 'admin' | 'member';
  papel: string;
  is_active: boolean;
  voce: boolean;
  created_at: string | null;
}

export interface ConviteEquipe {
  id: string;
  email: string;
  full_name: string | null;
  role: PapelConvite;
  papel: string;
  status: 'pending' | 'expired';
  expires_at: string;
  created_at: string | null;
}

export interface Equipe {
  membros: MembroEquipe[];
  convites: ConviteEquipe[];
  usados: number;
  convites_pendentes: number;
  limite: number | null;
  pode_gerenciar: boolean;
  pode_convidar_admin: boolean;
}

export interface ConviteCriado {
  convite: ConviteEquipe;
  email_enviado: boolean;
  /** Só quando o e-mail não saiu: para mandar o link por outro canal. */
  link_convite: string | null;
}

export interface NovoConvite {
  email: string;
  full_name?: string;
  role: PapelConvite;
}

const EQUIPE_KEY = ['equipe'] as const;

export function useEquipe() {
  return useQuery<Equipe>({
    queryKey: EQUIPE_KEY,
    queryFn: async () => (await api.get('/api/v1/equipe')).data,
  });
}

function useInvalidaEquipe() {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: EQUIPE_KEY });
    // A barra "Usuários" da aba Plano conta a equipe real.
    qc.invalidateQueries({ queryKey: ['subscription-usage'] });
  };
}

export function useConvidar() {
  const invalida = useInvalidaEquipe();
  return useMutation<ConviteCriado, unknown, NovoConvite>({
    mutationFn: async (body) => (await api.post('/api/v1/equipe/convites', body)).data,
    onSuccess: invalida,
  });
}

export function useReenviarConvite() {
  const invalida = useInvalidaEquipe();
  return useMutation<ConviteCriado, unknown, string>({
    mutationFn: async (id) => (await api.post(`/api/v1/equipe/convites/${id}/reenviar`)).data,
    onSuccess: invalida,
  });
}

export function useCancelarConvite() {
  const invalida = useInvalidaEquipe();
  return useMutation<void, unknown, string>({
    mutationFn: async (id) => {
      await api.delete(`/api/v1/equipe/convites/${id}`);
    },
    onSuccess: invalida,
  });
}

export function useRemoverMembro() {
  const invalida = useInvalidaEquipe();
  return useMutation<void, unknown, string>({
    mutationFn: async (id) => {
      await api.delete(`/api/v1/equipe/membros/${id}`);
    },
    onSuccess: invalida,
  });
}

// Rotas públicas do link do e-mail (sem login).

export interface ConsultaConvite {
  email: string;
  full_name: string | null;
  escritorio: string;
  papel: string;
}

export async function consultarConvite(token: string): Promise<ConsultaConvite> {
  return (await api.post('/api/v1/equipe/convite/consultar', { token })).data;
}

export async function aceitarConvite(token: string, full_name: string, password: string): Promise<{ message: string; email: string }> {
  return (await api.post('/api/v1/equipe/convite/aceitar', { token, full_name, password })).data;
}
