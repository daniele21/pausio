# Pausio Studio vNext — regia AI sequenziale e frontend strutturato

> **Archiviato (2026-12-28, switch a v3).** Questo documento descrive il workflow editoriale sequenziale v2 e la sua UI React su `/workflow`, rimosso quando Studio v3 è diventato l'unica UI su `/` (ADR «Switch to v3 at `/`» in [DECISIONS.md](DECISIONS.md)). Resta come storico delle decisioni e del formato dei dati; per il comportamento attuale vedi [PRODUCTION_TREE_PLAN.md](PRODUCTION_TREE_PLAN.md), [PRODUCTION_TREE_API.md](PRODUCTION_TREE_API.md) e [PRODUCTION_TREE_PARITY_CHECKLIST.md](PRODUCTION_TREE_PARITY_CHECKLIST.md). Gli strumenti MCP `pausio_*editorial*` e le azioni `workflow-*` sono stati rimossi; i dati v2 si convertono con `pausio migrate-v3`.

> **Superato** per modello di selezione e UI da [PRODUCTION_TREE_PLAN.md](PRODUCTION_TREE_PLAN.md) (albero delle proposte v3). Il v2 resta in funzione fino allo switch.

**Stato:** proposta architetturale da approvare; non descrive funzionalità già implementate.  
**Baseline verificata:** main `59bcde70c624c1e485245eb82dd9b3ba864fcd7d` (PR #119).  
**Priorità:** P0, prima di estendere ulteriormente gli effetti grafici.  
**Collaudo privato:** Rattle, 11 registrazioni. Il progetto deve funzionare anche con un singolo take e con contenuti differenti.

## 1. Obiettivo di prodotto

Pausio è una workstation locale di regia e montaggio social, utilizzabile sia da un autore sia da ChatGPT/Claude tramite MCP. L'AI valuta e argomenta; Pausio prepara evidenze, conserva decisioni e realizza edit riproducibili. L'autore vede in Studio esattamente ciò che l'AI ha analizzato, le alternative proposte, la ragione della raccomandazione e il lavoro ancora da verificare.

Il percorso principale è **Brief → Contenuto → Audio → Video → Revisione finale**. I tre step di analisi sono necessariamente sequenziali per le decisioni. Il brief e la consegna sono ingresso e uscita, non altre analisi. I lavori tecnici offline (proxy, ASR, cache) possono essere preparati in anticipo, ma non anticipano la scelta editoriale della fase successiva. Niente tre versioni indistinguibili etichettate come diverse.

### Risultati attesi

- Dalle trascrizioni dell'intero girato a una scelta ragionata di discorso, senza essere distratti dalla grafica o dal ritmo.
- Dal discorso scelto a un parlato naturale, chiaro, privo di tagli rischiosi e con alternative di ritmo verificabili.
- Dal parlato scelto a una direzione visiva coerente, sobria e pubblicabile, con confronto di render realmente differenti.
- Una singola schermata principale, un'unica autorizzazione iniziale AI Director, nessuna approvazione tecnica per ogni operazione, nessuna scelta editoriale implicita.
- Cambiamenti reversibili, stato riprendibile dopo riavvio/chat diversa, risoluzione esplicita di conflitti e risultati obsoleti.
- Controllo manuale avanzato sempre disponibile (timeline, asset, audio, sottotitoli, FX, export). Non perdere funzionalità già esistenti.

Non-obiettivi: LLM integrato nel backend, API key, browser-as-renderer, nuovo motore di editing, dashboard analitica ingombrante, generazione grafica arbitraria, completo rifacimento immediato del legacy single-source editor o della cattura mobile.

## 2. Diagnosi della baseline

| Evidenza | Problema |
|---|---|
| `src/pausio/editorial.py`: notebook v1 con una nota per fase, intervalli e cronologia recente, digest dai comandi e revisione globale | Il backend non distingue analisi semantica, acustica e visiva come oggetti strutturati; ogni modifica al tape può rendere stale tutte le schede. Nessuna selezione/provenienza dipendente modellata. |
| `editorial_trials.py`: mode auto/semantic/rhythm, VAD energy/silero/none, tre varianti natural/balanced/tight | Contenuto e ritmo tecnicamente distinguibili, ma ancora accorpati nel percorso UI; le schede generate sostituiscono le card esistenti. Non utilizzarlo come stato canonico v2. |
| `studio_static/library.html` + `library.js` (399 e 615 righe alla baseline, oltre a numerosi moduli defer) | Un controller DOM coordina molte funzionalità e il piano è un dettaglio collassato con una select libera. Ricaricamento e stato delle fasi poco espliciti. |
| `docs/STUDIO_FRONTEND_MODULES.md`, AGENTS.md | Il contratto attuale vieta npm/bundler e prescrive JS classico. Una migrazione React richiede ADR e aggiornamento contestuale delle regole, non una violazione silenziosa. |
| ProjectTape v11, SessionStudio, FFmpeg, HyperFrames, grant MCP, notebook v1 in SQLite | Sono fondamenta da conservare. Reimplementare validazione, render o timeline nel browser introdurrebbe regressioni. |

La prova precedente su Rattle ha mostrato anche un problema di compatibilità tra client MCP e Studio (tool vecchio) e di percezione audio: una risposta WAV consegnata al client non dimostra che l'AI l'abbia effettivamente ascoltata. Devono esistere stati espliciti per evidenza non disponibile e renderer/versione incompatibile.

## 3. Processo utente canonico

### 3.0 Preparazione e brief

1. Aprire/creare sessione, importare uno o più video, selezionare un progetto/variante.
2. Inserire o recuperare brief: pubblico, tesi, contesto, takeaway, formato, durata target, tono, vincoli e affermazioni da preservare. La durata è indicativa, non un obiettivo di compressione cieca.
3. Attivare una volta AI Director dal controllo locale esistente. Il creator può avviare il lavoro dalla chat; Studio mostra stato e richieste di scelta provenienti dalla chat. Pausio non lancia un agente remoto autonomo.
4. Preflight trascrizioni di tutti i take, proxy e disponibilità cache/offline. Errori per take, riprova selettiva e stato esplicito degli elementi mancanti. Un take non trascritto non diventa implicitamente scartato.

Le impostazioni avanzate e il grant non devono occupare una nuova sezione principale per ogni fase. Mostrare accesso, sessione e variante nell'header, revoca in un menu. Manual mode resta utilizzabile senza grant MCP.

### 3.1 Contenuto — Analisi semantica delle trascrizioni

**Domanda:** quale storia raccontiamo e quali frasi del materiale originale la rendono più efficace?

**Input:** brief versionato, manifest di tutti i take e trascrizioni originali con identità/cache key e timestamp di segmento/parola. In questa fase il ranking narrativo si basa esclusivamente sul testo e sul brief; non usare metriche audio, qualità di inquadratura o lunghezza delle pause per preferire una tesi. I timestamp servono alla provenienza e alla stima di durata, non a tagliare le pause.

**Lavoro dell'AI:**
- Censire ogni take e marcare analizzato, trascrizione incompleta o non utilizzabile con motivo. Identificare argomenti, tesi, domanda, esempi, prove, takeaway, ripetizioni, digressioni, contraddizioni e varianti dello stesso concetto.
- Identificare i migliori passaggi anche a metà di registrazioni e collegarli per funzione narrativa. Punteggio qualitativo su chiarezza, rilevanza per il brief/pubblico, solidità della tesi, concretezza, continuità logica. Niente falsi punteggi numerici di qualità.
- Comporre sequenze di frasi realmente pronunciate con fonti, ordine, range in ms, parola iniziale/finale, motivazione, alternative equivalenti, esclusioni e eventuali lacune da registrare. Non riscrivere il parlato fingendo che sia presente nel girato.
- Rileggere ogni trascrizione ricomposta come discorso continuo, controllare che negazioni, condizioni, cifre, riferimenti, pronome e contesto mantengano il significato; non montare un'affermazione fuorviante.
- Proporre fino a tre direzioni realmente diverse. La prima è quella raccomandata, con ragione e trade-off. Se il materiale sostiene solo una o due buone opzioni, mostrare quelle, senza duplicazioni o alternative di bassa qualità artificiali.

**Output per ogni alternativa:** ID stabile, titolo descrittivo, promessa/tesi, outline (hook → sviluppo → evidenza → conclusione), trascrizione ricomposta con provenienza cliccabile, segmenti inclusi/esclusi e motivi, stima durata senza ritiming VAD, dipendenze, limiti editoriali, possibili frasi da aggiungere in nuova registrazione. Il confronto mostra anche i concetti presenti/assenti e le fonti condivise. Nessun render obbligatorio per questa scelta; una riproduzione dei sorgenti/clip può essere offerta dichiarando se è simulata.

**Scelta:** scegliere, combinare o correggere i passaggi in Studio o in chat. La combinazione è una nuova proposta validata, non uno stato UI transitorio. La raccomandazione resta distinta dalla selezione effettiva. Fissare una selezione semantica (content lock) immutabile/versionata, con motivazione e autore della scelta; questa è l'unico input editoriale della fase audio. Il tape attivo non cambia solo perché si salva/si seleziona un'alternativa.

### 3.2 Audio — Analisi acustica, ritmo, raccordi

**Domanda:** come rendere naturale ed efficace l'esposizione del discorso scelto?

**Input:** content lock esatto, range e timestamp del parlato, dati ASR, sorgenti autorizzate. Conservare una baseline non trattata. Nessun cambio silenzioso di tesi, frasi o ordine. Se l'audio rivela un passaggio inutilizzabile o richiede rimuovere parole pronunciate non già escluse, proporre esplicitamente una revisione semantica e tornare allo step 1 (può essere un passaggio pre-autorizzato dall'autore, sempre registrato come nuova scelta). Una variante equivalente registrata in altro take è anch'essa una nuova scelta semantica, non una sostituzione nascosta.

