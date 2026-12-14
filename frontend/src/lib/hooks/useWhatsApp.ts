import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';

export interface WhatsAppInbox {
  id: string;
  tenant_id: string;
  client_id: string | null;
  phone_number: string;
  customer_name: string | null;
  last_message_at: string | null;
  last_message_preview: string | null;
  unread_count: number;
  status: string;
  created_at: string;
  updated_at: string;
  /** Sem o WhatsApp oficial ligado e conectado: envios não chegam ao cliente. */
  simulated?: boolean;
  /** Janela de 24 h da Meta: texto livre só com ela aberta; fora dela, modelo aprovado. */
  janela_aberta?: boolean;
  last_inbound_at?: string | null;
}

export interface WhatsAppMessage {
  id: string;
  tenant_id: string;
  inbox_id: string;
  direction: 'inbound' | 'outbound';
  sender_name: string | null;
  sender_phone: string | null;
  message_type: 'text' | 'document' | 'image' | 'audio' | 'template';
  body: string | null;
  media_url: string | null;
  external_message_id: string | null;
  error_message?: string | null;
  status: string;
  created_at: string;
}

const waKey = ['whatsapp'] as const;

export function useWhatsAppInboxes(clientId?: string, statusFilter = 'active') {
  return useQuery({
    queryKey: [...waKey, 'inboxes', { clientId, statusFilter }],
    queryFn: async () => {
      let url = `/api/v1/whatsapp/inboxes?status=${statusFilter}`;
      if (clientId) {
        url += `&client_id=${clientId}`;
      }
      const { data } = await api.get<WhatsAppInbox[]>(url);
      return data;
    },
    staleTime: 10_000, // 10 seconds stale time for inbox list
    refetchInterval: 15_000, // auto refetch list every 15s to show live new threads
  });
}

export function useWhatsAppMessages(inboxId?: string, limit = 50) {
  return useQuery({
    queryKey: [...waKey, 'messages', inboxId, limit],
    queryFn: async () => {
      if (!inboxId) return [];
      const { data } = await api.get<WhatsAppMessage[]>(
        `/api/v1/whatsapp/inboxes/${inboxId}/messages?limit=${limit}`
      );
      return data;
    },
    enabled: !!inboxId,
    staleTime: 5_000,
    refetchInterval: 5_000, // check for new messages every 5 seconds when in a chat
  });
}

export function useSendWhatsAppMessage(inboxId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: { body: string; media_url?: string; message_type?: string }) => {
      const { data } = await api.post<WhatsAppMessage>(
        `/api/v1/whatsapp/inboxes/${inboxId}/send`,
        payload
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [...waKey, 'messages', inboxId] });
      qc.invalidateQueries({ queryKey: [...waKey, 'inboxes'] });
    },
  });
}

export function useLinkInboxClient(inboxId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (clientId: string | null) => {
      const { data } = await api.post<WhatsAppInbox>(
        `/api/v1/whatsapp/inboxes/${inboxId}/link`,
        { client_id: clientId }
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: waKey });
    },
  });
}

export function useConvertMessageToTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (params: { messageId: string; title: string; due_date: string; priority?: string }) => {
      const { messageId, ...payload } = params;
      const { data } = await api.post<{ status: string; message: string; task_id: string }>(
        `/api/v1/whatsapp/messages/${messageId}/convert-task`,
        payload
      );
      return data;
    },
    onSuccess: () => {
      // Invalidate deadlines/tasks queries to refresh agenda
      qc.invalidateQueries({ queryKey: ['deadlines'] });
    },
  });
}

// ─── WhatsApp oficial da Meta (Lote N3) ────────────────────────────────────

export interface WhatsAppConexao {
  provider: 'simulado' | 'meta_cloud';
  habilitado: boolean;
  app_id: string | null;
  config_id: string | null;
  graph_api_version: string;
  conectado: boolean;
  status: string | null;
  display_phone_number: string | null;
  verified_name: string | null;
  connected_at: string | null;
  /** Só na resposta da conexão, quando o sistema gerou o PIN do número. */
  pin_gerado: string | null;
}

export function useWhatsAppConexao() {
  return useQuery({
    queryKey: [...waKey, 'conexao'],
    queryFn: async () => {
      const { data } = await api.get<WhatsAppConexao>('/api/v1/whatsapp/conexao');
      return data;
    },
    staleTime: 60_000,
  });
}

export function useConectarWhatsApp() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: {
      code: string;
      waba_id: string;
      phone_number_id: string;
      business_id?: string;
    }) => {
      const { data } = await api.post<WhatsAppConexao>('/api/v1/whatsapp/conexao', payload);
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: waKey });
    },
  });
}

export function useDesconectarWhatsApp() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data } = await api.delete<WhatsAppConexao>('/api/v1/whatsapp/conexao');
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: waKey });
    },
  });
}

export function useSendWhatsAppTemplate(inboxId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: { nome: string; idioma?: string; parametros?: string[] }) => {
      const { data } = await api.post<WhatsAppMessage>(
        `/api/v1/whatsapp/inboxes/${inboxId}/send-template`,
        payload
      );
      return data;
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [...waKey, 'messages', inboxId] });
      qc.invalidateQueries({ queryKey: [...waKey, 'inboxes'] });
    },
  });
}
