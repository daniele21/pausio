// «Di cosa parla il video?» — L1: audience, what to understand, target
// duration; L2 «Altri dettagli». Saved with the tree version (stale check).
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useId, useState } from 'react';
import { ApiError } from '../../api/client';
import { useApi } from '../../api/context';
import { qk, setTreeData } from '../../api/queries';
import type { Brief } from '../../api/v3';
import { errorMessage } from '../../app/actions';
import { useProject } from '../../app/project';
import { Button, Disclosure, StatusBanner } from '../../design/primitives';
import { useToast } from '../../design/toast';
import '../director/director.css';

interface Draft {
  audience: string;
  thesis: string;
  duration: string;
  takeaway: string;
  tone: string;
  context: string;
  constraints: string;
  required: string;
}

function toDraft(brief: Brief | null): Draft {
  return {
    audience: brief?.audience ?? '',
    thesis: brief?.thesis ?? '',
    duration: brief?.target_duration_s ? String(brief.target_duration_s) : '',
    takeaway: brief?.takeaway ?? '',
    tone: brief?.tone ?? '',
    context: brief?.context ?? '',
    constraints: (brief?.constraints ?? []).join('\n'),
    required: (brief?.required_claims ?? []).join('\n'),
  };
}

function lines(text: string): string[] {
  return text
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean)
    .slice(0, 12)
    .map((l) => l.slice(0, 240));
}

