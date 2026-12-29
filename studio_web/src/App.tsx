import { GuidedNav, type Destination } from './components/GuidedNav';
import { apiPost } from './api/client';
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
import { PreviewQueueDrawer } from './components/PreviewQueueDrawer';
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

  const [classic, setClassic] = useState(() => {
    try { return localStorage.getItem('pausio:layout') === 'classic'; }
    catch { return false; }
  });
  const [finishing, setFinishing] = useState(false);
  const [tool, setTool] = useState<'sound' | 'cut' | null>(null);
  function go(to: Destination) {
    const finish = to === 'finish' || to === 'sound' || to === 'cut';
    setTool(to === 'sound' || to === 'cut' ? to : null);
    setFinishing(finish);
    setViewingPhase(finish ? 'review' : to);
  }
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
  const [queueOpen, setQueueOpen] = useState(false);
  const [notice, setNotice] = useState<{
    kind: 'info' | 'success' | 'error';
    text: string;
  } | null>(null);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const consent = useRef<HTMLDialogElement>(null);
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
    refetchOnWindowFocus: 'always',
    queryFn: () => fetchLibraryState(session, variant),
    refetchInterval: (query) => {
      const data = query.state.data;
      const queueBusy = Boolean(
        data?.preview_queue?.active ||
          (data?.preview_queue?.queued?.length ?? 0) > 0,
      );
      return data?.job?.status === 'running' || data?.job?.status === 'queued' || queueBusy ? 1200 : false;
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
    refetchOnWindowFocus: 'always',
    queryFn: () => fetchWorkflowState(session, variant),
    enabled: Boolean(session && variant && (variants.includes(variant) || project)),
    retry: 1,
  });

  const workflow = workflowQuery.data ?? null;
  const unsynced = Boolean(project && workflow && workflow.revision !== project.revision);
  useEffect(() => {
    if (unsynced) {
      void queryClient.invalidateQueries({queryKey: ['workflow-state', session, variant]});
      void queryClient.invalidateQueries({queryKey: ['library-state', session, variant]});
    }
  }, [unsynced, session, variant, queryClient]);
  useEffect(() => {
    if (job.status === 'done' || job.status === 'error') {
      void queryClient.invalidateQueries({ queryKey: ['workflow-state', session, variant] });
    }
  }, [session, variant, job.status, queryClient]);
  useEffect(() => {
    setBriefOpen(false);
    setHistoryOpen(false);
    consent.current?.close();
    setTool(null);
  }, [session, variant]);


  useEffect(() => {
    const key = `${session}::${variant}`;
    if (workflow && key !== syncedVariantKey) {
      const resume = !classic && project?.clips.length && (project.approved || !workflow.phases.content.selection);
      go(resume ? project.approved ? 'review' : 'finish' : workflow.active_phase);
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
    onSuccess: async (_data, vars) => {
      if (!classic) {
        try {
          await createVariant(vars.id, 'bozza-1');
          setVariant('bozza-1');
          setNotice({ kind: 'success', text: 'Progetto creato. Importa i video per iniziare.' });
        } catch (error) {
          setVariant('');
          setNotice({ kind: 'error', text: 'Progetto creato. Crea una bozza per continuare. ' + (error instanceof Error ? error.message : '') });
        }
        setSession(vars.id);
        setSyncedVariantKey('');
        setActiveArea('library');
        invalidateAll();
        return;
      }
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
    mutationFn: () => {
      const assets = takes.filter((t) => t.present).map((t) => t.asset_id);
      if (!assets.length) {
        throw new Error('Carica almeno un video disponibile prima di avviare AI Director.');
      }
      if (assets.length > 32) {
        throw new Error('Seleziona fino a 32 video per sessione.');
      }
      return grantFullDirector(session, variant, assets);
    },
    onSuccess: () => {
      setNotice({ kind: 'success', text: 'AI Director autorizzato. Chiedi le proposte nella chat collegata.' });
      invalidateAll();
    },
    onError: (err: Error) => setNotice({ kind: 'error', text: err.message }),
  });

  const revokeDirectorMutation = useMutation({
    mutationFn: () => {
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
    onSuccess: (nextWorkflow, vars) => {
      setWorkflowCache(nextWorkflow);
      go(!classic && vars.phase === 'video' && nextWorkflow.active_phase === 'review' ? 'finish' : nextWorkflow.active_phase);
      setNotice({ kind: 'success', text: 'Scelta salvata. Puoi cambiarla dallo storico.' });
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
    onSuccess: async (result) => {
      setWorkflowCache(result.workflow);
      invalidateAll();
      if (classic) {
        setNotice({kind: 'success', text: 'Montaggio aggiornato.'});
        return;
      }
      try {
        await startMediaJob('preview', result.workflow.session, result.workflow.variant, result.revision);
        setNotice(null);
      } catch (err) {
        setNotice({kind: 'error', text: 'Montaggio salvato. Riprova a generare l’anteprima. ' + (err instanceof Error ? err.message : '')});
      } finally { invalidateAll(); }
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
    onSuccess: () => {
      // The job status and its result belong to the review pane.
      setNotice(null);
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
      mcpAccess.director &&
      (mcpAccess.full_director || mcpAccess.variant === variant),
  );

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

  const edit = useMutation({
    mutationFn: (command: { name: string } | { action: 'undo' | 'redo' }) => {
      if (!project || unsynced) throw new Error('Aggiorna il montaggio prima di procedere.');
      if ('name' in command) return apiPost('/api/library/duplicate-variant', {
        session, source: variant, variant: command.name, history: 'active',
        editorial_notebook: true, brand: true, revision: project.revision,
      });
      return sendProjectCommand(session, variant, project.revision, 'history.' + command.action);
    },
    onSuccess: (_, command) => {
      if ('name' in command) {
        handleVariantChange(command.name);
        setNotice({ kind: 'success', text: 'Copia modificabile creata. L’originale resta invariato.' });
      } else setNotice({kind:'success', text:'Montaggio aggiornato.'});
    },
    onError: (err: Error) => setNotice({kind:'error', text:err.message}),
    onSettled: invalidateAll,
  });

  const anyBusy =
    unsynced || edit.isPending || restoreMutation.isPending || branchChoicesMutation.isPending ||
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
    <div className={classic ? 'wf-shell' : 'wf-shell guided-shell'}>
      <dialog className="director-consent" ref={consent} aria-label="Autorizza AI Director">
        <h2>Autorizza AI Director</h2>
        <p>Consenti alla chat collegata di preparare e leggere le trascrizioni di {readyAssetsCount} video
          del progetto «{session}» e di aggiungere piccoli file multimediali, proporre modifiche e applicarle a tutte le bozze non confermate di questo progetto.
          Le bozze già confermate restano bloccate e la conferma finale resta a te. Puoi revocare l’accesso dalla barra in alto.</p>
        {mcpAccess?.active && <p>Questa autorizzazione sostituisce quella attiva.</p>}
        <form method="dialog">
          <button className="btn btn-ghost">Annulla</button>
          <button className="btn btn-primary" disabled={!canStartDirector || grantDirectorMutation.isPending}
            onClick={() => grantDirectorMutation.mutate()}>Autorizza</button>
        </form>
      </dialog>
      <TopBar
        classic={classic}
        toggle={() => {
          try { localStorage.setItem('pausio:layout', classic ? 'guided' : 'classic'); } catch { /* in-memory only */ }
          setClassic(!classic);
        }}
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
        onStartDirector={() => consent.current?.showModal()}
        onRevokeDirector={() => revokeDirectorMutation.mutate()}
      />

      {activeArea === 'workflow' && workflow ? (
        !classic ? <GuidedNav key={session + '/' + variant}
          project={project} workflow={workflow} phase={viewingPhase} finishing={finishing}
          pending={(libraryData?.preview_queue?.active ? 1 : 0) + (libraryData?.preview_queue?.queued?.length ?? 0) + (job.status === 'running' || job.status === 'queued' ? 1 : 0)}
          recentCount={libraryData?.preview_queue?.recent?.length ?? 0}
          onOpenQueue={() => setQueueOpen(true)}
          busy={anyBusy || job.status === 'running' || job.status === 'queued'} go={go}
          brief={() => setBriefOpen(true)} history={() => setHistoryOpen(true)}
          openSounds={() => setActiveArea('sound')} copy={name => edit.mutate({ name })}
          undo={action => edit.mutate({ action })} /> :
        <PhaseNav
          workflow={workflow}
          viewingPhase={viewingPhase}
          previewQueue={libraryData?.preview_queue ?? null}
          onOpenQueue={() => setQueueOpen(true)}
          onSelectPhase={setViewingPhase}
          onOpenBrief={() => setBriefOpen(true)}
          onOpenHistory={() => setHistoryOpen(true)}
        />
      ) : null}

      <main className="wf-main">
        {!classic && (activeArea === 'brand' || activeArea === 'sound') &&
          <div className="guide-actions">
            <button aria-pressed={activeArea === 'brand'} onClick={() => setActiveArea('brand')}>Identità visiva</button>
            <button aria-pressed={activeArea === 'sound'} onClick={() => setActiveArea('sound')}>Identità sonora</button>
          </div>}
        {unsynced && !workflowQuery.isFetching && !libraryQuery.isFetching &&
          <div className="wf-banner wf-banner-error" role="alert">Il montaggio è cambiato.
            <button className="btn btn-outline btn-sm" onClick={invalidateAll}>Aggiorna</button>
          </div>}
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
          <LibraryView classic={classic}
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
          <ProjectsEmpty classic={classic}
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
              <ContentWorkspace classic={classic}
                workflow={workflow}
                takes={takes}
                selecting={selectMutation.isPending || unsynced || Boolean(project?.approved)}
                directorActive={directorActiveHere}
                onStartDirector={
                  canStartDirector
                    ? () => consent.current?.showModal()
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
              <AudioWorkspace classic={classic}
                workflow={workflow}
                takes={takes}
                selecting={selectMutation.isPending || unsynced || Boolean(project?.approved)}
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
              <VideoWorkspace classic={classic}
                workflow={workflow}
                takes={takes}
                selecting={selectMutation.isPending || unsynced || Boolean(project?.approved)}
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
                key={session + '/' + variant}
                mode={classic ? 'classic' : finishing ? 'finish' : 'delivery'}
                initialTool={tool}
                onToolHandled={() => setTool(null)}
                onGoToDelivery={() => go('review')}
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
          restoring={restoreMutation.isPending || unsynced}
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
          saving={briefMutation.isPending || unsynced}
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

      {workflow ? (
        <PreviewQueueDrawer
          open={queueOpen}
          onClose={() => setQueueOpen(false)}
          session={workflow.session}
          variant={workflow.variant}
          queue={libraryData?.preview_queue ?? null}
          job={job}
          onGoToPhase={(nextPhase) => {
            setActiveArea('workflow');
            go(nextPhase);
          }}
        />
      ) : null}
    </div>
  );
}
