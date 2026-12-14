import { useEffect, useRef, useState } from 'react';
import { toast } from 'sonner';
import { CheckCircle2, Link2, Unlink } from 'lucide-react';
import { Card, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { getApiErrorMessage } from '@/lib/api';
import { usePermission } from '@/lib/hooks/usePermission';
import {
  useConectarWhatsApp,
  useDesconectarWhatsApp,
  useWhatsAppConexao,
} from '@/lib/hooks/useWhatsApp';
import {
  carregarSdkDaMeta,
  lerEventoSignup,
  opcoesDoLogin,
  type SignupFinalizado,
} from '@/lib/whatsappEmbeddedSignup';

/**
 * Número oficial do escritório na Meta (WPP-02). Dono ou administrador abre o
 * Embedded Signup; o servidor troca o código pelo acesso e registra o número.
 * Cada escritório paga as conversas direto à Meta, com o próprio cartão.
 */
export function WhatsAppConexaoCard() {
  const { data: conexao } = useWhatsAppConexao();
  const conectar = useConectarWhatsApp();
  const desconectar = useDesconectarWhatsApp();
  const { hasRole } = usePermission();
  const podeGerenciar = hasRole('admin');
  const { confirm, confirmDialog } = useConfirm();
  const [abrindo, setAbrindo] = useState(false);
  const [pin, setPin] = useState<string | null>(null);

  // O código (FB.login) e os ids da conta (postMessage) chegam separados.
  const dadosRef = useRef<SignupFinalizado | null>(null);
  const codigoRef = useRef<string | null>(null);

  const tentarConcluir = async () => {
    const dados = dadosRef.current;
    const code = codigoRef.current;
    if (!dados || !code) return;
    dadosRef.current = null;
    codigoRef.current = null;
    try {
      const r = await conectar.mutateAsync({ code, ...dados });
      setPin(r.pin_gerado);
      toast.success('WhatsApp do escritório conectado.');
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível concluir a conexão com a Meta.'));
    } finally {
      setAbrindo(false);
    }
  };

  useEffect(() => {
    const aoReceber = (ev: MessageEvent) => {
      const evento = lerEventoSignup(ev.origin, ev.data);
      if (!evento) return;
      if (evento.tipo === 'finalizado') {
        dadosRef.current = evento.dados;
        void tentarConcluir();
      } else if (evento.tipo === 'cancelado') {
        setAbrindo(false);
        toast.info('Conexão cancelada antes do fim.');
      } else {
        setAbrindo(false);
        toast.error('A Meta informou um erro na conexão. Tente de novo.');
      }
    };
    window.addEventListener('message', aoReceber);
    return () => window.removeEventListener('message', aoReceber);
    // tentarConcluir usa só refs e a mutação estável
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!conexao || conexao.provider !== 'meta_cloud') return null;

  const abrirSignup = async () => {
    if (!conexao.app_id || !conexao.config_id) return;
    setAbrindo(true);
    setPin(null);
    try {
      const fb = await carregarSdkDaMeta(conexao.app_id, conexao.graph_api_version);
      fb.login((resp) => {
        const code = resp.authResponse?.code;
        if (!code) {
          setAbrindo(false);
          return;
        }
        codigoRef.current = code;
        void tentarConcluir();
      }, opcoesDoLogin(conexao.config_id));
    } catch {
      setAbrindo(false);
      toast.error('Não foi possível abrir a janela da Meta. Confira se o navegador bloqueou pop-ups.');
    }
  };

  const desligar = async () => {
    const ok = await confirm({
      title: 'Desconectar o WhatsApp?',
      description:
        'O FiscWise para de enviar e receber mensagens por este número. O número continua do escritório na Meta e pode ser conectado de novo.',
      confirmLabel: 'Desconectar',
      destructive: true,
    });
    if (!ok) return;
    try {
      await desconectar.mutateAsync();
      toast.success('WhatsApp desconectado.');
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Não foi possível desconectar.'));
    }
  };

  return (
    <Card>
      <CardContent className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-foreground">Número oficial do escritório</h2>
            {conexao.conectado ? (
              <Badge variant="success">Conectado</Badge>
            ) : (
              <Badge variant="neutral">Não conectado</Badge>
            )}
          </div>
          {conexao.conectado ? (
            <p className="text-sm text-muted-foreground">
              <CheckCircle2 className="mr-1 inline h-4 w-4 text-success" aria-hidden="true" />
              {conexao.verified_name ? `${conexao.verified_name} · ` : ''}
              {conexao.display_phone_number ?? 'Número conectado'}
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">
              Conecte o WhatsApp do escritório pela Meta. As conversas são cobradas pela Meta, no cartão
              que o escritório cadastrar lá.
            </p>
          )}
          {pin && (
            <p className="text-sm text-foreground" role="status">
              Guarde o PIN de verificação em duas etapas deste número: <strong>{pin}</strong>. Ele não
              aparece de novo.
            </p>
          )}
          {!conexao.habilitado && !conexao.conectado && (
            <p className="text-sm text-muted-foreground">A conexão ainda não está liberada neste ambiente.</p>
          )}
        </div>
        {podeGerenciar && (
          <div className="shrink-0">
            {conexao.conectado ? (
              <Button variant="outline" onClick={desligar} loading={desconectar.isPending}>
                <Unlink className="h-4 w-4" aria-hidden="true" />
                Desconectar
              </Button>
            ) : (
              <Button
                onClick={abrirSignup}
                loading={abrindo || conectar.isPending}
                disabled={!conexao.habilitado}
              >
                <Link2 className="h-4 w-4" aria-hidden="true" />
                Conectar WhatsApp
              </Button>
            )}
          </div>
        )}
      </CardContent>
      {confirmDialog}
    </Card>
  );
}
