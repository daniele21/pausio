import { SoundPanel } from './SoundPanel';
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { applyBrand, fetchLibraryState } from '../api/client';
import type { BrandProfileItem, WorkflowState } from '../api/types';

const BEHAVIOR_LABELS: Record<string, string> = {
  compact_vivo: 'C2 progressivo',
  static: 'Statico',
  kinetic: 'Dinamico',
  word_focus: 'Focus parola',
};

const ANCHOR_LABELS: Record<string, string> = {
  upper_left: 'Alto sx',
  upper_center: 'Alto centro',
  upper_right: 'Alto dx',
  center: 'Centro',
};

function anchorClass(anchor: string): string {
  switch (anchor) {
    case 'upper_left':
      return 'is-upper-left';
    case 'upper_right':
      return 'is-upper-right';
    case 'center':
      return 'is-center';
    default:
      return 'is-upper-center';
  }
}

function BrandPreviewFrame({ item }: { item: BrandProfileItem }) {
  const { palette, type, caption, graphics, layout } = item.tokens;
  const isIvory = ['ibrida_avorio', 'moltisanti_signature'].includes(item.profile_id);
  const isBox = caption.treatment === 'box';
  const captionBg = isBox ? palette.background : 'transparent';
  const captionShadow = isBox
    ? 'none'
    : `0 1px 0 ${caption.outline_color}, 0 -1px 0 ${caption.outline_color}, 1px 0 0 ${caption.outline_color}, -1px 0 0 ${caption.outline_color}`;
  const cardBg = isIvory ? palette.primary : palette.background;
  const cardInk = isIvory ? '#111827' : palette.text;
  const cardBorder = isIvory ? 'rgba(17, 24, 39, 0.16)' : palette.accent;

  return (
    <div
      className="brand-kit-preview"
      aria-hidden="true"
      style={{
        background: `radial-gradient(circle at 50% 42%, rgba(255,255,255,0.08), transparent 62%), linear-gradient(180deg, ${palette.primary}33 0%, #0b1017 100%)`,
      }}
    >
      {/* Subtle speaker silhouette for 9:16 framing context */}
      <div className="brand-kit-speaker" />

      {/* Anchored card mock */}
      <div
        className={`brand-kit-card-mock ${anchorClass(graphics.anchor)}`}
        style={{
          background: cardBg,
          color: cardInk,
          borderColor: cardBorder,
          borderRadius: `${Math.min(12, Math.max(3, Math.round(layout.corner_radius_px / 2)))}px`,
          fontFamily: `"${type.secondary_family}", sans-serif`,
          fontWeight: type.secondary_weight,
        }}
      >
        <span
          className="brand-kit-card-dot"
          style={{ background: palette.accent }}
        />
        <span>{isIvory ? 'Inserto avorio' : 'Card dato'}</span>
      </div>

      {/* Caption mock at real y_pct */}
      <div
        className="brand-kit-caption-wrap"
        style={{ top: `${Math.min(82, Math.max(58, caption.y_pct))}%` }}
      >
        <div
          className="brand-kit-caption"
          style={{
            background: captionBg,
            color: palette.text,
            textShadow: captionShadow,
            borderRadius: `${Math.min(8, Math.max(2, Math.round(layout.corner_radius_px / 3)))}px`,
            fontFamily: `"${type.primary_family}", sans-serif`,
            fontWeight: type.primary_weight,
          }}
        >
          Questo è il{' '}
          <span style={{ color: palette.accent }}>tuo stile</span>
        </div>
      </div>
    </div>
  );
}