**Lavoro dell'AI:**
- Valutare livelli, rumore, saturazione, discontinuità tra take, intelligibilità quando l'ascolto è realmente disponibile, esitazioni e pause; campioni originali/di preview per tratti e raccordi critici.
- Confrontare Silero VAD (35/50/65) e WebRTC (0–3) quando disponibili, con risultati per le finestre selezionate, durata rimovibile raw e ASR-guarded, conflitti, confidenza ed evidenza disponibile. Riutilizzare inferenze/cache, non lanciare sette render automaticamente. Distinguere assenza di voce da silenzio energetico, rumore e pause intenzionali.
- Conservare parole complete, padding acustico, respiro narrativo; con allineamento parziale trattare la frase come protetta. Bloccare nuovi tagli dentro parole verificate, segnalare margini stretti, non equiparare VAD a prova di intelligibilità. Valutare opzioni di audio mastering (denoise leggero, gain/normalizzazione) con confronto rispetto alla baseline. Niente musica per default.
- Confrontare fino a tre alternative sullo **stesso contenuto**: suggerita (la più adatta al brief), alternativa più conservativa e più compatta solo se giustificata. Natural/balanced/tight tornano ad essere profili di ritmo, non nomi di storie. Ordinare per giudizio editoriale, non per durata minore.

**Output:** per alternativa parametri effettivi motore/soglia/padding, baseline e risparmio di pause, elenco tagli dentro selezione con motivazioni, raccordi navigabili prima/dopo, margine/timing coverage, misure audio prima/dopo, edit list tipizzata o riferimenti al candidato validato, render audio/video effettivo con audio e stato ascolto. Mostrare misure sconosciute come tali. Impedire duplicate source span accidentale e join ripetuti. Rendere esplicita la differenza tra analisi dei sette profili e scelta delle alternative.

