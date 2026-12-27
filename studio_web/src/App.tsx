import { SoundPanel } from './components/SoundPanel';
import type { AudioChoice, VideoChoice } from './api/types';
import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  applyWorkflowPhase,
  branchWorkflowChoices,
  createSession,
  createVariant,
  fetchLibraryState,
  fetchWorkflowState,
  grantFullDirector,
  restoreWorkflowAnalysis,
  revokeSessionGrant,
  saveWorkflowBrief,
  selectWorkflowAlternative,
  sendProjectCommand,
  startMediaJob,
  uploadTakeFile,
} from './api/client';
import type { Brief, PhaseKey, WorkflowState } from './api/types';
import { AudioWorkspace } from './components/AudioWorkspace';
import { BrandKitView } from './components/BrandKitView';
import { BriefDrawer } from './components/BriefDrawer';
import { PreviewQueueProvider } from './components/AlternativePreview';
import { ContentWorkspace } from './components/ContentWorkspace';
import { HistoryDrawer } from './components/HistoryDrawer';
import { LibraryView } from './components/LibraryView';
import { PhaseNav } from './components/PhaseNav';
import { ProjectsEmpty } from './components/ProjectsEmpty';
import { ReviewWorkspace } from './components/ReviewWorkspace';
import { TopBar, type StudioArea } from './components/TopBar';
import { VideoWorkspace } from './components/VideoWorkspace';
import { advancedEditorUrl } from './api/client';

function readUrlSelection(): { session: string; variant: string } {
  const params = new URLSearchParams(window.location.search);
  return {
    session: params.get('session') ?? '',
    variant: params.get('variant') ?? '',
  };
}

function writeUrlSelection(session: string, variant: string, area: StudioArea): void {
  const params = new URLSearchParams();
  if (area !== 'workflow') params.set('view', area);
  if (session) params.set('session', session);
  if (session && variant) params.set('variant', variant);
  const qs = params.toString();
  const next = qs ? `/workflow/?${qs}` : '/workflow/';
  if (window.location.pathname + window.location.search !== next) {
    window.history.replaceState(null, '', next);
  }
}

