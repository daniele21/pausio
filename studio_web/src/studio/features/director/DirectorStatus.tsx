// «Tocca al Director» building blocks shared by the board, Girato and the pill.
import type { DirectorRequest, TreeProjection } from '../../api/v3';
import { Button } from '../../design/primitives';
import { useToast } from '../../design/toast';
import { copyText } from '../../app/actions';
import { connectInstructions } from '../../domain/copy';
import { relativeTime } from '../../domain/format';

export type DirectorPresence = 'off' | 'never' | 'active' | 'idle';

export function directorPresence(tree: TreeProjection, nowMs: number = Date.now()): DirectorPresence {
  if (!tree.director.active) return 'off';
  if (tree.director.last_seen_at === null) return 'never';
  return nowMs / 1000 - tree.director.last_seen_at < 300 ? 'active' : 'idle';
}

export function presenceText(tree: TreeProjection, nowMs: number = Date.now()): string {
  const presence = directorPresence(tree, nowMs);
  if (presence === 'off') return 'non collegato';
  if (presence === 'never') return 'non ancora collegato';
  const when = relativeTime(tree.director.last_seen_at, nowMs);
  return presence === 'active' ? `attivo ${when}` : `visto ${when}`;
}

export function CopyChatButton({
  requests,
  label = 'Copia il messaggio per la chat',
  variant = 'secondary',
  size = 'md',
}: {
  requests: DirectorRequest[];
  label?: string;
  variant?: 'secondary' | 'ghost' | 'primary';
  size?: 'md' | 'sm';
}) {
  const toast = useToast();
  if (requests.length === 0) return null;
  return (
    <Button
      variant={variant}
      size={size}
      icon="copy"
      onClick={async () => {
        const text = requests.map((r) => r.chat_message).join('\n\n');
        const ok = await copyText(text);
        toast.show({
          message: ok ? 'Messaggio copiato: incollalo nella chat del Director.' : 'Copia non riuscita: seleziona il testo dal dettaglio della richiesta.',
          tone: ok ? 'keep' : 'danger',
        });
      }}
    >
      {label}
    </Button>
  );
}

export function CopyInstructionsButton({ title, variant = 'secondary', size = 'md' }: { title: string; variant?: 'secondary' | 'ghost' | 'primary'; size?: 'md' | 'sm' }) {
  const toast = useToast();
  return (
    <Button
      variant={variant}
      size={size}
      icon="copy"
      onClick={async () => {
        const ok = await copyText(connectInstructions(title));
        toast.show({
          message: ok ? 'Istruzioni copiate: incollale nella chat collegata a Pausio.' : 'Copia non riuscita.',
          tone: ok ? 'keep' : 'danger',
        });
      }}
    >
      Copia istruzioni per la chat
    </Button>
  );
}