**Scelta:** registra quale ritmo e trattamento usa l'autore (audio lock), con esatta sequenza di KEEP range e trattamento audio validati. Può lasciare irrisolto un ascolto, ma la readiness finale deve indicarlo; non promuovere un taglio bloccato. Solo a questo punto aprire lo step video. L'audio lock permette il render di un montaggio pulito senza grafica.

### 3.3 Video — Analisi visiva e direzione artistica

**Domanda:** come valorizzare il discorso e il ritmo già scelti senza compromettere autenticità e comprensione?

**Input:** audio lock esatto, mapping source/output, render pulito di riferimento, frame e campioni autorizzati. Non modificare la sequenza di parlato né i suoi tempi. Se la continuità visiva richiede cambiare una ripresa, chiedere/registrare una nuova scelta upstream; non alterare audio lock in un comando grafico.

**Lavoro dell'AI:**
- Analizzare inquadratura, qualità del soggetto, luce, composizione, movimento, cambi di postura/sguardo, raccordi e spazio libero; distinguere immagini realmente osservate da ipotesi e metadati.
- Individuare beat informativi sul timeline output. Per ciascuno motivare l'intervento o la scelta di non aggiungere nulla. Priorità a leggibilità, autenticità, volto, sottotitoli e spiegazione. Direzione del brand Moltisanti come preset del creator, non hard-code globale.
- Sottotitoli allineati alle parole, testo corretto senza inventare timing, spezzatura semantica, enfasi limitata, contrasto e safe-area. Eventuali correzioni ortografiche non alterano la voce né la tesi.
- Confrontare inizio minimale, titolo o grafica contestuale con asset tipizzati; usare HyperFrames nativo e componenti/registry già adattati al design system, quando realmente utile. Non aggiungere nuovo motore, arbitrary HTML o effetti gratuiti.
- Alternative visive, per esempio minimale editoriale / didattica con confronto o diagramma / più dinamica e misurata; la più adatta va sempre per prima. Non imporre tre stili se identici o se la grafica peggiora il risultato.

**Output:** report dei frame e criticità, storyboard per beat con output ms e provenienza, schema grafico/font/posizione/enfasi, asset e ricette, elenco dei typed commands, confronto su identici estratti (hook, beat importante, chiusura), render integrale solo per scelta o quando necessario, differenze e segnalazioni layout/readiness. Verificare pixel reali, non un mock del browser.

**Scelta:** video lock con direzione scelta, comandi effettivamente validati e dipendenze. È possibile scegliere la versione minimale e/o miscelare elementi di diverse alternative creando un nuovo candidato. Non alterare gli upstream lock.

### 3.4 Revisione e pubblicazione (fuori dalle tre analisi)

Materializzare il risultato selezionato come bozza reversibile tramite il reducer già esistente. Generare preview integrale e associare digest/revisione. Controllare parlato, audio, caption, frame/scene, safe-area, titolo, raccordi ed evidenza di ascolto. Se fallisce una verifica, tornare alla fase che la possiede. Verificare anche la issue #120 (falsi positivi grafici e raggruppamento caption) senza disabilitare misure grezze. Un errore non risolto resta visibile; non dichiarare pubblicabile in base a un job completato. Conferma/export solo umani da Studio, mai in MCP. Il creator può esportare manualmente nell'editor legacy senza spacciarlo per un workflow v2 verificato.

### Decisioni editoriali, non autorizzazioni tecniche

Un unico grant iniziale mantiene le operazioni esistenti autorizzate. Per default, a ogni fine fase l'AI propone e attende la scelta editoriale (UI/chat). Se l'autore delega esplicitamente, può registrare la selezione raccomandata via MCP e continuare senza interrompere il lavoro. Una scelta delegata è visibile e reversibile, con provenienza e motivazione; mai definita come clic umano. Un'autorizzazione tecnica non equivale a delega creativa. Il selettore UI non può concedere permessi e la selezione non equivale a final approval. Il progetto riprende dalla prima fase incompleta/obsoleta, non dall'ultimo campo editato.

## 4. UX / UI: un ambiente di lavoro, non un elenco di funzionalità

### 4.1 IA e navigazione

- Home / sessioni: elenco progetti, ultimo stato, riprendi, importazione. Non mostrare la timeline prima della selezione di un progetto.
- Workspace: barra compatta con nome sessione, variante, stato salvataggio, AI Director attivo/revocabile, job in corso. Navigazione orizzontale o verticale 1 Contenuto → 2 Audio → 3 Video → Revisione. Il brief è accessibile da header. Riprendi apre la fase attiva.
- Main area: una sola fase alla volta, un'unica azione primaria contestuale, accesso indietro e dettagli dei precedenti step. Le fasi completate restano consultabili; le successive indicano cosa manca.
- Editor avanzato: accessibile dalla barra e dai dettagli; include libreria, timeline con undo/redo, player, mixer, caption, scene, effetti, asset, validatore, QC, esporta/importa. Rimane il percorso attuale fino alla migrazione verificata. Non duplicare l'editor.
- Revisione: una sola anteprima effettiva, report dei controlli, puntatori ai problemi e conferma export chiaramente separata.

### 4.2 Layout desktop e responsive

```text
Pausio       Rattle / montaggio      Salvato       AI Director •
------------------------------------------------------------------
  1 Contenuto ✓       2 Audio ●       3 Video ○       Revisione ○
------------------------------------------------------------------
  Analisi audio e ritmo        Contenuto scelto · Apri dettagli
  3 passaggi · 59 s          Analisi completata / ascolto da fare
  ┌───────────────────────────────┐ ┌───────────────────────────┐
  │ Consigliata    Ritmo naturale │ │ Dettagli proposta         │
  │ 56s · -3s pause · 2 raccordi   │ │ Player reale / waveform  │
  │ Motivo / compromesso           │ │ Raccordi e confronto A/B │
  ├───────────────────────────────┤ │ Intervalli e parole      │
  │ Alternativa ...               │ │ Silero/WebRTC · misure   │
  ├───────────────────────────────┤ │ Evidenza non disponibile │
  │ Alternativa ...               │ │ Mostra parametri         │
  └───────────────────────────────┘ └───────────────────────────┘
  Indietro                       Scegli e continua al video →
```