export function App() {
  const queryClient = useQueryClient();
  const initial = readUrlSelection();

  const [session, setSession] = useState(initial.session);
  const [variant, setVariant] = useState(initial.variant);
  const [viewingPhase, setViewingPhase] = useState<PhaseKey>('content');
  const [activeArea, setActiveArea] = useState<StudioArea>(() => {
    const view = new URLSearchParams(window.location.search).get('view');
    return view === 'library'
      ? 'library'
      : view === 'brand'
        ? 'brand'
        : view === 'sound'
          ? 'sound'
          : 'workflow';
  });
  const [syncedVariantKey, setSyncedVariantKey] = useState('');
  const [briefOpen, setBriefOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [notice, setNotice] = useState<{
    kind: 'info' | 'success' | 'error';
    text: string;
  } | null>(null);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const autoGrantedRef = useRef<Set<string>>(new Set());
  const userRevokedRef = useRef<Set<string>>(new Set());
  const legacyDismissKey = `pausio:dismiss-v1:${session}:${variant}`;
  const [legacyDismissed, setLegacyDismissed] = useState(false);

  useEffect(() => {
    try {
      setLegacyDismissed(window.sessionStorage.getItem(legacyDismissKey) === '1');
    } catch {
      setLegacyDismissed(false);
    }
  }, [legacyDismissKey]);

  const dismissLegacyBanner = () => {
    setLegacyDismissed(true);
    try {
      window.sessionStorage.setItem(legacyDismissKey, '1');
    } catch {
      // sessionStorage may be unavailable in restricted contexts
    }
  };

  useEffect(() => {
    writeUrlSelection(session, variant, activeArea);
  }, [session, variant, activeArea]);

  const libraryQuery = useQuery({
    queryKey: ['library-state', session, variant],
    queryFn: () => fetchLibraryState(session, variant),
    refetchInterval: (query) => {
      const data = query.state.data;
      const queueBusy = Boolean(
        data?.preview_queue?.active ||
          (data?.preview_queue?.queued?.length ?? 0) > 0,
      );
      return data?.job?.status === 'running' || queueBusy ? 1200 : false;
    },
  });

  const libraryData = libraryQuery.data;
  const sessions = libraryData?.sessions ?? [];
  const takes = libraryData?.takes ?? [];
  const variants = libraryData?.variants ?? [];
  const project = libraryData?.project ?? null;
  const job = libraryData?.job ?? {
    status: 'idle' as const,
    kind: null,
    done: 0,
    total: 0,
    error: null,
  };
  const mcpAccess = libraryData?.mcp_access ?? null;

  const hasValidVariant = Boolean(session && variant && project);

  const workflowQuery = useQuery({
    queryKey: ['workflow-state', session, variant],
    queryFn: () => fetchWorkflowState(session, variant),
    enabled: Boolean(session && variant && (variants.includes(variant) || project)),
    retry: 1,
  });

  const workflow = workflowQuery.data ?? null;

  useEffect(() => {
    const key = `${session}::${variant}`;
    if (workflow && key !== syncedVariantKey) {
      setViewingPhase(workflow.active_phase);
      setSyncedVariantKey(key);
    }
  }, [workflow, session, variant, syncedVariantKey]);

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: ['library-state'] });
    void queryClient.invalidateQueries({ queryKey: ['workflow-state'] });
  };

  const setWorkflowCache = (next: WorkflowState) => {
    queryClient.setQueryData(
      ['workflow-state', next.session, next.variant],
      next,
    );
  };

  const handleSessionChange = (nextSession: string) => {
    setSession(nextSession);
    setVariant('');
    setSyncedVariantKey('');
    setNotice(null);
  };

  const handleVariantChange = (nextVariant: string) => {
    setVariant(nextVariant);
    setSyncedVariantKey('');
    setNotice(null);
  };

  const createSessionMutation = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      createSession(id, title),
    onSuccess: (_data, vars) => {
      setSession(vars.id);
      setVariant('');
      setSyncedVariantKey('');
      setNotice({ kind: 'success', text: `Sessione «${vars.title}» creata.` });
      invalidateAll();
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
    },
  });

  const createVariantMutation = useMutation({
    mutationFn: (nextVariant: string) => createVariant(session, nextVariant),
    onSuccess: (_data, nextVariant) => {
      setVariant(nextVariant);
      setSyncedVariantKey('');
      setNotice({ kind: 'success', text: `Variante «${nextVariant}» creata.` });
      invalidateAll();
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
    },
  });

  const grantDirectorMutation = useMutation({
    mutationFn: ({ silent = false }: { silent?: boolean } = {}) => {
      void silent;
      const assets = takes.filter((t) => t.present).map((t) => t.asset_id);
      if (!assets.length) {
        throw new Error('Carica almeno un video disponibile prima di avviare AI Director.');
      }
      if (assets.length > 32) {
        throw new Error('Seleziona fino a 32 video per sessione.');
      }
      userRevokedRef.current.delete(`${session}:${variant}`);
      return grantFullDirector(session, variant, assets);
    },
    onSuccess: (_data, vars) => {
      if (!vars?.silent) {
        setNotice({
          kind: 'success',
          text: 'AI Director attivo su questa variante.',
        });
      }
      invalidateAll();
    },
    onError: (err: Error, vars) => {
      if (!vars?.silent) {
        setNotice({ kind: 'error', text: err.message });
      }
    },
  });

  const revokeDirectorMutation = useMutation({
    mutationFn: () => {
      userRevokedRef.current.add(`${session}:${variant}`);
      return revokeSessionGrant();
    },
    onSuccess: () => {
      setNotice({ kind: 'info', text: 'Accesso AI Director revocato.' });
      invalidateAll();
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
    },
  });

  const briefMutation = useMutation({
    mutationFn: (brief: Brief) =>
      saveWorkflowBrief({
        session,
        variant,
        workflow_version: workflow!.workflow_version,
        revision: project?.revision ?? workflow!.revision,
        brief,
      }),
    onSuccess: (nextWorkflow) => {
      setWorkflowCache(nextWorkflow);
      setBriefOpen(false);
      setNotice({ kind: 'success', text: 'Brief salvato.' });
      void queryClient.invalidateQueries({ queryKey: ['library-state'] });
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
    },
  });

  const selectMutation = useMutation({
    mutationFn: ({
      phase,
      analysisId,
      alternativeId,
      alternativeIds,
      audioChoices,
      videoChoices,
      reason,
    }: {
      phase: 'content' | 'audio' | 'video';
      analysisId: string;
      alternativeId: string;
      alternativeIds?: string[];
      audioChoices?: AudioChoice[];
      videoChoices?: VideoChoice[];
      reason: string;
    }) =>
      selectWorkflowAlternative({
        session,
        variant,
        workflow_version: workflow!.workflow_version,
        revision: project?.revision ?? workflow!.revision,
        phase,
        analysis_id: analysisId,
        alternative_id: alternativeId,
        alternative_ids: alternativeIds,
        audio_choices: audioChoices,
        video_choices: videoChoices,
        reason,
        decision_mode: 'human',
      }),
    onSuccess: (nextWorkflow) => {
      setWorkflowCache(nextWorkflow);
      setViewingPhase(nextWorkflow.active_phase);
      setNotice({ kind: 'success', text: 'Scelta salvata e fase bloccata.' });
      void queryClient.invalidateQueries({ queryKey: ['library-state'] });
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
      void queryClient.invalidateQueries({ queryKey: ['workflow-state'] });
    },
  });

  const applyMutation = useMutation({
    mutationFn: (choice?: { analysisId: string; alternativeId: string }) => {
      const targetPhase: 'content' | 'audio' | 'video' =
        workflow!.phases.video.selection
          ? 'video'
          : workflow!.phases.audio.selection
            ? 'audio'
            : 'content';
      return applyWorkflowPhase({
        session,
        variant,
        workflow_version: workflow!.workflow_version,
        revision: project?.revision ?? workflow!.revision,
        phase: targetPhase,
        ...(choice
          ? { analysis_id: choice.analysisId, alternative_id: choice.alternativeId }
          : {}),
      });
    },
    onSuccess: (result) => {
      setWorkflowCache(result.workflow);
      setNotice({
        kind: 'success',
        text: `Montaggio aggiornato (${result.applied_commands.length} comandi applicati, rev. ${result.revision}).`,
      });
      invalidateAll();
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
      invalidateAll();
    },
  });

  const branchChoicesMutation = useMutation({
    mutationFn: () => {
      if (!workflow) throw new Error('Workflow non caricato.');
      return branchWorkflowChoices({
        session,
        variant,
        workflow_version: workflow.workflow_version,
        revision: project?.revision ?? workflow.revision,
      });
    },
    onSuccess: (result) => {
      setNotice({
        kind: 'success',
        text: `Create ${result.created.length} varianti pronte per anteprima ed export.`,
      });
      invalidateAll();
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
    },
  });

  const restoreMutation = useMutation({
    mutationFn: ({
      analysisId,
      targetVariant,
    }: {
      analysisId: string;
      targetVariant?: string;
    }) => {
      if (!workflow) throw new Error('Workflow non caricato.');
      return restoreWorkflowAnalysis({
        session,
        variant,
        workflow_version: workflow.workflow_version,
        revision: project?.revision ?? workflow.revision,
        analysis_id: analysisId,
        ...(targetVariant ? { target_variant: targetVariant } : {}),
      });
    },
    onSuccess: (result) => {
      setHistoryOpen(false);
      setViewingPhase(result.phase);
      if (result.created_variant) {
        setSyncedVariantKey(`${session}:${result.variant}`);
        setVariant(result.variant);
        setNotice({
          kind: 'success',
          text: `Creata nuova variante «${result.variant}» dall’analisi ripristinata.`,
        });
      } else {
        setWorkflowCache(result.workflow);
        setNotice({
          kind: 'success',
          text: 'Analisi ripristinata come nuova versione corrente (lo stato precedente resta nello storico).',
        });
      }
      invalidateAll();
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
    },
  });

  const jobMutation = useMutation({
    mutationFn: (kind: 'preview' | 'export') =>
      startMediaJob(kind, session, variant, project?.revision ?? workflow?.revision ?? 0),
    onSuccess: (_data, kind) => {
      setNotice({
        kind: 'info',
        text:
          kind === 'preview'
            ? 'Generazione anteprima avviata…'
            : 'Esportazione MP4 avviata…',
      });
      invalidateAll();
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
      invalidateAll();
    },
  });

  const approveMutation = useMutation({
    mutationFn: () =>
      sendProjectCommand(
        session,
        variant,
        project?.revision ?? workflow?.revision ?? 0,
        'timeline.approve',
        {},
      ),
    onSuccess: () => {
      setNotice({
        kind: 'success',
        text: 'Montaggio confermato. Ora puoi esportare il file MP4.',
      });
      invalidateAll();
    },
    onError: (err: Error) => {
      setNotice({ kind: 'error', text: err.message });
      invalidateAll();
    },
  });

  const handleUploadFiles = async (files: File[]) => {
    if (!session || uploading) return;
    setUploading(true);
    setUploadProgress(0);
    setNotice(null);
    const errors: string[] = [];
    try {
      for (let i = 0; i < files.length; i += 1) {
        const file = files[i];
        setUploadStatus(`Caricamento ${file.name} (${i + 1}/${files.length})…`);
        try {
          await uploadTakeFile(session, file, (pct) => {
            setUploadProgress(pct);
            setUploadStatus(`Caricamento ${file.name}: ${pct}%`);
          });
        } catch (err) {
          errors.push(
            `${file.name}: ${err instanceof Error ? err.message : 'errore'}`,
          );
        }
      }
      if (errors.length) {
        setNotice({ kind: 'error', text: errors.join(' · ') });
        setUploadStatus('Alcuni file non sono stati importati.');
      } else {
        setNotice({
          kind: 'success',
          text:
            files.length === 1
              ? 'Take video importato.'
              : `${files.length} take video importati.`,
        });
        setUploadStatus(null);
      }
      invalidateAll();
    } finally {
      setUploading(false);
      setUploadProgress(null);
    }
  };

  const readyAssetsCount = takes.filter((t) => t.present).length;
  const directorActiveHere = Boolean(
    mcpAccess?.active &&
      mcpAccess.session === session &&
      mcpAccess.variant === variant &&
      mcpAccess.director,
  );

  // Auto-enable full AI Director grant by default on the active unapproved variant
  // (unless explicitly revoked by the user for this session:variant).
  const activeKey = session && variant ? `${session}:${variant}` : '';
  useEffect(() => {
    if (
      !activeKey ||
      !hasValidVariant ||
      !readyAssetsCount ||
      readyAssetsCount > 32 ||
      project?.approved ||
      directorActiveHere ||
      grantDirectorMutation.isPending ||
      userRevokedRef.current.has(activeKey) ||
      autoGrantedRef.current.has(activeKey)
    ) {
      return;
    }
    autoGrantedRef.current.add(activeKey);
    grantDirectorMutation.mutate({ silent: true });
  }, [
    activeKey,
    hasValidVariant,
    readyAssetsCount,
    project?.approved,
    directorActiveHere,
    grantDirectorMutation.isPending,
  ]);
  const canStartDirector = Boolean(
    hasValidVariant &&
      readyAssetsCount >= 1 &&
      readyAssetsCount <= 32 &&
      !project?.approved,
  );
  const directorHint = !hasValidVariant
    ? 'Seleziona una sessione e una variante per avviare AI Director'
    : project?.approved
      ? 'Montaggio già confermato: crea una nuova bozza per modificare con AI Director'
      : readyAssetsCount === 0
        ? 'Carica almeno un take video disponibile'
        : undefined;

  const anyBusy =
    createSessionMutation.isPending ||
    createVariantMutation.isPending ||
    grantDirectorMutation.isPending ||
    revokeDirectorMutation.isPending ||
    briefMutation.isPending ||
    selectMutation.isPending ||
    applyMutation.isPending ||
    jobMutation.isPending ||
    approveMutation.isPending ||
    uploading;

  return (
    <div className="wf-shell">
      <TopBar
        sessions={sessions}
        variants={variants}
        session={session}
        variant={variant}
        activeArea={activeArea}
        onAreaChange={setActiveArea}
        mcpAccess={mcpAccess}
        canStartDirector={canStartDirector}
        directorBusy={
          grantDirectorMutation.isPending || revokeDirectorMutation.isPending
        }
        directorHint={directorHint}
        onSessionChange={handleSessionChange}
        onVariantChange={handleVariantChange}
        onStartDirector={() => grantDirectorMutation.mutate({})}
        onRevokeDirector={() => revokeDirectorMutation.mutate()}
      />

      {activeArea === 'workflow' && workflow ? (
        <PhaseNav
          workflow={workflow}
          viewingPhase={viewingPhase}
          previewQueue={libraryData?.preview_queue ?? null}
          onSelectPhase={setViewingPhase}
          onOpenBrief={() => setBriefOpen(true)}
          onOpenHistory={() => setHistoryOpen(true)}
        />
      ) : null}

      <main className="wf-main">
        {notice ? (
          <div
            className={`wf-banner wf-banner-${notice.kind}`}
            role={notice.kind === 'error' ? 'alert' : 'status'}
          >
            <span className="wf-banner-text">{notice.text}</span>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setNotice(null)}
            >
              Chiudi
            </button>
          </div>
        ) : null}

        {libraryQuery.isError ? (
          <div className="wf-banner wf-banner-error" role="alert">
            <span className="wf-banner-text">
              Impossibile leggere lo stato di Pausio Studio:{' '}
              {libraryQuery.error instanceof Error
                ? libraryQuery.error.message
                : 'errore di connessione'}
            </span>
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={() => void libraryQuery.refetch()}
            >
              Riprova
            </button>
          </div>
        ) : null}

        {activeArea === 'brand' ? (
          <div className="wf-workspace"><BrandKitView /></div>
        ) : activeArea === 'sound' ? (
          <div className="wf-workspace">
            {workflow ? (
              <SoundPanel
                key={workflow.session + '/' + workflow.variant}
                workflow={workflow}
                mode="page"
              />
            ) : session && variant && !workflowQuery.isError ? (
              <div className="wf-empty">
                <span className="wf-spinner" aria-hidden="true" />
                <p>Caricamento identità sonora…</p>
              </div>
            ) : (
              <SoundPanel mode="page" />
            )}
          </div>
        ) : activeArea === 'library' && session ? (
          <LibraryView
            sessions={sessions}
            session={session}
            variant={variant}
            variants={variants}
            takes={takes}
            busy={anyBusy}
            uploading={uploading}
            uploadProgress={uploadProgress}
            uploadStatus={uploadStatus}
            onSelectSession={handleSessionChange}
            onSelectVariant={handleVariantChange}
            onCreateSession={(id, title) =>
              createSessionMutation.mutate({ id, title })
            }
            onCreateVariant={(nextVariant) =>
              createVariantMutation.mutate(nextVariant)
            }
            onUploadFiles={(files) => void handleUploadFiles(Array.from(files))}
            onOpenWorkflow={() => setActiveArea('workflow')}
          />
        ) : libraryQuery.isLoading ? (
          <div className="wf-empty">
            <span className="wf-spinner" aria-hidden="true" />
            <p>Caricamento sessioni locali…</p>
          </div>
        ) : !session || !variant || (libraryData && !variants.includes(variant) && !project) ? (
          <ProjectsEmpty
            sessions={sessions}
            session={session}
            takes={takes}
            variants={variants}
            busy={anyBusy}
            uploadProgress={uploadProgress}
            uploadStatus={uploadStatus}
            error={null}
            onSelectSession={handleSessionChange}
            onSelectVariant={handleVariantChange}
            onCreateSession={(id, title) =>
              createSessionMutation.mutate({ id, title })
            }
            onCreateVariant={(nextVariant) =>
              createVariantMutation.mutate(nextVariant)
            }
            onUploadFiles={(files) => void handleUploadFiles(Array.from(files))}
          />
        ) : workflowQuery.isLoading ? (
          <div className="wf-empty">
            <span className="wf-spinner" aria-hidden="true" />
            <p>Caricamento workflow editoriale…</p>
          </div>
        ) : workflowQuery.isError || !workflow ? (
          <div className="wf-empty">
            <h2>Workflow non disponibile</h2>
            <p>
              {workflowQuery.error instanceof Error
                ? workflowQuery.error.message
                : 'Il backend non ha restituito lo stato workflow v2 per questa variante.'}
            </p>
            <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', justifyContent: 'center' }}>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void workflowQuery.refetch()}
              >
                Riprova
              </button>
              <a
                className="btn btn-outline"
                href={advancedEditorUrl(session, variant)}
              >
                Apri Editor avanzato
              </a>
            </div>
          </div>
        ) : (
          <>
            {workflow.legacy_v1?.present && !legacyDismissed ? (
              <div className="wf-banner wf-banner-info wf-banner-compact" role="note">
                <span className="wf-banner-text">
                  Note v1 ({workflow.legacy_v1.steps.length} passi) conservate in{' '}
                  <a
                    href={advancedEditorUrl(session, variant)}
                    style={{ textDecoration: 'underline', color: 'var(--keep)' }}
                  >
                    Editor avanzato
                  </a>
                  .
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={dismissLegacyBanner}
                  aria-label="Chiudi avviso note v1"
                >
                  Chiudi
                </button>
              </div>
            ) : null}

            <PreviewQueueProvider value={libraryData?.preview_queue ?? null}>
              {viewingPhase === 'content' ? (
              <ContentWorkspace
                workflow={workflow}
                takes={takes}
                selecting={selectMutation.isPending}
                directorActive={directorActiveHere}
                onStartDirector={
                  canStartDirector
                    ? () => grantDirectorMutation.mutate({})
                    : undefined
                }
                onSelectAlternative={(analysisId, alternativeId, reason, alternativeIds) =>
                  selectMutation.mutate({
                    phase: 'content',
                    analysisId,
                    alternativeId,
                    alternativeIds,
                    reason,
                  })
                }
              />
            ) : null}

            {viewingPhase === 'audio' ? (
              <AudioWorkspace
                workflow={workflow}
                takes={takes}
                selecting={selectMutation.isPending}
                onGoToContent={() => setViewingPhase('content')}
                onSelectAlternative={(analysisId, alternativeId, reason, audioChoices) =>
                  selectMutation.mutate({
                    audioChoices,
                    phase: 'audio',
                    analysisId,
                    alternativeId,
                    reason,
                  })
                }
              />
            ) : null}

            {viewingPhase === 'video' ? (
              <VideoWorkspace
                workflow={workflow}
                takes={takes}
                selecting={selectMutation.isPending}
                onGoToAudio={() => setViewingPhase('audio')}
                onSelectAlternative={(analysisId, alternativeId, reason, videoChoices) =>
                  selectMutation.mutate({
                    phase: 'video',
                    analysisId,
                    alternativeId,
                    videoChoices,
                    reason,
                  })
                }
              />
            ) : null}

            {viewingPhase === 'review' ? (
              <ReviewWorkspace
                workflow={workflow}
                takes={takes}
                project={project}
                job={job}
                busy={anyBusy || branchChoicesMutation.isPending}
                onApplyWorkflow={(choice) => applyMutation.mutate(choice)}
                onBranchVideoChoices={() => branchChoicesMutation.mutateAsync()}
                onSelectVariant={handleVariantChange}
                onGeneratePreview={() => jobMutation.mutate('preview')}
                onApproveMontage={() => approveMutation.mutate()}
                onExportVideo={() => jobMutation.mutate('export')}
                onGoToPhase={(phase) => setViewingPhase(phase)}
              />
            ) : null}
            </PreviewQueueProvider>
          </>
        )}
      </main>

      {workflow ? (
        <HistoryDrawer
          open={historyOpen}
          workflow={workflow}
          restoring={restoreMutation.isPending}
          error={
            restoreMutation.error instanceof Error
              ? restoreMutation.error.message
              : null
          }
          onClose={() => {
            restoreMutation.reset();
            setHistoryOpen(false);
          }}
          onRestore={(analysisId, targetVariant) =>
            restoreMutation.mutate({ analysisId, targetVariant })
          }
        />
      ) : null}

      {workflow ? (
        <BriefDrawer
          open={briefOpen}
          brief={workflow.brief}
          saving={briefMutation.isPending}
          error={
            briefMutation.error instanceof Error
              ? briefMutation.error.message
              : null
          }
          onClose={() => {
            briefMutation.reset();
            setBriefOpen(false);
          }}
          onSave={(brief) => briefMutation.mutate(brief)}
        />
      ) : null}
    </div>
  );
}
