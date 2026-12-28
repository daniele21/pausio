// AI Director pill (plan §3.4): last activity, open requests, what it can and
// cannot do, «Copia istruzioni per la chat», «Revoca». When the project grant
// is off, the panel's primary action is «Attiva l'AI Director per questo
// progetto» (it covers every take; it is renewed when takes are added).
import type { TreeProjection } from '../api/v3';
import { Icon } from '../design/icons';
import { Menu, type MenuItem } from '../design/overlays';
import { Button } from '../design/primitives';
import { useMediaQuery } from '../design/Stepper';
import { useToast } from '../design/toast';
import { connectInstructions, DIRECTOR_ACTIVATE, DIRECTOR_CAN, DIRECTOR_CANNOT } from '../domain/copy';
import { directorPresence, presenceText } from '../features/director/DirectorStatus';
import { copyText } from './actions';
import { MAX_GRANT_TAKES, useDirectorGrant } from './directorGrant';

export function DirectorPill({ tree }: { tree: TreeProjection }) {
  const toast = useToast();
  const compact = useMediaQuery('(max-width: 720px)');
  const presence = directorPresence(tree);
  const status = presenceText(tree);
  const open = tree.director.open_requests;
  const openRequests = tree.requests.filter((r) => r.status === 'open');
  const director = useDirectorGrant(tree);
  const active = tree.director.active;

  const items: MenuItem[] = [];
  if (director.available && active && !tree.director.covers_all_takes) {
    items.push({
      key: 'extend',
      icon: 'refresh',
      label: 'Estendi l’accesso ai nuovi video',
      description: director.tooManyTakes ? `Massimo ${MAX_GRANT_TAKES} video per progetto.` : 'Il Director non vede ancora i video aggiunti dopo l’attivazione.',
      disabled: !director.canGrant || director.granting,
      onSelect: director.grant,
    });
  }
  items.push({
    key: 'copy-instructions',
    icon: 'copy',
    label: 'Copia istruzioni per la chat',
    description: 'Da incollare nella chat collegata a Pausio.',
    onSelect: async () => {
      const ok = await copyText(connectInstructions(tree.project_title));
      toast.show({ message: ok ? 'Istruzioni copiate.' : 'Copia non riuscita.', tone: ok ? 'keep' : 'danger' });
    },
  });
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
  if (director.available && active) {
    items.push({
      key: 'revoke',
      icon: 'close',
      tone: 'danger',
      label: 'Revoca l’accesso',
      description: 'Il Director non potrà più leggere né proporre in questo progetto.',
      disabled: director.revoking,
      onSelect: director.revoke,
    });
  }

  const activation =
    director.available && !active ? (
      <div className="ps-pill__activate">
        <Button variant="primary" icon="check" onClick={director.grant} busy={director.granting} disabled={!director.canGrant}>
          {DIRECTOR_ACTIVATE}
        </Button>
        <p className="ps-pill__panel-note">
          {tree.takes.length === 0
            ? 'Aggiungi prima almeno un video nel Girato.'
            : director.tooManyTakes
              ? `L'accesso di progetto copre al massimo ${MAX_GRANT_TAKES} video.`
              : director.revoked
                ? 'L’hai revocato in questa scheda: non lo riattivo da solo.'
                : 'Copre tutti i video del progetto, le proposte e i video finali. Puoi revocarlo quando vuoi.'}
        </p>
      </div>
    ) : null;

  return (
    <Menu
      label="AI Director"
      className="ps-pill-menu"
      header={
        <div className="ps-pill__panel">
          <p className="ps-pill__panel-status">
            <span className={`ps-pill__dot is-${presence}`} aria-hidden="true" />
            <strong>AI Director</strong> · {active ? status : 'non attivo in questo progetto'}
            {open > 0 ? ` · ${open} ${open === 1 ? 'richiesta aperta' : 'richieste aperte'}` : ''}
          </p>
          {activation}
          <p className="ps-pill__panel-label">{active ? 'Su tutto il progetto può:' : 'Quando è attivo, su tutto il progetto può:'}</p>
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
          aria-label={`AI Director: ${active ? status : 'non attivo'}${open ? `, ${open} ${open === 1 ? 'richiesta aperta' : 'richieste aperte'}` : ''}`}
        >
          <span className={`ps-pill__dot is-${presence}`} aria-hidden="true" />
          <span className="ps-pill__name">{compact ? 'AI' : 'AI Director'}</span>
          {!compact && <span className="ps-pill__status">{active ? status : 'non attivo'}</span>}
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