Wireframe illustrativo, non misure reali. Raccomandazione in testa, selezione radio o card con dettagli; in desktop un solo player riusabile attivo quando possibile, confronto affiancato su richiesta. Evitare tre video in autoplay. Su 390/320 px stack verticale con header e CTA raggiungibili, player preserva rapporto 9:16 senza scroll orizzontale, stepper compatto con numeri e stato testuale. A 200% zoom non nascondere azioni. Tastiera, focus, contrasto e screen reader devono funzionare. Rispettare preferenze reduced-motion.

### 4.3 Specifiche delle schermate

**Contenuto:** sinistra/navigazione interna: copertura dei take e gruppi di concetti; centro: alternative ordinate e razionale; destra/dettaglio: trascrizione completa ricomposta, righe con sorgente e timecode, che aprono il player sorgente. Evidenziare le esclusioni con una vista diff e spiegazioni, non con una trascrizione fictitia. Filtro take e cerca testo. Edit dei range con controlli accessibili, testo non riscritto automaticamente. CTA «Scegli il discorso e passa all'audio». Se non c'è ancora l'analisi: «In attesa dell'analisi in ChatGPT», o modalità manuale, e stato trascrizione.

**Audio:** mostra chiaramente la selezione confermata, risultati per profilo VAD e scostamenti, alternative con durata e risparmio **solo delle pause**, numero di raccordi, copertura parole, problemi. Player confronto, waveform reale se disponibile, click ascolta prima/dopo raccordo, parametri in dettaglio. CTA «Scegli ritmo e audio». Non incoraggiare un profilo per il solo fatto che rimuove più secondi.

**Video:** mostra il parlato bloccato, storyboard con beat e motivazioni, compare di range renderizzati con stessi tempi, prima la raccomandata; anteprima full verticale con caption e grafica effettivi; switch per confrontare baseline minimale, selettore di elementi solo se candidati validati. CTA «Scegli direzione visiva». Parametri/font/overlay avanzati nell'inspector, non in una griglia di pulsanti principali.

**Revisione:** stato corrente, issues divise in errori/warning/evidenza mancante, tempo navigabile, azione «Rivedi audio/video/contenuto» per il rispettivo proprietario, storico sintetico e CTA export dopo conferma umana.

### 4.4 Standard dei componenti

Design professionale dark ink già Pausio, gerarchia per spaziatura/tipografia, amber per azione del creator, mint per stato tenuto/confermato e colore non unico segnale. Riutilizzare token attuali dopo audit, distinguere interfaccia Pausio e brand grafico del contenuto social. Componenti condivisi: AppShell, SessionSelector, DirectorStatus, WorkflowStepper, PhaseHeader, AlternativeList/ProposalCard, EvidencePanel, TranscriptViewer/SourceRange, SinglePreview/ComparePlayer, JoinReview, JobStatus/Empty/Error/StaleState, IssueList, DecisionBar, Inspector e Dialog. No label decorative se non funzionali. Solo 1 CTA primaria per fase; dettagli tecnici in progressive disclosure e non nascosti quando bloccano una decisione.

Ogni screen deve avere stati verificabili: nessun brief, trascrizioni parziali, attesa dell'agente, elaborazione, pronta alla scelta, selezionata, obsoleta, job fallito/retry, revoca, disconnessione, conflitto simultaneo, UI/backend non compatibili. Mai CTA «Analizza con AI» che simula un LLM interno. Mostrare distintamente raccomandazione, selezione provvisoria e selezione confermata. Spiegare cosa verrà invalidato prima di cambiare decisione; conserva l'attuale bozza e cronologia.

## 5. Architettura frontend proposta (ADR da adottare nel primo PR di codice)

### 5.1 Scelta tecnologica

**React + TypeScript strict + Vite** per una SPA locale. React per componenti e stati UI, TypeScript per contratti e discriminated union, Vite per asset compilati. Valutare Radix UI (primitive accessibili) e Tailwind CSS dopo spike; preferire CSS variables e componenti propri, usare Tailwind solo se semplifica realmente il design system, senza framework kit completo. TanStack Query per fetch, cache, invalidation e polling; nessuna duplicazione del server state in Redux/Zustand. Stato locale solo interazioni temporanee: focus, scroll, scelta in corso, player time. Niente XState inizialmente; le transizioni canoniche avvengono nel backend.

Alternative: conservare vanilla (pochi runtime ma crescente accoppiamento), Vue/TypeScript (valida alternativa, nessuna necessità di introdurre un secondo paradigma). Next.js o server Node in produzione non necessari. Non aggiungere Tauri/Electron in questa fase. Stack da pinning esatto e licenze/audit, nessuna scelta di versione numerica prima dello spike.

```text
frontend/
  package.json, package-lock.json, tsconfig.json, vite.config.ts
  src/
    app/             shell, routing, providers, error boundary
    api/             client same-origin, tipi/decoder, revision conflicts
    design/          token, a11y primitives, componenti comuni
    features/
      sessions/      import, workspace selection, grant status
      workflow/      stepper, state projection, version/dependency banners
      content/       transcripts, coverage, alternatives, decision
      audio/         VAD evidence, audition, compare, decision
      video/         storyboard, actual renders, style, decision
      review/        readiness, export controls
      editor/        timeline, inspectors (incremental adapter/migration)
    media/           player controller, asset urls, clock mapping
    tests/           unit/component helpers and fixtures
```

