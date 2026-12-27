import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  deleteBrandProfile,
  fetchBrandProfiles,
  saveBrandProfile,
} from '../api/client';
import type { BrandProfileItem, BrandProfileTokens } from '../api/types';

const BEHAVIOR_LABELS: Record<string, string> = {
  static: 'Statico',
  kinetic: 'Dinamico (pulse su ASR)',
  word_focus: 'Focus parola attiva',
  compact_vivo: 'C2 progressivo (Inter Bold + riquadro)',
};

const ANCHOR_LABELS: Record<string, string> = {
  upper_left: 'Alto sinistra',
  upper_center: 'Alto centro',
  upper_right: 'Alto destra',
  center: 'Centro',
};

const EASING_LABELS: Record<string, string> = {
  linear: 'Lineare',
  ease_out: 'Ease out',
  ease_in_out: 'Ease in-out',
};

const PALETTE_LABELS: Array<[keyof BrandProfileTokens['palette'], string]> = [
  ['primary', 'Primario / card'],
  ['secondary', 'Secondario'],
  ['accent', 'Accento parole chiave'],
  ['text', 'Testo sottotitoli'],
  ['background', 'Sfondo / riquadro'],
];

function cloneTokens(tokens: BrandProfileTokens): BrandProfileTokens {
  return JSON.parse(JSON.stringify(tokens)) as BrandProfileTokens;
}