export function BriefCard() {
  const { session, tree } = useProject();
  const api = useApi();
  const qc = useQueryClient();
  const toast = useToast();
  const [draft, setDraft] = useState<Draft>(() => toDraft(tree.brief));
  const [dirty, setDirty] = useState(false);
  const [touched, setTouched] = useState(false);
  const ids = { audience: useId(), thesis: useId(), duration: useId(), takeaway: useId(), tone: useId(), context: useId(), constraints: useId(), required: useId() };

  useEffect(() => {
    if (!dirty) setDraft(toDraft(tree.brief));
  }, [tree.brief, dirty]);

  const durationNumber = draft.duration.trim() ? Number(draft.duration) : null;
  const durationInvalid = durationNumber !== null && (!Number.isInteger(durationNumber) || durationNumber < 5 || durationNumber > 1800);
  const missing = !draft.audience.trim() || !draft.thesis.trim();

  const save = useMutation({
    mutationFn: () => {
      const current = qc.getQueryData<typeof tree>(qk.tree(session)) ?? tree;
      const brief: Brief = {
        audience: draft.audience.trim().slice(0, 300),
        thesis: draft.thesis.trim().slice(0, 500),
        context: draft.context.trim().slice(0, 1000),
        takeaway: draft.takeaway.trim().slice(0, 500),
        format: tree.brief?.format ?? 'vertical-9x16',
        tone: draft.tone.trim().slice(0, 120),
        target_duration_s: durationNumber,
        constraints: lines(draft.constraints),
        required_claims: lines(draft.required),
      };
      return api.saveBrief(session, current.tree_version, brief);
    },
    onSuccess: (next) => {
      setTreeData(qc, session, next);
      setDirty(false);
      const hasStories = next.nodes.some((n) => n.stage === 'story');
      toast.show({
        message: hasStories ? 'Brief salvato. Le storie esistenti restano; chiedi al Director di rivederle se serve.' : 'Brief salvato.',
        tone: 'keep',
      });
    },
  });

  const update = (key: keyof Draft) => (event: { target: { value: string } }) => {
    setDraft((d) => ({ ...d, [key]: event.target.value }));
    setDirty(true);
  };

  const stale = save.error instanceof ApiError && save.error.code === 'stale_version';

  return (
    <section className="ps-brief" aria-labelledby={`${ids.audience}-title`}>
      <header className="ps-brief__header">
        <h2 id={`${ids.audience}-title`} className="ps-brief__title">
          Di cosa parla il video?
        </h2>
        <p className="ps-brief__hint">Il Director usa queste risposte per proporre le storie.</p>
      </header>
      <form
        className="ps-brief__form"
        onSubmit={(e) => {
          e.preventDefault();
          setTouched(true);
          if (missing || durationInvalid) return;
          save.mutate();
        }}
      >
        <div className="ps-brief__l1">
          <div className="ps-field">
            <label className="ps-field__label" htmlFor={ids.audience}>
              A chi parli
            </label>
            <input
              id={ids.audience}
              className="ps-field__input"
              maxLength={300}
              value={draft.audience}
              onChange={update('audience')}
              placeholder="Es. professionisti che riciclano le password"
              aria-invalid={touched && !draft.audience.trim() ? true : undefined}
            />
          </div>
          <div className="ps-field">
            <label className="ps-field__label" htmlFor={ids.thesis}>
              Cosa deve capire
            </label>
            <input
              id={ids.thesis}
              className="ps-field__input"
              maxLength={500}
              value={draft.thesis}
              onChange={update('thesis')}
              placeholder="Es. un password manager fa risparmiare tempo"
              aria-invalid={touched && !draft.thesis.trim() ? true : undefined}
            />
          </div>
          <div className="ps-field ps-field--narrow">
            <label className="ps-field__label" htmlFor={ids.duration}>
              Durata in secondi
            </label>
            <input
              id={ids.duration}
              className="ps-field__input ps-num"
              inputMode="numeric"
              value={draft.duration}
              onChange={update('duration')}
              placeholder="60"
              aria-invalid={durationInvalid ? true : undefined}
              aria-describedby={durationInvalid ? `${ids.duration}-err` : undefined}
            />
            {durationInvalid && (
              <span id={`${ids.duration}-err`} className="ps-field__error">
                Da 5 a 1800 secondi.
              </span>
            )}
          </div>
        </div>
        {touched && missing && <p className="ps-field__error">Scrivi almeno a chi parli e cosa deve capire.</p>}
        <Disclosure summary="Altri dettagli" level="inline">
          <div className="ps-brief__l2">
            <div className="ps-field">
              <label className="ps-field__label" htmlFor={ids.takeaway}>
                Cosa deve fare dopo
              </label>
              <input id={ids.takeaway} className="ps-field__input" maxLength={500} value={draft.takeaway} onChange={update('takeaway')} />
            </div>
            <div className="ps-field">
              <label className="ps-field__label" htmlFor={ids.tone}>
                Tono
              </label>
              <input id={ids.tone} className="ps-field__input" maxLength={120} value={draft.tone} onChange={update('tone')} placeholder="Es. diretto, concreto" />
            </div>
            <div className="ps-field ps-field--wide">
              <label className="ps-field__label" htmlFor={ids.context}>
                Contesto
              </label>
              <textarea id={ids.context} className="ps-field__input" rows={2} maxLength={1000} value={draft.context} onChange={update('context')} />
            </div>
            <div className="ps-field">
              <label className="ps-field__label" htmlFor={ids.required}>
                Frasi da non perdere <span className="ps-muted">(una per riga)</span>
              </label>
              <textarea id={ids.required} className="ps-field__input" rows={3} value={draft.required} onChange={update('required')} />
            </div>
            <div className="ps-field">
              <label className="ps-field__label" htmlFor={ids.constraints}>
                Vincoli <span className="ps-muted">(uno per riga)</span>
              </label>
              <textarea id={ids.constraints} className="ps-field__input" rows={3} value={draft.constraints} onChange={update('constraints')} />
            </div>
          </div>
        </Disclosure>
        {save.isError && (
          <StatusBanner
            tone="danger"
            title={stale ? 'Il progetto è cambiato mentre scrivevi' : 'Brief non salvato'}
            actions={
              stale ? (
                <Button
                  size="sm"
                  variant="secondary"
                  icon="refresh"
                  onClick={() => {
                    save.reset();
                    void qc.invalidateQueries({ queryKey: qk.tree(session) });
                  }}
                >
                  Aggiorna e riprova
                </Button>
              ) : undefined
            }
          >
            {stale ? 'Le tue modifiche sono ancora qui: aggiorna la vista e salva di nuovo.' : errorMessage(save.error)}
          </StatusBanner>
        )}
        <div className="ps-brief__actions">
          <span className="ps-brief__state" role="status">
            {dirty ? 'Modifiche non salvate' : tree.brief ? 'Brief salvato' : 'Nessun brief ancora'}
          </span>
          <Button type="submit" variant={dirty ? 'primary' : 'secondary'} busy={save.isPending} disabled={!dirty}>
            Salva il brief
          </Button>
        </div>
      </form>
    </section>
  );
}
