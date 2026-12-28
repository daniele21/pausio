// AI Director pill (plan §3.4): last activity, open requests, what it can and
// cannot do, «Copia istruzioni per la chat», «Revoca».
import { useQueryClient } from '@tanstack/react-query';
import { useApi } from '../api/context';
import { qk } from '../api/queries';
import type { TreeProjection } from '../api/v3';
import { Icon } from '../design/icons';
import { Menu, type MenuItem } from '../design/overlays';
import { useMediaQuery } from '../design/Stepper';
import { useToast } from '../design/toast';
import { connectInstructions, DIRECTOR_CAN, DIRECTOR_CANNOT } from '../domain/copy';
import { directorPresence, presenceText } from '../features/director/DirectorStatus';
import { copyText, errorMessage } from './actions';

export function DirectorPill({ tree }: { tree: TreeProjection }) {
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const compact = useMediaQuery('(max-width: 720px)');
  const presence = directorPresence(tree);
  const status = presenceText(tree);
  const open = tree.director.open_requests;
  const openRequests = tree.requests.filter((r) => r.status === 'open');
  const access = api.directorAccess;

  const refresh = () => qc.invalidateQueries({ queryKey: qk.tree(tree.session) });

  const items: MenuItem[] = [
    {
      key: 'copy-instructions',
      icon: 'copy',
      label: 'Copia istruzioni per la chat',
      description: 'Da incollare nella chat collegata a Pausio.',
      onSelect: async () => {
        const ok = await copyText(connectInstructions(tree.project_title));
        toast.show({ message: ok ? 'Istruzioni copiate.' : 'Copia non riuscita.', tone: ok ? 'keep' : 'danger' });
      },
    },
  ];
  if (openRequests.length > 0) {
    items.push({
      key: 'copy-requests',
      icon: 'chat',
      label: `Copia le richieste aperte (${openRequests.length})`,
      description: 'Il messaggio pronto per ricordargliele.',
      onSelect: async () => {
        const ok = await copyText(openRequests.map((r) => r.chat_message).join('\n\n'));
        toast.show({ message: ok ? 'Richieste copiate: incollale nella chat.' : 'Copia non riuscita.', tone: ok ? 'keep' : 'danger' });
      },
    });
  }
  if (access && tree.director.active) {
    items.push({
      key: 'revoke',
      icon: 'close',
      tone: 'danger',
      label: 'Revoca l’accesso',
      description: 'Il Director non potrà più leggere né proporre in questo progetto.',
      onSelect: async () => {
        try {
          await access.revokeDirector(tree.session);
          toast.show({ message: 'Accesso del Director revocato.' });
        } catch (error) {
          toast.show({ message: `Revoca non riuscita: ${errorMessage(error)}`, tone: 'danger' });
        }
        await refresh();
      },
    });
  }
  if (access && !tree.director.active) {
    items.push({
      key: 'grant',
      icon: 'check',
      label: 'Riattiva l’accesso',
      description: 'Su tutto il progetto: girato, proposte e video finali.',
      onSelect: async () => {
        try {
          await access.grantDirector(
            tree.session,
            tree.takes.map((t) => t.asset_id),
          );
          toast.show({ message: 'Accesso del Director attivo.', tone: 'keep' });
        } catch (error) {
          toast.show({ message: `Attivazione non riuscita: ${errorMessage(error)}`, tone: 'danger' });
        }
        await refresh();
      },
    });
  }

  return (
    <Menu
      label="AI Director"
      className="ps-pill-menu"
      header={
        <div className="ps-pill__panel">
          <p className="ps-pill__panel-status">
            <span className={`ps-pill__dot is-${presence}`} aria-hidden="true" />
            <strong>AI Director</strong> · {status}
            {open > 0 ? ` · ${open} ${open === 1 ? 'richiesta aperta' : 'richieste aperte'}` : ''}
          </p>
          <p className="ps-pill__panel-label">Su tutto il progetto può:</p>
          <ul>
            {DIRECTOR_CAN.map((t) => (
              <li key={t}>
                <Icon name="check" size={14} /> {t}
              </li>
            ))}
          </ul>
          <p className="ps-pill__panel-label">Non può:</p>
          <ul className="is-cannot">
            {DIRECTOR_CANNOT.map((t) => (
              <li key={t}>
                <Icon name="close" size={14} /> {t}
              </li>
            ))}
          </ul>
        </div>
      }
      items={items}
      trigger={(props) => (
        <button
          {...props}
          type="button"
          className={['ps-pill', `is-${presence}`].join(' ')}
          aria-label={`AI Director: ${status}${open ? `, ${open} ${open === 1 ? 'richiesta aperta' : 'richieste aperte'}` : ''}`}
        >
          <span className={`ps-pill__dot is-${presence}`} aria-hidden="true" />
          <span className="ps-pill__name">{compact ? 'AI' : 'AI Director'}</span>
          {!compact && <span className="ps-pill__status">{status}</span>}
          {open > 0 && (
            <span className="ps-pill__count ps-num" aria-hidden="true">
              {open}
            </span>
          )}
          {!compact && <Icon name="chevron-down" size={16} />}
        </button>
      )}
    />
  );
}