export function BrandControl({ workflow }: { workflow: WorkflowState }) {
  const cache = useQueryClient();
  const catalog = workflow.brand_catalog ?? [];
  const [profile, setProfile] = useState(
    workflow.brand_profile ?? workflow.brand_default ?? 'moltisanti_signature',
  );
  const [choices, setChoices] = useState<Record<string, string>>({});
  const outro = choices[profile] ?? workflow.brand_outros?.[profile] ?? 'A';
  const [progress, setProgress] = useState('');

  const update = useMutation({
    mutationFn: async () => {
      setProgress('Salvataggio delle proposte…');
      let job = await applyBrand(workflow, profile, outro);
      while (job.kind === 'brand-previews' && job.status === 'running') {
        setProgress(`Anteprime pronte ${job.done} di ${job.total}`);
        await new Promise((resolve) => setTimeout(resolve, 1500));
        job = (await fetchLibraryState(workflow.session, workflow.variant)).job;
      }
      if (job.kind !== 'brand-previews' || job.status !== 'done') {
        throw new Error(job.error || 'Controlla lo stato delle anteprime.');
      }
      setProgress(`Anteprime pronte · ${job.done} di ${job.total}`);
    },
    onSettled: () => cache.invalidateQueries(),
  });

  const activeItem = catalog.find((c) => c.profile_id === (workflow.brand_profile ?? workflow.brand_default));
  const selectedItem = catalog.find((c) => c.profile_id === profile);

  return (
    <details className="brand-kit-details">
      <summary className="brand-kit-summary">
        <span>Stile del brand · tutte le proposte Video</span>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
          {activeItem ? (
            <span className="pill pill-keep">{activeItem.label}</span>
          ) : (
            <span className="pill pill-muted">Non impostato</span>
          )}
          <a
            href="/workflow/?view=brand"
            className="wf-muted"
            style={{ fontSize: '11.5px', textDecoration: 'underline' }}
            onClick={(e) => e.stopPropagation()}
          >
            Gestisci stili →
          </a>
        </span>
      </summary>
      <div className="brand-kit-body">
        {profile === "moltisanti_signature" && <SoundPanel workflow={workflow} />}
        <p className="wf-muted" style={{ margin: 0, fontSize: '12.5px' }}>
          Scegli un profilo visivo per le proposte attuali e future di questo montaggio.
          Testi, enfasi e tagli restano invariati. Moltisanti Signature usa Ibrida Avorio C2 con titoli
          animati e inserti avorio se non ci sono altri livelli grafici.
        </p>

        {catalog.length > 0 ? (
          <div className="brand-kit-grid" role="radiogroup" aria-label="Profilo del brand">
            {catalog.map((item) => {
              const selected = item.profile_id === profile;
              const isCurrent = item.profile_id === (workflow.brand_profile ?? workflow.brand_default);
              const { palette, type, caption, graphics } = item.tokens;
              return (
                <button
                  key={item.profile_id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  disabled={update.isPending}
                  className={`brand-kit-card${selected ? ' is-selected' : ''}`}
                  onClick={() => setProfile(item.profile_id)}
                >
                  <BrandPreviewFrame item={item} />
                  <div className="brand-kit-meta">
                    <div className="brand-kit-title-row">
                      <strong>{item.label}</strong>
                      {isCurrent ? (
                        <span className="pill pill-keep" style={{ fontSize: '10.5px', padding: '1px 6px' }}>
                          Attivo
                        </span>
                      ) : selected ? (
                        <span className="pill pill-accent" style={{ fontSize: '10.5px', padding: '1px 6px' }}>
                          Scelto
                        </span>
                      ) : null}
                    </div>
                    <p className="brand-kit-intent">{item.intent}</p>
                    <div className="brand-kit-swatches" aria-label="Palette colori">
                      {(['primary', 'secondary', 'accent', 'text', 'background'] as const).map(
                        (k) => (
                          <span
                            key={k}
                            className="brand-kit-dot"
                            title={`${k}: ${palette[k]}`}
                            style={{ background: palette[k] }}
                          />
                        ),
                      )}
                    </div>
                    <div className="brand-kit-specs">
                      <span>{type.primary_family} {type.primary_weight}</span>
                      <span>{BEHAVIOR_LABELS[caption.behavior] ?? caption.behavior}</span>
                      <span>{caption.treatment === 'box' ? 'Riquadro' : `Contorno ${caption.outline_size}px`} · {caption.font_size}px</span>
                      <span>Card: {ANCHOR_LABELS[graphics.anchor] ?? graphics.anchor}</span>
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        ) : (
          <select
            aria-label="Profilo del brand"
            value={profile}
            disabled={update.isPending}
            onChange={(event) => setProfile(event.target.value)}
          >
            <option value="ibrida_avorio">04 · Ibrida Avorio · C2 A</option>
            <option value="moltisanti_signature">Moltisanti Signature · C2 A</option>
            <option value="clean_tech">Clean Tech</option>
            <option value="editorial_explainer">Editorial Explainer</option>
            <option value="dynamic_social">Dynamic Social</option>
            <option value="editorial_tech">Editorial Tech</option>
          </select>
        )}

        <label>Outro per le nuove proposte · richiede il pacchetto locale
          <select value={outro} disabled={update.isPending}
            onChange={event => setChoices({ ...choices, [profile]: event.target.value })}>
            <option value="A">A · Editoriale · 4,6 s</option>
            <option value="B">B · Navy · 2,9 s</option>
            <option value="off">Nessuna</option>
          </select>
        </label>
        {profile === 'moltisanti_ac' && (
          <p className="wf-muted" role="note">
            A+C usa il brief e le parole delle clip audio selezionate. Controlla le scene
            in anteprima. Senza tempi parola o passaggi pertinenti resta il solo girato.
            La chiusura si sceglie separatamente.
          </p>
        )}
        <div className="brand-kit-actions">
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={update.isPending || !!workflow.phases.video.selection}
            onClick={() => update.mutate()}
          >
            {profile === 'moltisanti_ac' ? 'Genera grafiche A+C e anteprime' : selectedItem
              ? `Applica «${selectedItem.label}» e rigenera`
              : 'Applica a tutte e rigenera'}
          </button>
          <span role="status" className="wf-muted" style={{ fontSize: '12px' }}>
            {update.error?.message ?? progress}
          </span>
        </div>
      </div>
    </details>
  );
}