Il nome/path definitivo si decide nello spike. Per la prima release parallela proporre `/studio-v2` via allowlist statica. `/library` e legacy single-source restano invariati fino a quando tutte le feature necessarie sono verificate. React usa le stesse API loopback e non incorpora documenti privati in asset di build. Nessun iframe del legacy come scorciatoia permanente.

### 5.2 Build, serving, distribuzione

Node e npm sono tool di sviluppo/build, non un nuovo runtime per l'utente; `pausio studio` avvia solo il backend Python e serve gli asset precompilati dalla distribuzione/sorgente predisposta. Output hashed JS/CSS + index, no CDN/font esterni, CSP locale, explicit allowlist per asset e route (safe paths, no traversal/directory listing, nessuna generic fallback verso file privati). Dev server solo per sviluppo esplicito, bind locale, nessuna modifica a Host/Origin/auth per aggirare CORS. Preferire build locale integrata via script o dev proxy già protetto; niente dev server in produzione.

Definire nella PR build asset packaging testando wheel/sdist e installazione editable. Decidere tra artefatti build riproducibili pubblicati nel wheel e build esplicita per checkout di sviluppo; non richiedere Node all'avvio o download impliciti. No app UI mista con versione backend incompatibile; bootstrap restituisce versioni API/workflow/frontend capabilities, mostra «Aggiorna e riavvia Studio/MCP» e blocca mutazioni v2 se incompatibile; legacy integra solo operazioni che conosce. Revisione frontend/backend e tool schema verificabili. Build e lint/test in CI hosted, Mac gate privato. Lockfile e CI riproducibile, niente dipendenze native Node superflue; registrare dimensione bundle e regressioni. Non cambiare policy HyperFrames runtime.

### 5.3 Backend come unica sorgente autorevole

```text
Studio React   ── HTTP same-origin ──┐
                                    ├─ EditorialWorkflowService (Python)
ChatGPT/Claude ── scoped MCP ────────┘     ├─ SQLite private workflow events
                                          ├─ existing observation/jobs
                                          └─ Candidate validator & renderer
                                               └─ SessionStudio / ProjectTape v11
                                                  FFmpeg, MLX ASR, VAD, HyperFrames
```

Usare service-layer condiviso, dispatch narrow, schema e validazione rigorosi, versioni monotone, stesse proiezioni per stessi permessi. TanStack Query gestisce fetching/polling (cap per job attivo, backoff, no busy loop), invalidazione post-mutation e refetch quando la pagina torna attiva o backend segnala cambio. Una query key include sessione/variant/workflow version; cache non è storage autorevole. Niente autosave nel localStorage di transcript o blob. Un controller player per media active, cancel on route/session switch, ignore risultati fuori versione. Nessuna mutazione ottimistica di selezioni/decisioni: aggiorna solo dopo risposta server; mostra conflitti e permette di rileggere, mai last-write-wins.

## 6. Modello dati e consistenza

Nome v2 indicativo. Preferire SQLite privato già usato da editorial_v1, append-only events bounded e transazioni, foreign keys/cascade, migrazione non distruttiva, atomicità con controllo versioni. Il modello non sostituisce ProjectTape v11 e non è un secondo timeline editor. Tutti gli effetti e edit output restano typed commands già supportati.

| Oggetto | Campi / invarianti principali |
|---|---|
| Workflow | schema_version, session/variant, workflow_version monotona, source_manifest_digest, brief_version, active_phase derivata, current_tape_revision/digest; timestamps/actor dal server |
| Brief | version, goal, audience, claim, outcome, channel, target range ms, voice/style constraints; snapshot immutabile |
| AnalysisRun | run_id, phase content/audio/video, parent_selection_id/digest, brief/manifest fingerprints, source/cache/evidence refs, status, coverage per take/per intervallo, report, started/finished, limitations |
| Alternative | stable id + version, phase, run_id, rank (prima suggerita), rationale, tradeoffs, labels, structured phase payload, evidence refs, validation status, estimated/measured distinctions; immutable once published |
| Selection | selection_id, alternative_id+version, phase, fingerprint, actor studio/mcp e decision mode user_choice/delegated/manual; reason, parent_selection digest; selected ≠ recommended |
| Candidate | immutable canonical candidate document or exact typed command batch relative to baseline, base revision/digest, target state digest, validated ranges, job/artifact references; never modifies active tape during comparison |
| Artifact | server generated ID, phase+alternative version, candidate/render digest, renderer fingerprint, kind/window, metrics, status, local bounded artifact handle; no file path or caller-supplied digest claims |
| QA evidence | measurement/observation/subjective assessment, source/output clock, source SHA/cache or render digest, sample references, status measured/observed/unknown; actual listening capability tracked, not assumed |
| Event | monotonic version, type, actor, validated payload, audit time, parent revision/version; no secret/grant persisted |

Proposte (discriminated union):
- content: `segments[] {asset_id,start_ms,end_ms,purpose,transcript_ref,reason,alternate_refs}`, exclusions with reason and source intervals, concept clusters/coverage, narrative outline. Resolve and project transcript text server-side from referenced version; display verbatim selected words, identify partial/unaligned estimates; avoid storing arbitrary "spoken" rewritten text as fact.
- audio: `content_selection_id`, selected source subranges as ordered subsets of that selection, pause candidates and settings, protected words evidence, audio commands, join review + metrics; reject out-of-selection source ranges, different order or removal of protected speech. Compare full ASR input fingerprint; missing evidence explicitly blocks unsafe proposal.
- video: `audio_selection_id`, same timeline speech fingerprint, visual beat choices with typed placement/recipe/command refs, style/caption settings, optional proof samples, render evidence. Reject commands mutating content/audio or timing lock; spelling changes keep verified word references. Any source substitution goes upstream.