function luminance(hex: string): number {
  const clean = /^#[0-9A-Fa-f]{6}$/.test(hex) ? hex : '#000000';
  const ch = (i: number) => {
    const c = parseInt(clean.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * ch(1) + 0.7152 * ch(3) + 0.0722 * ch(5);
}

function contrastRatio(a: string, b: string): number {
  const la = luminance(a);
  const lb = luminance(b);
  const hi = Math.max(la, lb);
  const lo = Math.min(la, lb);
  return (hi + 0.05) / (lo + 0.05);
}

function normalizeHex(input: string): string {
  const upper = input.toUpperCase();
  if (/^#[0-9A-F]{6}$/.test(upper)) return upper;
  return input;
}

type InspectorTab = 'identity' | 'colors' | 'type' | 'captions' | 'motion' | 'safe';

export function BrandKitView() {
  const queryClient = useQueryClient();
  const catalogQuery = useQuery({
    queryKey: ['brand-profiles'],
    queryFn: fetchBrandProfiles,
  });

  const data = catalogQuery.data;
  const profiles = data?.profiles ?? [];
  const builtins = useMemo(() => profiles.filter((p) => !p.custom), [profiles]);
  const customs = useMemo(() => profiles.filter((p) => p.custom), [profiles]);

  const [selectedId, setSelectedId] = useState<string>('');
  const [isNewDraft, setIsNewDraft] = useState<boolean>(false);
  const [draftId, setDraftId] = useState<string | undefined>(undefined);
  const [baseId, setBaseId] = useState<string | null>(null);
  const [label, setLabel] = useState<string>('');
  const [intent, setIntent] = useState<string>('');
  const [tokens, setTokens] = useState<BrandProfileTokens | null>(null);
  const [tab, setTab] = useState<InspectorTab>('colors');
  const [showSafeArea, setShowSafeArea] = useState<boolean>(true);
  const [status, setStatus] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);

  function loadProfile(item: BrandProfileItem) {
    setSelectedId(item.profile_id);
    setIsNewDraft(false);
    setDraftId(item.custom ? item.profile_id : undefined);
    setBaseId(item.custom ? item.base_profile_id ?? 'clean_tech' : item.profile_id);
    setLabel(item.label);
    setIntent(item.intent);
    setTokens(cloneTokens(item.tokens));
    setStatus(null);
  }

  function startDuplicate(source: BrandProfileItem) {
    const resolvedBase = source.custom ? source.base_profile_id ?? 'clean_tech' : source.profile_id;
    setSelectedId('');
    setIsNewDraft(true);
    setDraftId(undefined);
    setBaseId(resolvedBase);
    setLabel(`${source.label} (copia)`.slice(0, 80));
    setIntent(source.intent);
    setTokens(cloneTokens(source.tokens));
    setTab('identity');
    setStatus(null);
  }

  useEffect(() => {
    if (!profiles.length) return;
    if (isNewDraft && tokens) return;
    if (selectedId) {
      const match = profiles.find((p) => p.profile_id === selectedId);
      if (match) {
        if (!tokens) loadProfile(match);
        return;
      }
    }
    loadProfile(customs[0] ?? builtins[0] ?? profiles[0]);
  }, [profiles.length]);

  const currentProfile = useMemo(
    () => (isNewDraft ? null : profiles.find((p) => p.profile_id === selectedId) ?? null),
    [isNewDraft, profiles, selectedId],
  );
  const isReadOnly = Boolean(currentProfile && !currentProfile.custom);

  const saveMutation = useMutation({
    mutationFn: () =>
      saveBrandProfile({
        profile_id: draftId,
        label: label.trim(),
        intent: intent.trim(),
        base_profile_id: baseId,
        tokens: tokens!,
      }),
    onSuccess: (res) => {
      queryClient.setQueryData(['brand-profiles'], {
        profiles: res.profiles,
        fonts: res.fonts,
        behaviors: res.behaviors,
        weights: res.weights,
        treatments: res.treatments,
        anchors: res.anchors,
        easings: res.easings,
      });
      void queryClient.invalidateQueries({ queryKey: ['workflow-state'] });
      loadProfile(res.profile);
      setStatus({ kind: 'ok', text: `Stile «${res.profile.label}» salvato.` });
    },
    onError: (err) => {
      setStatus({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Salvataggio non riuscito.',
      });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteBrandProfile(id),
    onSuccess: (res) => {
      queryClient.setQueryData(['brand-profiles'], {
        profiles: res.profiles,
        fonts: res.fonts,
        behaviors: res.behaviors,
        weights: res.weights,
        treatments: res.treatments,
        anchors: res.anchors,
        easings: res.easings,
      });
      void queryClient.invalidateQueries({ queryKey: ['workflow-state'] });
      const fallback = res.profiles[0];
      if (fallback) loadProfile(fallback);
      setStatus({ kind: 'ok', text: 'Stile personalizzato eliminato.' });
    },
    onError: (err) => {
      setStatus({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Eliminazione non riuscita.',
      });
    },
  });

  function updateToken<
    G extends keyof BrandProfileTokens,
    K extends keyof BrandProfileTokens[G],
  >(group: G, field: K, value: BrandProfileTokens[G][K]) {
    setTokens((prev) =>
      prev
        ? {
            ...prev,
            [group]: {
              ...prev[group],
              [field]: value,
            },
          }
        : prev,
    );
    setStatus(null);
  }

  const contrastStats = useMemo(() => {
    if (!tokens) return null;
    const behind =
      tokens.caption.treatment === 'box'
        ? tokens.palette.background
        : tokens.caption.outline_color;
    return {
      text: contrastRatio(tokens.palette.text, behind),
      accent: contrastRatio(tokens.palette.accent, behind),
      sameAccent: tokens.palette.accent === tokens.palette.text,
    };
  }, [tokens]);

  if (catalogQuery.isLoading || !tokens) {
    return (
      <div className="wf-empty">
        <span className="wf-spinner" aria-hidden="true" />
        <p>Caricamento Brand Kit…</p>
      </div>
    );
  }

  if (catalogQuery.isError || !data) {
    return (
      <div className="wf-empty">
        <h2>Brand Kit non disponibile</h2>
        <p>{catalogQuery.error instanceof Error ? catalogQuery.error.message : 'Errore di caricamento.'}</p>
        <button type="button" className="btn btn-outline" onClick={() => void catalogQuery.refetch()}>
          Riprova
        </button>
      </div>
    );
  }

  const isIvoryBase = baseId === 'ibrida_avorio';
  const isBox = tokens.caption.treatment === 'box';
  const captionBg = isBox ? tokens.palette.background : 'transparent';
  const outlinePx = Math.max(1, Math.min(3, Math.round(tokens.caption.outline_size / 2)));
  const captionShadow = isBox
    ? 'none'
    : `0 ${outlinePx}px 0 ${tokens.caption.outline_color}, 0 -${outlinePx}px 0 ${tokens.caption.outline_color}, ${outlinePx}px 0 0 ${tokens.caption.outline_color}, -${outlinePx}px 0 0 ${tokens.caption.outline_color}`;
  const cardBg = isIvoryBase ? tokens.palette.primary : tokens.palette.background;
  const cardInk = isIvoryBase ? '#111827' : tokens.palette.text;
  const cardBorder = isIvoryBase ? 'rgba(17, 24, 39, 0.16)' : tokens.palette.accent;
  const anchorClass =
    tokens.graphics.anchor === 'upper_left'
      ? 'is-upper-left'
      : tokens.graphics.anchor === 'upper_right'
        ? 'is-upper-right'
        : tokens.graphics.anchor === 'center'
          ? 'is-center'
          : 'is-upper-center';

  return (
    <div className="bk-view">
      <div className="bk-header">
        <div>
          <p className="wf-eyebrow">Brand Kit</p>
          <h1 className="wf-page-title">
            Gestisci gli <em>stili del brand</em>
          </h1>
          <p className="wf-secondary" style={{ margin: '4px 0 0', fontSize: '13px' }}>
            Esplora i profili di sistema o crea varianti personalizzate con anteprima 9:16 e
            verifica immediata del contrasto WCAG.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => startDuplicate(currentProfile ?? builtins[0])}
        >
          + Nuovo stile
        </button>
      </div>

      <div className="bk-layout">
        {/* Left column: Profile lists */}
        <aside className="bk-sidebar" aria-label="Elenco stili brand">
          <div className="bk-group">
            <h2 className="wf-section-label">I tuoi stili ({customs.length})</h2>
            {customs.length === 0 ? (
              <p className="wf-muted" style={{ fontSize: '12px', margin: '6px 0 0' }}>
                Nessuno stile personalizzato. Duplica uno stile di sistema oppure clicca
                «+ Nuovo stile».
              </p>
            ) : (
              <div className="bk-list">
                {customs.map((item) => (
                  <button
                    key={item.profile_id}
                    type="button"
                    className={`bk-list-item${!isNewDraft && selectedId === item.profile_id ? ' is-active' : ''}`}
                    onClick={() => loadProfile(item)}
                  >
                    <div className="bk-list-swatches">
                      <span style={{ background: item.tokens.palette.primary }} />
                      <span style={{ background: item.tokens.palette.accent }} />
                      <span style={{ background: item.tokens.palette.background }} />
                    </div>
                    <div className="bk-list-text">
                      <strong>{item.label}</strong>
                      <small>{item.tokens.type.primary_family} · {BEHAVIOR_LABELS[item.tokens.caption.behavior]?.split(' ')[0] ?? item.tokens.caption.behavior}</small>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="bk-group">
            <h2 className="wf-section-label">Stili di sistema ({builtins.length})</h2>
            <div className="bk-list">
              {builtins.map((item) => (
                <button
                  key={item.profile_id}
                  type="button"
                  className={`bk-list-item${!isNewDraft && selectedId === item.profile_id ? ' is-active' : ''}`}
                  onClick={() => loadProfile(item)}
                >
                  <div className="bk-list-swatches">
                    <span style={{ background: item.tokens.palette.primary }} />
                    <span style={{ background: item.tokens.palette.accent }} />
                    <span style={{ background: item.tokens.palette.background }} />
                  </div>
                  <div className="bk-list-text">
                    <strong>{item.label}</strong>
                    <small>{item.tokens.type.primary_family} · {item.tokens.caption.font_size}px</small>
                  </div>
                </button>
              ))}
            </div>
          </div>
        </aside>

        {/* Right column: Live 9:16 preview + Inspector */}
        <section className="bk-editor">
          <div className="bk-stage-col">
            <div className="bk-stage-head">
              <strong style={{ fontSize: '12.5px' }}>Anteprima 9:16</strong>
              <label className="bk-check">
                <input
                  type="checkbox"
                  checked={showSafeArea}
                  onChange={(e) => setShowSafeArea(e.target.checked)}
                />
                Area sicura
              </label>
            </div>

            <div
              className="bk-phone"
              style={{
                background: `radial-gradient(circle at 50% 42%, rgba(255,255,255,0.09), transparent 62%), linear-gradient(180deg, ${tokens.palette.primary}38 0%, #090e15 100%)`,
              }}
            >
              {showSafeArea && (
                <div
                  className="bk-safe-area"
                  style={{
                    top: `${tokens.safe_area.top_pct}%`,
                    bottom: `${tokens.safe_area.bottom_pct}%`,
                    left: `${tokens.safe_area.side_pct}%`,
                    right: `${tokens.safe_area.side_pct}%`,
                  }}
                />
              )}

              <div className="bk-speaker" aria-hidden="true" />

              <div
                className={`bk-card-mock ${anchorClass}`}
                style={{
                  background: cardBg,
                  color: cardInk,
                  borderColor: cardBorder,
                  borderRadius: `${Math.min(18, Math.max(2, Math.round(tokens.layout.corner_radius_px / 2)))}px`,
                  padding: `${Math.max(5, Math.round(tokens.layout.spacing_px * 0.45))}px ${Math.max(8, Math.round(tokens.layout.spacing_px * 0.75))}px`,
                  fontFamily: `"${tokens.type.secondary_family}", sans-serif`,
                  fontWeight: tokens.type.secondary_weight,
                  fontSize: `${Math.max(10, Math.min(16, Math.round(tokens.graphics.font_size / 4.5)))}px`,
                }}
              >
                <span className="brand-kit-card-dot" style={{ background: tokens.palette.accent }} />
                <span>{isIvoryBase ? 'Inserto avorio' : 'Dato chiave'}</span>
              </div>

              <div
                className="bk-caption-wrap"
                style={{
                  top: `${tokens.caption.y_pct}%`,
                  left: `${tokens.safe_area.side_pct}%`,
                  right: `${tokens.safe_area.side_pct}%`,
                }}
              >
                <div
                  className="bk-caption"
                  style={{
                    background: captionBg,
                    color: tokens.palette.text,
                    textShadow: captionShadow,
                    borderRadius: `${Math.min(14, Math.max(2, Math.round(tokens.layout.corner_radius_px / 2.5)))}px`,
                    fontFamily: `"${tokens.type.primary_family}", sans-serif`,
                    fontWeight: tokens.type.primary_weight,
                    fontSize: `${Math.max(12, Math.min(19, Math.round(tokens.caption.font_size / 4.1)))}px`,
                  }}
                >
                  Ecco come appare il{' '}
                  <span style={{ color: tokens.palette.accent }}>tuo brand</span> nel video
                </div>
              </div>
            </div>

            {contrastStats && (
              <div className="bk-contrast-row">
                <span className={`pill ${contrastStats.text >= 4.5 ? 'pill-keep' : 'pill-danger'}`}>
                  Testo {contrastStats.text.toFixed(1)}:1 {contrastStats.text >= 4.5 ? '✓' : '(< 4,5)'}
                </span>
                <span
                  className={`pill ${!contrastStats.sameAccent && contrastStats.accent >= 3 ? 'pill-keep' : 'pill-danger'}`}
                >
                  Accento {contrastStats.accent.toFixed(1)}:1{' '}
                  {!contrastStats.sameAccent && contrastStats.accent >= 3 ? '✓' : '(basso)'}
                </span>
              </div>
            )}
          </div>

          <div className="bk-inspector-col">
            <div className="bk-inspector-head">
              <div>
                <h2 style={{ margin: 0, fontSize: '16px' }}>
                  {isNewDraft ? 'Nuovo stile personalizzato' : label}
                </h2>
                <small className="wf-muted">
                  {isReadOnly
                    ? 'Stile di sistema (sola lettura). Duplicalo per personalizzare colori, font e layout.'
                    : isNewDraft
                      ? 'Bozza non ancora salvata.'
                      : 'Stile personalizzato salvato localmente.'}
                </small>
              </div>
              <div className="cut-actions">
                {currentProfile && (
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    onClick={() => startDuplicate(currentProfile)}
                  >
                    Duplica e personalizza
                  </button>
                )}
                {currentProfile?.custom && (
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={deleteMutation.isPending}
                    onClick={() => {
                      if (window.confirm(`Eliminare lo stile «${currentProfile.label}»?`)) {
                        deleteMutation.mutate(currentProfile.profile_id);
                      }
                    }}
                  >
                    Elimina
                  </button>
                )}
              </div>
            </div>

            <div className="bk-tabs" role="tablist" aria-label="Sezioni stile">
              {(
                [
                  ['identity', 'Identità'],
                  ['colors', 'Colori'],
                  ['type', 'Tipografia'],
                  ['captions', 'Sottotitoli'],
                  ['motion', 'Card & Motion'],
                  ['safe', 'Area & Audio'],
                ] as Array<[InspectorTab, string]>
              ).map(([k, title]) => (
                <button
                  key={k}
                  type="button"
                  role="tab"
                  aria-selected={tab === k}
                  className={`bk-tab${tab === k ? ' is-active' : ''}`}
                  onClick={() => setTab(k)}
                >
                  {title}
                </button>
              ))}
            </div>

            <div className="bk-form">
              {tab === 'identity' && (
                <div className="bk-grid">
                  <label className="bk-wide">
                    Nome stile
                    <input
                      type="text"
                      maxLength={80}
                      value={label}
                      disabled={isReadOnly}
                      onChange={(e) => setLabel(e.target.value)}
                    />
                  </label>
                  <label className="bk-wide">
                    Descrizione / quando usarlo
                    <textarea
                      rows={3}
                      maxLength={240}
                      value={intent}
                      disabled={isReadOnly}
                      onChange={(e) => setIntent(e.target.value)}
                    />
                  </label>
                  <label className="bk-wide">
                    Profilo base compatibile (per il motore v11)
                    <select
                      value={baseId ?? 'clean_tech'}
                      disabled={isReadOnly}
                      onChange={(e) => setBaseId(e.target.value)}
                    >
                      {builtins.map((b) => (
                        <option key={b.profile_id} value={b.profile_id}>
                          {b.label}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              )}

              {tab === 'colors' && (
                <div className="bk-color-grid">
                  {PALETTE_LABELS.map(([key, title]) => (
                    <label key={key} className="bk-color-row">
                      <span>{title}</span>
                      <div className="bk-color-controls">
                        <input
                          type="color"
                          value={/^#[0-9A-Fa-f]{6}$/.test(tokens.palette[key]) ? tokens.palette[key] : '#000000'}
                          disabled={isReadOnly}
                          onChange={(e) => updateToken('palette', key, e.target.value.toUpperCase())}
                        />
                        <input
                          type="text"
                          className="mono"
                          maxLength={7}
                          value={tokens.palette[key]}
                          disabled={isReadOnly}
                          onChange={(e) => updateToken('palette', key, normalizeHex(e.target.value))}
                        />
                      </div>
                    </label>
                  ))}
                </div>
              )}

              {tab === 'type' && (
                <div className="bk-grid">
                  <label>
                    Font sottotitoli (primario)
                    <select
                      value={tokens.type.primary_family}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('type', 'primary_family', e.target.value)}
                    >
                      {data.fonts.map((f) => (
                        <option key={f} value={f}>{f}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Peso primario
                    <select
                      value={tokens.type.primary_weight}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('type', 'primary_weight', Number(e.target.value))}
                    >
                      {data.weights.map((w) => (
                        <option key={w} value={w}>{w}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Font card (secondario)
                    <select
                      value={tokens.type.secondary_family}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('type', 'secondary_family', e.target.value)}
                    >
                      {data.fonts.map((f) => (
                        <option key={f} value={f}>{f}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Peso secondario
                    <select
                      value={tokens.type.secondary_weight}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('type', 'secondary_weight', Number(e.target.value))}
                    >
                      {data.weights.map((w) => (
                        <option key={w} value={w}>{w}</option>
                      ))}
                    </select>
                  </label>
                </div>
              )}

              {tab === 'captions' && (
                <div className="bk-grid">
                  <label className="bk-wide">
                    Comportamento
                    <select
                      value={tokens.caption.behavior}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('caption', 'behavior', e.target.value)}
                    >
                      {data.behaviors.map((b) => (
                        <option key={b} value={b}>{BEHAVIOR_LABELS[b] ?? b}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Trattamento
                    <select
                      value={tokens.caption.treatment}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('caption', 'treatment', e.target.value as 'outline' | 'box')}
                    >
                      <option value="outline">Contorno</option>
                      <option value="box">Riquadro</option>
                    </select>
                  </label>
                  <label>
                    Dimensione (60–72 px)
                    <input
                      type="number"
                      min={60}
                      max={72}
                      value={tokens.caption.font_size}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('caption', 'font_size', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Spessore contorno (0–8 px)
                    <input
                      type="number"
                      min={0}
                      max={8}
                      value={tokens.caption.outline_size}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('caption', 'outline_size', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Colore contorno
                    <div className="bk-color-controls">
                      <input
                        type="color"
                        value={/^#[0-9A-Fa-f]{6}$/.test(tokens.caption.outline_color) ? tokens.caption.outline_color : '#000000'}
                        disabled={isReadOnly}
                        onChange={(e) => updateToken('caption', 'outline_color', e.target.value.toUpperCase())}
                      />
                      <input
                        type="text"
                        className="mono"
                        maxLength={7}
                        value={tokens.caption.outline_color}
                        disabled={isReadOnly}
                        onChange={(e) => updateToken('caption', 'outline_color', normalizeHex(e.target.value))}
                      />
                    </div>
                  </label>
                  <label className="bk-wide">
                    Posizione verticale ({tokens.caption.y_pct}%)
                    <input
                      type="range"
                      min={60}
                      max={85}
                      value={tokens.caption.y_pct}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('caption', 'y_pct', Number(e.target.value))}
                    />
                  </label>
                </div>
              )}

              {tab === 'motion' && (
                <div className="bk-grid">
                  <label>
                    Ancoraggio card
                    <select
                      value={tokens.graphics.anchor}
                      disabled={isReadOnly}
                      onChange={(e) =>
                        updateToken(
                          'graphics',
                          'anchor',
                          e.target.value as BrandProfileTokens['graphics']['anchor'],
                        )
                      }
                    >
                      {data.anchors.map((a) => (
                        <option key={a} value={a}>{ANCHOR_LABELS[a] ?? a}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Font card (40–96 px)
                    <input
                      type="number"
                      min={40}
                      max={96}
                      value={tokens.graphics.font_size}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('graphics', 'font_size', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Raggio angoli (0–48 px)
                    <input
                      type="number"
                      min={0}
                      max={48}
                      value={tokens.layout.corner_radius_px}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('layout', 'corner_radius_px', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Spaziatura (4–32 px)
                    <input
                      type="number"
                      min={4}
                      max={32}
                      value={tokens.layout.spacing_px}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('layout', 'spacing_px', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Durata animazione (120–600 ms)
                    <input
                      type="number"
                      min={120}
                      max={600}
                      step={20}
                      value={tokens.motion.duration_ms}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('motion', 'duration_ms', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Curva easing
                    <select
                      value={tokens.motion.easing}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('motion', 'easing', e.target.value)}
                    >
                      {data.easings.map((e) => (
                        <option key={e} value={e}>{EASING_LABELS[e] ?? e}</option>
                      ))}
                    </select>
                  </label>
                </div>
              )}

              {tab === 'safe' && (
                <div className="bk-grid">
                  <label>
                    Margine alto (4–20%)
                    <input
                      type="number"
                      min={4}
                      max={20}
                      value={tokens.safe_area.top_pct}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('safe_area', 'top_pct', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Margine basso (8–30%)
                    <input
                      type="number"
                      min={8}
                      max={30}
                      value={tokens.safe_area.bottom_pct}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('safe_area', 'bottom_pct', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Margine laterale (3–12%)
                    <input
                      type="number"
                      min={3}
                      max={12}
                      value={tokens.safe_area.side_pct}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('safe_area', 'side_pct', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Card max / minuto (0–6)
                    <input
                      type="number"
                      min={0}
                      max={6}
                      value={tokens.density.max_graphics_per_minute}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('density', 'max_graphics_per_minute', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    Target LUFS (hint)
                    <input
                      type="number"
                      min={-18}
                      max={-12}
                      value={tokens.audio.target_lufs}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('audio', 'target_lufs', Number(e.target.value))}
                    />
                  </label>
                  <label>
                    True Peak (0.1 dBTP, hint)
                    <input
                      type="number"
                      min={-30}
                      max={-10}
                      value={tokens.audio.true_peak_tenths}
                      disabled={isReadOnly}
                      onChange={(e) => updateToken('audio', 'true_peak_tenths', Number(e.target.value))}
                    />
                  </label>
                </div>
              )}
            </div>

            {status && (
              <p
                role="status"
                className={status.kind === 'error' ? 'cut-editor-error' : 'bk-status-ok'}
              >
                {status.text}
              </p>
            )}

            {!isReadOnly && (
              <div className="bk-footer">
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={saveMutation.isPending}
                  onClick={() => {
                    if (currentProfile) loadProfile(currentProfile);
                    else loadProfile(customs[0] ?? builtins[0]);
                  }}
                >
                  Annulla modifiche
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={saveMutation.isPending || !label.trim()}
                  onClick={() => saveMutation.mutate()}
                >
                  {saveMutation.isPending ? 'Salvataggio…' : 'Salva stile'}
                </button>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
