import { useEffect, useState, type FormEvent } from 'react';
import type { Brief } from '../api/types';

interface BriefDrawerProps {
  open: boolean;
  brief: Brief | null;
  saving: boolean;
  error: string | null;
  onClose: () => void;
  onSave: (brief: Brief) => void;
}

const EMPTY_BRIEF: Brief = {
  audience: '',
  thesis: '',
  context: '',
  takeaway: '',
  format: '',
  tone: '',
  target_duration_s: null,
  constraints: [],
  required_claims: [],
};

function linesToArray(raw: string): string[] {
  return raw
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
}

export function BriefDrawer({
  open,
  brief,
  saving,
  error,
  onClose,
  onSave,
}: BriefDrawerProps) {
  const [audience, setAudience] = useState('');
  const [thesis, setThesis] = useState('');
  const [context, setContext] = useState('');
  const [takeaway, setTakeaway] = useState('');
  const [format, setFormat] = useState('');
  const [tone, setTone] = useState('');
  const [targetDuration, setTargetDuration] = useState('');
  const [constraintsText, setConstraintsText] = useState('');
  const [requiredClaimsText, setRequiredClaimsText] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const source = brief ?? EMPTY_BRIEF;
    setAudience(source.audience ?? '');
    setThesis(source.thesis ?? '');
    setContext(source.context ?? '');
    setTakeaway(source.takeaway ?? '');
    setFormat(source.format ?? '');
    setTone(source.tone ?? '');
    setTargetDuration(
      source.target_duration_s !== null && source.target_duration_s !== undefined
        ? String(source.target_duration_s)
        : '',
    );
    setConstraintsText((source.constraints ?? []).join('\n'));
    setRequiredClaimsText((source.required_claims ?? []).join('\n'));
    setValidationError(null);
  }, [open, brief]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    let parsedDuration: number | null = null;
    const trimmedDuration = targetDuration.trim();
    if (trimmedDuration) {
      const numeric = Number(trimmedDuration);
      if (!Number.isFinite(numeric) || numeric <= 0 || numeric > 36000) {
        setValidationError(
          'Inserisci una durata indicativa valida in secondi (es. 60).',
        );
        return;
      }
      parsedDuration = Math.round(numeric);
    }

    setValidationError(null);
    onSave({
      audience: audience.trim(),
      thesis: thesis.trim(),
      context: context.trim(),
      takeaway: takeaway.trim(),
      format: format.trim(),
      tone: tone.trim(),
      target_duration_s: parsedDuration,
      constraints: linesToArray(constraintsText),
      required_claims: linesToArray(requiredClaimsText),
    });
  }

  return (
    <div
      className="wf-drawer-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="wf-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="brief-drawer-title"
      >
        <div className="wf-drawer-head">
          <div>
            <p className="wf-eyebrow">Contesto editoriale</p>
            <h2 id="brief-drawer-title" className="wf-card-title">
              Brief della variante
            </h2>
          </div>
          <button
            type="button"
            className="btn btn-outline btn-sm"
            onClick={onClose}
          >
            Chiudi
          </button>
        </div>

        <form
          id="brief-editor-form"
          className="wf-drawer-body"
          onSubmit={handleSubmit}
        >
          <p className="wf-muted" style={{ margin: 0 }}>
            Il brief guida l’AI Director nella proposta narrativa, nel ritmo
            audio e nella direzione visiva. Modificarlo può segnare come da
            rivalutare le fasi successive.
          </p>

          {validationError ? (
            <div className="wf-banner wf-banner-error" role="alert">
              <span className="wf-banner-text">{validationError}</span>
            </div>
          ) : null}

          {error ? (
            <div className="wf-banner wf-banner-error" role="alert">
              <span className="wf-banner-text">{error}</span>
            </div>
          ) : null}

          <div className="wf-form-grid">
            <label className="wf-field wf-form-full">
              <span className="wf-field-label">Pubblico</span>
              <input
                type="text"
                className="wf-input"
                value={audience}
                onChange={(e) => setAudience(e.target.value)}
                placeholder="Es. Founder e creator italiani che registrano da smartphone"
              />
            </label>

            <label className="wf-field wf-form-full">
              <span className="wf-field-label">Tesi</span>
              <textarea
                className="wf-textarea"
                value={thesis}
                onChange={(e) => setThesis(e.target.value)}
                placeholder="Qual è l'idea centrale che il video deve dimostrare?"
              />
            </label>

            <label className="wf-field wf-form-full">
              <span className="wf-field-label">Contesto</span>
              <textarea
                className="wf-textarea"
                value={context}
                onChange={(e) => setContext(e.target.value)}
                placeholder="Da dove nasce questo video, serie o pubblicazione prevista?"
              />
            </label>

            <label className="wf-field wf-form-full">
              <span className="wf-field-label">Takeaway</span>
              <textarea
                className="wf-textarea"
                value={takeaway}
                onChange={(e) => setTakeaway(e.target.value)}
                placeholder="Cosa deve portarsi a casa o fare chi guarda?"
              />
            </label>

            <label className="wf-field">
              <span className="wf-field-label">Formato</span>
              <input
                type="text"
                className="wf-input"
                value={format}
                onChange={(e) => setFormat(e.target.value)}
                placeholder="Es. Reel 9:16, YouTube Shorts"
              />
            </label>

            <label className="wf-field">
              <span className="wf-field-label">Durata indicativa (s)</span>
              <input
                type="number"
                min={1}
                max={36000}
                step={1}
                className="wf-input tabular"
                value={targetDuration}
                onChange={(e) => setTargetDuration(e.target.value)}
                placeholder="Es. 60"
              />
            </label>

            <label className="wf-field wf-form-full">
              <span className="wf-field-label">Tono</span>
              <input
                type="text"
                className="wf-input"
                value={tone}
                onChange={(e) => setTone(e.target.value)}
                placeholder="Es. Diretto, pacato, concreto, zero hype"
              />
            </label>

            <label className="wf-field wf-form-full">
              <span className="wf-field-label">
                Vincoli (uno per riga)
              </span>
              <textarea
                className="wf-textarea"
                value={constraintsText}
                onChange={(e) => setConstraintsText(e.target.value)}
                placeholder={'Niente musica invadente\nSottotitoli leggibili in safe area'}
              />
            </label>

            <label className="wf-field wf-form-full">
              <span className="wf-field-label">
                Affermazioni da preservare (una per riga)
              </span>
              <textarea
                className="wf-textarea"
                value={requiredClaimsText}
                onChange={(e) => setRequiredClaimsText(e.target.value)}
                placeholder="Ogni dato o frase che non deve mai essere tagliata"
              />
            </label>
          </div>
        </form>

        <div className="wf-drawer-foot">
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Annulla
          </button>
          <button
            type="submit"
            form="brief-editor-form"
            className="btn btn-primary"
            disabled={saving}
          >
            {saving ? 'Salvataggio…' : 'Salva brief'}
          </button>
        </div>
      </div>
    </div>
  );
}