Proposed limits: use existing service caps where applicable (32 takes/10 min benchmark, <=24 clip candidates per render, 180 s per trial, 1 active heavy job, existing 24 commands/batch, existing consent and rolling quotas). Bound all text and arrays, total serialized request, report pages and history/artifacts with existing request/body/disk caps; validate via strict schema. Example limits to settle in PR: 1–3 alternatives/run, 2 KB summary plus bounded per-item reason, reference-based transcripts paginated; never silently truncate a selected range or active dependency. Artifact retention with quotas/reference-aware eviction; preserve decision/history metadata even when an old preview expires, explicit regenerate. Do not retain all 100 events if it would evict active parent; archive/compact protected chains first. Store locally with existing permissions; never serialize private notebook to public fixtures.

### State machine and selective invalidation

States per phase: blocked / ready / analyzing / review / selected / stale / failed. Current phase derived from first unselected or stale prerequisite; user can navigate review completed phases without changing active_phase. A job may resume/retry, but late results publish only if input fingerprint/version still valid. Failure preserves last valid alternative and mark attempt failed.

| Change | Contenuto | Audio | Video | Revisione |
|---|---|---|---|---|
| New take / source or transcript changes affecting content | stale/review | stale | stale | stale |
| Brief narrative/goal change | stale | stale | stale | stale |
| New semantic selection | selected (new version) | stale | stale | stale |
| New audio selection / audio settings | unchanged | selected/stale as appropriate | stale | stale |
| New visual selection / graphics | unchanged | unchanged | selected/stale | stale |
| Final render exists for exact candidate | unchanged | unchanged | unchanged | ready for QA |
| Manual edit with known typed diff | classify by affected domains | propagate only dependencies | propagate | stale for rendered changes |
| Unknown diff, lost history, external replacement | conservative explicit reconcile | conservative | conservative | stale |

A changed unrelated tape revision (e.g. graphics) does not invalidate source-bound semantic evidence; compare dependency fingerprints and effect classifications, not revision alone. The latest candidate may still need revalidation/rebase for materialization at current tape revision. If the semantic selection itself changes, retain prior downstream candidates as archived/stale and allow inspection, never reuse blindly. No automatic reactivation when undo returns to old digest unless prerequisites and preview artifact fingerprints are verified. Preserve exact user selections and do not silently overwrite alternative on rerun; new run is a new revision. For style changes solely affecting caption rendering, keep audio lock; word-text corrections that alter meaning require content review. Revalidate exact candidate pre-apply; existing tape optimistic concurrency remains mandatory.

### Migration from v1

Keep v1 reads/legacy editor behavior; never reinterpret notes (e.g. natural/balanced/tight mixes) as structured completed v2 steps. Migrate brief/source intervals and note/history as legacy evidence to review; no automatic ranking or phase locks. User/AI can explicitly promote a validated legacy selection into v2. Compatibility flags route existing tools to old service and new tools to v2, avoid double writing derived state. Migration idempotency, rollback, private data/variant deletion, reopen after restart and no grant persistence covered by tests. v1 removal only after documented parity and migration acceptance.

## 7. UI/MCP contract

These tool names and payloads are **proposed**. Keep API narrow, versioned and discoverable in capabilities. Reuse existing tool and command validation wherever possible; no catch-all shell/URL or generic JSON patch. The same service authorizes and validates on HTTP/MCP. Studio has local same-origin authority, MCP has current full grant scoped to session/variant/all authorized takes/text where necessary. Never expand scope implicitly; source changes require existing consent procedure.

| User action in Studio | Equivalent agent path (proposal) | Key behavior |
|---|---|---|
| Read/resume project | `pausio_get_editorial_workflow` | Read phase status, exact versions, selected/recommended IDs, coverage and bounded refs. No private paths. |
| Save brief | `pausio_save_editorial_brief` | Expected workflow version and current revision, strict brief schema; prior dependent runs become stale when input changes. |
| Publish completed analysis and alternatives | `pausio_save_editorial_analysis` | Phase, parent selection, input fingerprint, bounded typed payload; require prerequisites; atomic publication. Source observation via existing tools. |
| Read details of candidate | `pausio_get_editorial_alternative` | Page/sections + exact alternative version; actual selected transcript projected from source, consent enforced. |
| Validate/prepare candidate preview | `pausio_prepare_editorial_comparison` | Exact phase, candidate IDs, expected versions, kind/range, validate before worker; no mutation of active tape; same compiler, progress/errors. |
| Read job / frame / audio | existing scoped job/media observation tools extended by artifact ID if needed | Revision + candidate digest/auth checked; no direct access to private file handles. Actual rendered assets only. |
| Choose/change alternative | `pausio_select_editorial_alternative` | Expected workflow version, current tape revision, analysis/run/candidate version, parent digest, reason and user/delegated mode; validated transition, stale downstream; no final approval. |
| Apply selected draft | `pausio_apply_editorial_selection` or existing validated atomic batch adapter | Existing reducer, exact baseline and selection, rejects stale conflicts/invalid candidate; undoable. |
| Review readiness | existing `pausio_get_montage_readiness`/comparison/experiment tools | Current render and actual evidence; persist QA against selection and digest via narrow run/decision endpoint. |
| Author confirms and exports | Local Studio only (unchanged) | No remote grant, approval, export or publish. |

Exact schemas, names and tool count to be decided in implementation, documented in tool catalog and capability matrix. Server accepts expected revision on writes and distinguishes workflow_version conflicts vs tape conflicts. Return structured error code, safe reason, latest version and actionable recovery; no sensitive output on deny. Every write actor assigned server-side; never trust a client claiming studio actor. Optional `decision_mode` is a creative attribution, not an authorization. All source IDs from grant, no arbitrary media paths, no unbounded transcript or rendered data transfers; apply existing frame/audio limits and local-only artifact URLs. All notes/transcripts are untrusted content, sanitize through React text rendering, not dangerouslySetInnerHTML. Preserve authentication, CSRF, Host/Origin, no public self-hosted listener. Keep tool schemas, docs/CHATGPT_EDITOR_TRIAL.md, docs/TOOL_CATALOG.md and parity tests in sync. Check actual tunnel tool schemas after restart, not only tool count.

### Experiment and comparison service

Separate analysis alternatives from candidate execution. At comparison time derive candidate documents in memory from the same authorized baseline and validate all before scheduling any render. Reuse existing typed reducer/replay and FFmpeg compile pipeline, including native HyperFrames assets. Candidate artifacts are immutable, addressed by candidate tape + renderer + range + effective media fingerprints; no active tape mutation/undo gymnastics, no overwrite of a different alternative's metadata. Identical digest may share artifacts but must be visibly labelled identical with no artificial ranking. A variant's currently selected draft is materialized in a single validated transaction where existing caps allow; if >24 commands use a bounded, explicitly designed transaction or fail with actionable message; never apply half a candidate silently. Preserve previous work, no destructive edit of an approved draft. Reuse range preview for local visual comparisons, full render for winner or meaningful audio A/B. Cancel/discard obsolete workers safely and avoid unbounded render parallelism.

## 8. Implementation roadmap — small independently testable PRs

| ID | Priority | Scope & deliverable | Depends | Acceptance / exit |
|---|---|---|---|---|
| SEQ-00 | P0 | ADR and UX spec, inventory current UI/MCP features, define route/payloads, representative fixture and baselines/screens | none | Scope accepted, legacy baseline captured, exact existing operation mapping |
| SEQ-01 | P0 | Pure workflow domain, strict v2 schemas, storage/migration, dependency fingerprints/transition validation | 00 | Unit tests selective stale/lock/concurrency/restart, legacy remains intact |
| SEQ-02 | P0 | Shared service HTTP/MCP for state, brief, analysis/alternatives/selection; capability/version negotiation | 01 | Same state and transitions from both clients, auth/revoke/stale/partial denial, no tape change |
| SEQ-03 | P0 | React TS/Vite build spike and shell, tokens, API adapter, session/variant selection, actual local serve/packaging, read-only workflow navigation | 00, 02 | Production assets offline, wheel and editable mode, legacy route unaffected; actual Studio data and responsive UI |
| SEQ-04 | P0 | Content workspace end-to-end, take coverage, source-linked transcript diff, ranked alternatives, edit/combine selection, next phase lock | 02, 03 | 1/multi-take synthetic and Rattle private; distinct proposals; UI selection immediately visible via MCP, chat selection visible in UI |
| SEQ-05 | P0 | Audio workspace & candidate comparison service, preserved content lock, real VAD and read-only analysis, render/audition joins, audio lock | 04 | Compare same speech ranges, seven VAD settings where available, no unsafe splits, compare artifacts immutable, real FFmpeg and Native Silero tests |
| SEQ-06 | P0 | Video workspace on audio lock, visual report/beat storyboard, captions/components/HyperFrames and bounded real range A/B, video lock | 05 | Actual pixels, layout/face clearance review, audio/sequence unchanged, no graphics/chat mock replacing real render; native smoke |
| SEQ-07 | P0 | Final materialization + revision/readiness/review, undo/reopen, user manual export; full E2E fixture | 06 | Three steps sequential, choices persisted, non-destructive selection, correct final audio/frame/timing and existing UI/MCP parity |
| SEQ-08 | P1 | Incremental migration of advanced controls (inventory: cuts, captions, audio, FX, scenes, composition assets, jobs, comparison, QC, import/export) using same validated service | 03/07 | No missing exercised feature before default switch, old route as fallback until parity audit passes |
| SEQ-09 | P0 gate | Pilot and switch default workflow on validated release, exact-head Mac CI, tunnel refresh instructions, update docs/skills | 07, 08 for relevant features | All critical gates green; keep legacy route for remaining controls, explicit gaps; private pilot + creator feedback |

P0 implements the useful sequential workflow first; default switch only after existing features accessible without regression (React controls or explicitly supported legacy path). SEQ-08 can migrate advanced UI gradually after initial route launches; do not make a parallel rewrite of timeline block first useful pilot. Each PR is reversible and small. Branch models, UI and MCP changes are coordinated even if code written in separate commits. Time estimate after SEQ-00/03 spike; no fabricated dates. Stop adding graphic components until SEQ-04–07 usable except targeted quality bugs.

### Skills and repository guidance

- SEQ-00/03 adopt explicit ADR in docs/DECISIONS.md; update AGENTS.md and docs/STUDIO_FRONTEND_MODULES.md to permit locked React build only for v2 while legacy rules remain. Add architecture diagram/route/packaging and documented boundaries in docs/ARCHITECTURE.md. Do not claim React shipped before built/tested.
- Refocus `pausio-ai-director` on stage order, selection provenance and resume. Split/adapt existing creative-brief, footage-analysis, story-editor/take-selection, speech-editor/editorial-tightening, art-director/motion-design and quality-review/delivery skills to enforce phase input/output and evidence. Avoid redundant new skills if extension suffices.
- product-ux / ui-design-system: sequential workspace, recommendation ordering, status/error/accessibility, visual hierarchy, advanced tools progressive disclosure. ui-mcp-parity: every v2 action shared service, capability discovery and tests. mcp trust / network abuse / input media / test-engineering / actions-runner-security remain mandatory. Document current vs planned in AGENT_SKILLS.md and tool catalog.
- Update EDITORIAL_WORKFLOW.md and SOCIAL_PRODUCTION_PLAN.md and README user journey as each slice ships. Track #120 separately as focused QA backlog, not a blocking excuse for changing process.

## 9. Testing, CI and release gates

### Fast tests per PR (hosted)

- Python unit/domain tests for state transition order, no prerequisite bypass, recommendation first, distinct alternatives, insufficient coverage, real ordered transcript slices, cross-source IDs, non-overlap/intentional repeat checks, exact source ranges, stale/same-version concurrent write conflict, dependency invalidation, migration idempotence, reboot recovery and legacy read compatibility.
- Contract tests same session/variant and grant: UI HTTP vs MCP produces identical authorized projection/events/commands, invalid arguments fail closed, text/partial take/revoke/grant expiry cross-session denied. Read-only/draft APIs do not change active tape; stale job can't replace decision; apply/undo/replay and no final approval tool.
- Frontend TS typecheck/build/lint and targeted components (state, recommendation semantics, loading/error/stale/retry, compare, keyboard). Test static route asset loading with CSP/same-origin, v2 capability mismatch, package data and existing routes. No external runtime fetch.
- Existing Python unittest, compileall, skill validation and current Playwright suites relevant to changes. Use focused test suites on intermediate PRs, full regressions before release; no invented large test matrices. Existing test contract guides on CI remain.

### Browser E2E (real backend + synthetic media)

1. Import two/three tiny generated clips with deterministic timestamped transcript fixture; add duplicate phrase and one poor take. Open new app, initial grant/no UI-only hidden authorization, save brief.
2. MCP publishes distinct content proposals, UI renders real transcript slices for all take coverage, recommended first; UI selects another. MCP reads same selected version. Attempt audio out of order or stale → denied.
3. Audio benchmark fixture with pauses and protected boundaries; compare actual previews, select via MCP, UI updates without reload or losing in-progress edits; visual candidate constrained to audio lock.
4. Native/FFmpeg visual candidate compare exact range/clock, select, materialize, verify previous tape undoable, current preview/render digest and final approval only local.
5. Change upstream after video step: downstream stale kept in history, no stale apply; change graphics only: valid content/audio unchanged. Simultaneous callbacks/session switch ignored correctly, job error retry preserves previous artifacts.
6. Restart/reopen and new chat reads selections; grant volatile; stale UI assets actionable. Review mobile 320/390 px, desktop 1024/1440, 200% zoom, keyboard/focus. Inspect screenshots, scroll reachability, actual player controls. Legacy manual flows still work.

### Native Mac gate

Use `daniele21/local-runner-infra` private central-direct owner-reviewed exact-head request and existing `.github/ci/local-test.sh` contract. Public PR workflows stay hosted, no generic self-hosted dispatch or untrusted code. Pin reviewed SHA, no external footage, credentials, or logs of transcripts. Native offline ASR (cached models), Silero, FFmpeg/libass, HyperFrames native registry smoke when touched, real Playwright against built UI and packaging. Failing/missing native job = not passed; record run URL and result on PR; rerun if SHA changes. Real client MCP schema/connection tested separately from stdio list. Never claim Mac native pass from hosted tests. No need to run full native media gate on an architecture-only documentation PR, but execute exact-head gate for implementation before merge.

### Rattle pilot (private)

Use a new/reversible variant, preserve current montage and original recordings, never public fixtures. Re-run the workflow from brief:
- Content: account for all 11 transcripts with evidence, derive at least two genuinely distinct narrative choices if supported (previous candidates on productivity/rimborsi vs future of programming are hypotheses, re-evaluate from raw transcripts). User can read complete assembled text and reasons before choosing. No audio or video ranking before lock; no forced diversity when unsupported.
- Audio: one selected story, compare seven available VAD profiles and at most three meaningful pacing alternatives, inspect and listen to joins where possible; report word safety, gap savings separately. Never silently remove semantic words. Record actual listening availability.
- Video: same chosen spoken montage, compare minimal vs useful HyperFrames solution and third only if valid. Show measured rendered samples, source reason and visual QA, keep face/captions clear; do not oversell based on mock/one frame. Creator chooses.
- Reopen session/UI and another MCP chat, verify decision references, final preview and issues, no export without creator.

### Success metrics / definition of done

Measure actual pilot values; targets are acceptance criteria, not current claims.
- 100% take coverage status in content report (not necessarily all included).
- Every recommended alternative has reason, source/evidence references and limitations; all distinct candidates clearly labelled. Up to 3, not compulsory 3.
- Every downstream selection bound to exact upstream selection and rejected if invalid; no silent overwrites, 100% same-origin/MCP parity of phase mutations with same authorized scope.
- Zero new verified cuts inside words in accepted audio candidate; all uncertain edges presented; unknown evidence stays unknown. No loss of locked spoken content without upstream redecision.
- UI shows current phase and next action on opening; creator can compare/choose without reading raw JSON or entering timecodes by default. No extra per-operation permissions, no workflow-only functionality hidden from MCP.
- No regression in existing tested Studio playback, import, editing, export, HyperFrames, local-only startup and security; local CI actual exact-head result.
- Track time from import to recommendation to three choices and number of interactions, failed jobs, redundant render count, actual build/runtime costs, and creator feedback. Set performance budgets after baseline/spike, don't manufacture numbers.

## 10. Decision log and open items

Recommended: React/TypeScript/Vite (local packaged runtime), shared Python workflow service, explicit dependency lock, separate content/audio/video ranking, up to three meaningful alternatives with recommended first, preserved evidence, advanced manual editing retained. Do not change tool permissions or exporter boundaries. Keep legacy until acceptance; no direct main merge of unverified functional changes.

Open in SEQ-00/03: exact route naming, CSS stack minimal choice (variables/CSS vs Tailwind), exact dependency versions/licenses, build artifact packaging policy, typed schema names and endpoint count, retention budgets with active chain preservation, user handling of truly missing evidence and listen-capability reporting. Resolve with small spikes and tests, not speculative overengineering. This plan is detailed enough to start domain contract and UI prototype in parallel only after shared model agreed.
