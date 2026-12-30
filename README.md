# Pausio

**Edit the noise. Keep the voice.**

A local-first toolkit for natural-sounding, talking-head social videos. Pausio is designed to make post-production **reviewable**, not fully automatic at the expense of speech or pacing.

> **Status:** `main` include Video FX v2 (zoom avanzati, transizioni dip-to-black e crop statico del volto opzionale); **la release scaricabile `v0.1.0` è una technical preview precedente e non include queste funzioni.** The current CLI inspects videos, suggests cuts using FFmpeg's signal-level silence detection, writes a human-editable JSON timeline, and exports a vertical 1080x1920 MP4. It now has optional standalone MLX Whisper ASR on Apple Silicon (no ClosedRoom app or service required), but does not yet make semantic cuts, denoise or export CapCut projects; its on-device transcripts can now drive **editable burned-in captions**.

## In sviluppo — tre Style Pack editoriali e Motion Graphics spike

Sul branch `feat/editorial-style-packs` sono disponibili **tre modalità di
regia** (Authority, Visual Explainer e Social Impact) nel pannello **Video FX →
Tre regie**. Da sottotitoli e segnali tecnici esistenti puoi confrontare tre
storyboard, selezionare uno stile e applicare interventi individuali con Undo/Redo.
Le tre versioni ora possono essere salvate come timeline indipendenti
con approvazioni, anteprime ed esportazioni **una alla volta**. Lo storyboard
assistito rimane una proposta da approvare; non crea automaticamente tre
MP4 già montati. È presente
anche un prototipo locale di metrica con animazione count-up (demo sintetica
separata, non ancora un template di Studio).
Per architettura, limiti e demo sintetica FFmpeg:
[Style Packs e Motion Graphics v1](docs/EDITORIAL_STYLE_PACKS_V1.md) e
[Gestione di tre varianti indipendenti](docs/EDITORIAL_VARIANTS_V1.md).

## Download — GitHub Early Access v0.1.0

**[Scarica Pausio v0.1.0 da GitHub Releases](https://github.com/daniele21/pausio/releases/tag/v0.1.0)**. I file disponibili sono un pacchetto Python `.whl`, una distribuzione sorgente `.tar.gz` e `SHA256SUMS.txt`. **Non è ancora un'app `.dmg` installabile con doppio clic.**

Su macOS puoi installare il pacchetto senza clonare GitHub (scarica prima il file wheel negli Assets della release):

```bash
brew install python@3.12 ffmpeg
python3.12 -m venv ~/.local/share/pausio/venv
source ~/.local/share/pausio/venv/bin/activate
python -m pip install ~/Downloads/pausio-0.1.0-py3-none-any.whl
# opzionale su Apple Silicon: python -m pip install mlx-whisper "huggingface-hub>=0.26"
pausio studio
```

Segui le [note ufficiali della release](.github/release/v0.1.0.md) per i limiti e le istruzioni complete; il flusso via `git clone` qui sotto resta utile a chi vuole sviluppare il progetto.

## Video FX — zoom manuali e suggerimenti automatici (codice di sviluppo)

In Pausio Studio, dopo aver preparato i tagli, apri **Tagli → Video FX**. Puoi posizionare il playhead su un segmento mantenuto e aggiungere **Punch-in** o **Zoom progressivo**, regolando intensità, inizio/fine e punto di ritaglio. Ogni effetto è una precisa istruzione sorgente esportabile/importabile nel progetto v5, con Undo/Redo; lo vedi come blocco nella traccia Video FX separata dalla traccia audio.

Il pulsante **Suggerisci effetti** utilizza quattro stili (Naturale, Educativo, Dinamico e Personalizzato con limiti modificabili) e restituisce proposte conservative dai tagli reali e dai timestamp delle frasi ASR, se disponibili. **Non modifica il progetto senza un clic su Accetta**. La vera animazione si osserva con **Genera preview FFmpeg** prima di approvare/esportare. Non è un modello AI creativo dentro Pausio: ChatGPT/Claude potranno usarne gli strumenti via MCP locale, nei client che lo supportano.

**Disponibilità:** Video FX v1 e v2 sono integrati su `main`, ma non nel wheel della release storica `v0.1.0`. Sono ancora esclusi tracking continuo del volto, vere transizioni crossfade e video B-roll. Guida: [Video FX MVP](docs/VISUAL_FX_MVP.md).

### Schede grafiche animate (sviluppo v5)

Nel pannello **Schede grafiche animate** puoi aggiungere al cursore titoli, dati, righe di codice e suggerimenti, con animazioni **pop, slide o fade**. Le schede sono eventi sorgente con ID, posizione, durata, font e colore validati: possono essere modificate, annullate, esportate in `.pausio.json` v5 e reimportate con lo stesso video. Il render FFmpeg le compone dopo gli zoom, in coordinate verticali stabili. Sono elementi informativi, non B-roll o screenshot importati. Guida: [Schede grafiche](docs/GRAPHIC_OVERLAYS.md).

### B-roll con immagini locali e Picture-in-Picture (progetto v7)

In **Video FX → B-roll · immagini PIP** puoi importare direttamente screenshot e immagini PNG/JPG/WebP salvate sul Mac, fino a 12 MB e 12 megapixel ciascuna, massimo quattro elementi per progetto. Puoi modificare **inizio, durata, posizione X/Y e larghezza** senza perdere la cronologia Undo/Redo. Gli elementi vengono impressi realmente sul video tramite FFmpeg, dopo gli zoom e prima dei sottotitoli. **Genera preview FFmpeg** per vedere il risultato.

Gli asset rimangono nella cartella privata del progetto, identificati dal digest SHA-256. Il file `.pausio.json` contiene solamente comandi e riferimenti, **non le immagini**: se importi il progetto su un altro Mac o hai eliminato gli asset, reimporta gli stessi file originali per ripristinarli. Non vengono usati server esterni o URL remoti.

Guida: [B-roll PIP locale](docs/IMAGE_PIP.md).

### Camera Motion — Pulse e Sweep (sviluppo)

Due movimenti avanzati, configurabili e realmente renderizzati tramite FFmpeg: **Pulse** (zoom in, breve mantenimento, rientro a 1x) e **Sweep** (zoom con pan morbido verso il centro X/Y impostato nell'editor). Imposta i valori nella sezione Video FX, usa **Genera preview** e rivedi il filmato. Entrambi sono istruzioni tipizzate esportabili/importabili nel progetto v5; richiedono rispettivamente 900 e 1300 ms di video mantenuto. Nessun movimento viene applicato automaticamente senza approvazione.

### Video FX avanzati (su `main`, non inclusi nel wheel v0.1.0)

Il nuovo editor Video FX supporta **Zoom morbido (ease)** e **Ratchet a tre scatti**, entrambi applicati dal renderer FFmpeg e salvati in eventi tipizzati importabili/esportabili. **Personalizzato** consente di modificare realmente frequenza, intervallo minimo, intensità e durata delle proposte; può utilizzare aumenti di energia misurati nella waveform originale, senza dichiarare di capire semanticamente il video. Le proposte richiedono sempre conferma.

Nel pannello **Transizioni tra tagli** si può aggiungere il **dip to black**, che conserva durata e audio originale e non duplica il parlato. Il **reframing statico del volto** è opzionale, completamente locale, con installazione separata di OpenCV e consenso esplicito per applicare l'ancoraggio. Non è tracking continuo. Questi effetti si verificano tramite preview FFmpeg, non con un'animazione fittizia sul player originale.

[Guida Video FX avanzati, dipendenze, sicurezza e limiti](docs/VISUAL_FX_ADVANCED.md).

Per provarli **sul Mac dal repository che hai già**, senza clonarene un altro:

```bash
cd /percorso/del/tuo/pausio
# Verifica di non avere modifiche locali non committate prima di aggiornare.
git pull --ff-only origin main
source .venv/bin/activate
python -m pip install -e .
pausio doctor
pausio studio
```

Su macOS, per i sottotitoli serve FFmpeg compilato con il filtro `ass`. Se `/opt/homebrew/bin/ffmpeg` non lo contiene ma `ffmpeg-full` è già installato, Pausio ora individua automaticamente `/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg` (oppure il percorso Homebrew Intel) per l'export con sottotitoli, anche se non è il primo eseguibile nel `PATH`. Esegui `pausio doctor` e verifica `captions_ass: true` e `captions_ffmpeg`: è il percorso realmente scelto per imprimere i sottotitoli. Se necessario installa `brew install ffmpeg-full` e riavvia Studio; non serve esporre il server sulla rete.

Per il controllo finale usa un tuo video originale (ideale Samsung Galaxy A56, anche con frame rate variabile), prova i tagli, una transizione e almeno due tipi di zoom, genera preview, ascolta la continuità del parlato ed esporta l'MP4. Confronta durata, audio, crop e sottotitoli con la sorgente; **non caricare il filmato privato su GitHub**. I test sintetici di CI e Playwright non sostituiscono questa validazione visiva e sonora.

## Registra dal telefono con il gobbo (Mobile Capture, in sviluppo)

È disponibile una **pagina web mobile indipendente** per registrare video parlati con teleprompter. Il copione rimane visibile sul display ma **non compare nel video**. Dopo ogni take puoi guardare l'anteprima, **scaricare il file sul telefono** o usare la condivisione di sistema quando disponibile; poi lo trasferisci sul PC e lo importi in Studio.

- Da Pausio Studio sul Mac: apri **Registra con gobbo** oppure `http://127.0.0.1:8765/capture` (porta effettiva riportata nel terminale).
- Da smartphone: una volta attivato il deploy GitHub Pages da `main`, apri `https://daniele21.github.io/pausio/` in **HTTPS**. Il server locale Mac non è accessibile dal telefono e non va esposto in LAN.
- Il filmato registrato è un **originale** MP4 o WebM secondo il browser, non un render già montato; il download richiede conferma nell'app File/Download prima di chiudere la pagina. Non vengono eseguiti upload, pairing, sincronizzazioni o rendering cloud.

La funzione resta da validare su Safari iOS e Samsung A56 reali. Consulta [Mobile Capture: guida, privacy, deploy e test](docs/MOBILE_CAPTURE.md).

## Pausio Studio — interfaccia per test reali

Un editor web locale senza npm, cloud o account. L'area di lavoro offre anteprima 9:16, **waveform reale, zoom timeline, maniglie di trim modificabili con mouse/tastiera, preview FFmpeg a 540×960**, trascrizione locale MLX Whisper opzionale, **sottotitoli editabili nel video**, e download MP4.

```bash
brew install ffmpeg
git clone https://github.com/daniele21/pausio.git
cd pausio
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
pausio studio
```

Il browser si apre su **http://127.0.0.1:8765** quando la porta è libera. Se è occupata da un altro servizio, Studio prova automaticamente **8766, 8767, ...**, senza terminare il processo esistente; il terminale mostra l'indirizzo effettivo e il browser apre quello corretto. Puoi scegliere la porta iniziale con `pausio studio --port 8877 --no-open`. Il blocco di sicurezza della cartella della sessione resta attivo: una seconda istanza non può usare contemporaneamente gli stessi dati locali. Il server usa solo loopback e **salva automaticamente la sessione sul Mac**, inclusa la trascrizione completa (con timestamp, modello e lingua) e una copia privata del video importato, per permettere il recupero dopo la chiusura o un'interruzione. La sezione Progetto offre **Annulla / Ripeti**, scorciatoie ⌘Z / ⌘⇧Z e **Elimina dati locali**. Il percorso predefinito su macOS è `~/Library/Application Support/Pausio/Studio`; puoi personalizzarlo con `pausio studio --data-dir /percorso/privato`. Chiudere Pausio **non elimina** il video salvato: usa esplicitamente «Elimina dati locali» per rimuoverlo. **Importa progetto / Esporta progetto** salva o ricostruisce i tagli, i sottotitoli, il mixer e i Video FX come comandi versionati in un file `.pausio.json` **v7**, senza includere il video. I file v1 e v2 sono importabili e vengono convertiti automaticamente in memoria. Undo/Redo conserva l'eventuale cronologia futura nel progetto portabile. Reimporta prima il video originale: il sistema verifica il suo SHA-256. Supporta MP4/MOV/MKV/WebM fino a 2 GiB. Importa, analizza le pause, rivedi gli intervalli da mantenere, **conferma il montaggio** ed esporta.

La modalità **Simulazione** salta tra gli intervalli dell'originale, e può essere imprecisa. Con **Genera preview** produci invece un MP4 a 540×960 tramite lo stesso pipeline FFmpeg dell'export finale per ascoltare e verificare gli stacchi, prima di confermare il montaggio. Le maniglie sulla timeline salvano modifiche strutturate nel progetto e invalidano la preview precedente. La riproduzione nel browser richiede codec compatibili (consigliato MP4 H.264). La trascrizione usa un motore MLX Whisper indipendente, con pacchetti opzionali e download dei modelli solo con consenso. Restano da costruire audio cleanup e tagli semantici.

Vedi [Guida Pausio Studio](docs/STUDIO_UI.md) per workflow, shortcut, privacy e limiti.

## Quickstart

Requires Python 3.11+, FFmpeg and FFprobe executables on PATH (on macOS: `brew install ffmpeg`).

```bash
git clone https://github.com/daniele21/pausio.git
cd pausio
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
pausio doctor
pausio inspect video.mp4
pausio plan video.mp4 -o plan.json
# Optional on Apple Silicon: python -m pip install -e '.[asr]'
pausio transcribe video.mp4 -o outputs/video.transcript.json
# Review and edit the JSON keep segments first.
pausio render plan.json -o final.mp4
```

The edit plan stores versioned integer-millisecond KEEP intervals. Editing decisions remain reversible; source video is never overwritten. Exports are padded 9:16, 30 fps H.264/AAC MP4. Use `pausio render plan.json -o final.mp4 --dry-run` to inspect the FFmpeg command.

## Transcription: standalone Pausio ASR (no ClosedRoom required)

Pausio runs **MLX Whisper directly on Apple Silicon** using an independent, optional local ASR module inspired by ClosedRoom's design. No running ClosedRoom app, localhost ASR server or cloud account is needed.

```bash
# Use Python 3.12 on Apple Silicon for the best-tested setup:
python -m pip install -e '.[asr]'

# Offline by default: requires a previously downloaded cached model.
pausio transcribe video.mp4 -o outputs/video.transcript.json

# Explicitly authorize downloading an uncached MLX model from Hugging Face:
pausio transcribe video.mp4 -o outputs/video.transcript.json --allow-model-download
```

In Studio choose the model and language under **Trascrizione locale**, click **Trascrivi il parlato**, and, if weights are absent, check **Scarica il modello se assente** and confirm the prompt. Only the model weights may be downloaded with consent; **no video or audio leaves your Mac**. The default model Large v3 Turbo is approximately 1.6 GB. Segment and word timestamps are stored in a private local autosave checkpoint associated with the imported media SHA-256. They reappear on restart without rerunning ASR, and can generate edited captions. The portable project intentionally excludes the raw ASR transcript. Python 3.15 compatibility and real A56 footage are not yet validated. See [local ASR guide](docs/LOCAL_ASR.md).

## Aggiungere sottotitoli al video

Dopo **Trascrivi il parlato**, apri **Trascrizione** → **+ Aggiungi sottotitoli**. Seleziona **Social**, **Minimal** o **Riquadro**. Espandi **Posizione e aspetto** per scegliere il **font** (Arial, Helvetica Neue, Avenir Next, Verdana, Georgia, Courier New, Impact o Times New Roman), oltre a posizione X/Y, dimensione, colore, contorno e sfondo. Puoi usare **Sposta sull'anteprima** per trascinare il testo o le frecce della tastiera (⇧ per 5%). Ogni impostazione modifica tutto il track dei sottotitoli, resta nel progetto ed è riproducibile nell'export. Correggi ciascuna frase con **Salva testo**, e controlla la sovrimpressione in Originale o Simulazione. Poi usa **Genera preview** per il vero video con sottotitoli impressi, **Conferma montaggio**, **Esporta MP4**. I sottotitoli seguono i tagli del montaggio (anche con due segmenti separati) e restano come istruzioni importabili/esportabili e annullabili nel progetto.

I font sono riferimenti a famiglie installate sul sistema, **non** vengono incorporati nei file o scaricati: se un font manca, libass può sostituirlo. Usa **Genera preview** per verificare l'aspetto reale prima dell'esportazione. Il progetto `.pausio.json` conserva la selezione del font e i vecchi progetti senza questa proprietà continuano ad usare Arial. Per l'export FFmpeg deve includere la libreria **libass**. Lo stile va validato su video reali e rispetto agli elementi UI delle piattaforme social; non è ancora disponibile l'export SRT separato.

## Project principles

- Preserve natural cadence rather than removing all silence.
- Local-first; no implicit uploads, telemetry or model downloads.
- Keep raw media immutable; inspect the plan before rendering.
- Separate domain/policy from external media and ML adapters.
- Tests and human media review are needed before claiming quality.

## Developer setup

```bash
python -m pip install -e .
python scripts/validate_skills.py
python -m unittest discover -s tests -v
python -m compileall -q src
```

CI tests Python 3.11–3.13 and synthetic FFmpeg E2E cases. Real Galaxy A56 footage, VFR sync, subtitle readability and editorial naturalness still require real-media evaluation.

### Agent skills for contributors

Pausio ships **thirteen task-specific Agent Skills** under [`.agents/skills/`](.agents/skills/README.md), covering Python architecture, FFmpeg, natural editing, local speech AI, subtitles, test engineering, security/releases and PR review. Read [`AGENTS.md`](AGENTS.md) for repo invariants and [`docs/AGENT_SKILLS.md`](docs/AGENT_SKILLS.md) for task triggers, agent compatibility, source references, validation and evaluation prompts.

These are guidance for coding agents. Pausio owns optional on-device ASR; weights download only after explicit opt-in.

## Current modules and documentation

- `src/pausio/domain.py`: validated immutable edit-plan model.
- `src/pausio/planner.py`: deterministic AI Natural cut policy.
- `src/pausio/media.py`: FFprobe / FFmpeg adapters.
- `src/pausio/local_asr.py`: independent local MLX Whisper engine, offline-first model resolver.
- `src/pausio/project_commands.py`: registro di istruzioni, Undo/Redo e formato portabile v2.
- `src/pausio/studio_persistence.py`: checkpoint atomici, autosalvataggio privato e recupero dopo crash.
- `src/pausio/cli.py`: `studio`, `doctor`, `inspect`, `plan`, `transcribe`, `render`.
- [Architecture](docs/ARCHITECTURE.md) · [Decisions](docs/DECISIONS.md) · [Roadmap](docs/ROADMAP.md) · [Dependencies/licensing](docs/DEPENDENCIES.md).

The source-license decision remains open: public repository visibility does not automatically grant reuse rights. See `docs/DEPENDENCIES.md`.

## Effetti audio personalizzati (riser, whoosh, impact)

Dopo aver importato il video in Studio, apri **Effetti audio** sotto la timeline e clicca **+ Importa audio**. Sono supportati MP3, WAV, M4A, AAC, FLAC e OGG fino a 60 MB e 3 minuti. L'effetto viene posizionato per terminare sul playhead quando possibile. Puoi modificare l'inizio e il volume in dB, ascoltare il file isolato e rimuoverlo. **Genera preview** applica il mixing FFmpeg, come l'export MP4; la sola simulazione dei tagli non contiene il mix finale. Ogni azione produce un comando importabile/esportabile e annullabile. I file audio sono copiati e conservati privatamente sul Mac, ma **non inclusi** nel `.pausio.json`: trasferendo il progetto devi reimportare gli audio originali, riconosciuti per SHA-256. Se mancano, il render viene bloccato; **Elimina dati locali** elimina anche questi file.


### Regola il volume di voce e riser

Nel **Mixer audio** sotto la timeline trovi due slider, **Voce originale** e **Effetti FX**, ciascuno con percentuale, dB, pulsante **Silenzia** e reset. Puoi inoltre modificare il volume di ogni riser con il relativo slider, silenziarlo individualmente o ripristinarlo a -12 dB. Le modifiche si ascoltano mentre il video viene riprodotto e vengono applicate al rendering FFmpeg. Tutti i parametri del mixer vengono registrati come istruzioni esportabili/importabili e annullabili. In modalità **Preview FFmpeg** il suono è già incorporato nel video: regolando un livello si ritorna all'ascolto live finché non rigeneri la preview.

## FFmpeg subtitles (macOS): filter ass / libass

Pausio needs an FFmpeg binary compiled with libass when burning subtitles. Homebrew's standard ffmpeg may not expose the ass filter even if libass is installed. Use ffmpeg-full and ensure Pausio uses that binary:

~~~bash
brew install ffmpeg-full
export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"
which ffmpeg
ffmpeg -hide_banner -filters | grep ' ass '
pausio doctor
pausio studio
~~~

Restart Studio from the same terminal after changing PATH. With this fix, doctor reports captions_ass and a useful warning; subtitle render checks the actual executable before invoking FFmpeg. Video without subtitles is unaffected.

## Controllare Pausio da ChatGPT o da un client MCP

**[Catalogo completo dei tool MCP/CLI e guida a quando usarli](docs/TOOL_CATALOG.md)**: 20 tool dichiarati dal server, comandi strutturati, prerequisiti, timebase, limiti e workflow editoriali. La disponibilità nella chat connessa va verificata separatamente.


Il bridge `pausio mcp --studio-port 8765` espone un insieme verificabile di strumenti del progetto locale: lettura trascrizione, editing di tagli/sottotitoli/grafiche/Video FX/mixer e immagini già importate, preview e rendering finale **solo dopo approvazione manuale in Studio**. Ora espone anche un piccolo trasferimento base64 (massimo 512 KiB, con provenienza dichiarata) e il riutilizzo di immagini/audio già legati al progetto; non espone ancora preview dei frame al modello, B-roll video o import automatico di file generati in ChatGPT. Non è automaticamente collegato a ChatGPT web e non impiega una chiave di inferenza AI.

**[Guida pratica, tool disponibili e prova del collegamento](docs/CHATGPT_EDITOR_TRIAL.md)**. Per ChatGPT in cloud serve una connessione MCP autorizzata, ad esempio Secure MCP Tunnel quando disponibile, con requisiti di account e autenticazione separati dalla sottoscrizione ChatGPT.

**[TunnelPulse per macOS Micro-Tools](https://github.com/daniele21/macos-microtools/pull/57)** — utility del sistema PulseHub per avviare, monitorare e arrestare il client Secure MCP Tunnel già configurato, con profilo `pausio` predefinito. Il codice della utility è mantenuto in macos-microtools.

**[Riferimenti di montaggio social e priorità architetturali](docs/SOCIAL_EDITOR_RESEARCH.md)** — ArtCraft/EffectCraft, AutoBroll e MakeMyClip.

### Scene grafiche controllabili da ChatGPT

In **Video FX → Scene grafiche a schermo intero** ora puoi aggiungere una statistica animata, un popup di autorizzazione chiaramente illustrativo o una scheda codice con riga evidenziata. La voce originale prosegue sotto la scena e la preview/export usano lo stesso FFmpeg/libass. Le istruzioni `scene.template.add/update/remove` sono versionate (progetto v8), esportabili e accessibili anche via MCP dopo `pausio_get_scene_templates`. [Guida e limiti](docs/SCENE_TEMPLATES_V1.md).

**[Frame reali per ChatGPT](docs/VISUAL_OBSERVATION_V1.md)**: l'MCP può vedere 1–4 JPEG reali del video originale o della preview FFmpeg. L'utente deve abilitare esplicitamente la condivisione in Video FX; nessuna immagine è inviata automaticamente.

**[Audio reale per ChatGPT](docs/AUDIO_OBSERVATION_V1.md)**: con il consenso esplicito separato in Video FX, Pausio può restituire via MCP brevi estratti WAV del video originale o montato, più picco e RMS in dBFS (non LUFS). Nessun trasferimento automatico della voce.

**[Split-screen dashboard](docs/SPLIT_DASHBOARD_V1.md)** — quarto template in Video FX: volto del creator in basso, task progressivi, barra e budget sopra. FFmpeg + libass esistenti; modificabile da Studio e MCP, voce invariata.

### Composizione editoriale modulare
[Guida ai beat visuali](docs/EDITORIAL_MOTION_SYSTEM_V1.md) ·
[Regia del video GitHub/password](docs/EDITORIAL_PASSWORD_VIDEO_PLAN.md)

In **Video FX → Composizione editoriale modulare** alterna scene
`floating_insight`, `permission_mock`, `code_inspector` e
`metric_spotlight` (più i quattro template precedenti). I beat brevi
conservano il volto, tranne il dato che prende deliberatamente lo schermo.
La mappa «Volto/Overlay/Grafica/Split» serve a navigare l'unica timeline.
L'agente usa i consueti comandi tipizzati `scene.template.add/update/remove`
e il catalogo `pausio_get_scene_templates` (formato v10).

## Recording sessions + local media library (preview)

The first multi-take foundation is available from the CLI: create a session,
import a batch of video takes, deduplicate originals by SHA-256 across sessions,
prepare cached proxies and optionally cached local MLX transcripts, and open
individual takes in independent existing Studio workspaces. No raw media upload
and no implicit model download. See [the workflow and exact CLI commands](docs/MULTI_TAKE_MEDIA_WORKFLOW.md).
The v10 editor remains single-source; the separate session workbench below
supports v11 multi-source montage. Preparation batches are recoverable; uploads and renders remain transient.

**Multi-take in Studio (increment 2/3):** open `pausio studio`, then **Sessioni
multi-take**. Import several takes, prepare 360p/720p viewing proxies, create
independent editorial variants, trim/reorder source clips, preview the actual
render and explicitly approve/export a vertical MP4. Original video bytes
remain local and deduplicated; v10 single-source projects still work. Use
`--library-dir /Volumes/YourSSD/PausioLibrary` for an existing private media
library. See [workflow and v11 limitations](docs/MULTI_TAKE_MEDIA_WORKFLOW.md#increment-23--session-workbench-and-v11-montage).


**Take comparison and assisted montage (increment 4):** from the session UI,
measure objective audio levels/quiet intervals, generate cached local Whisper
transcripts, jump to source segments and add them to a variant. Export a
selective evidence JSON with optional transcripts for manual ChatGPT/Claude
review; import a validated per-variant proposal as one undoable edit.
No automatic sharing, semantic scoring or export approval. See
[the editorial handoff workflow](docs/MULTI_TAKE_MEDIA_WORKFLOW.md#increment-4--take-comparison-and-human-reviewed-editorial-handoff).


**Multi-take audio mastering (increment 5):** optional per-variant voice
leveling, manual clip gain, lightweight stationary-noise reduction and
two-pass EBU R128 loudness normalization in the same FFmpeg compiler.
Preview/export measure actual decoded AAC and show source-selection,
pre-master and final levels; settings are undoable and old v11 projects
remain unprocessed by default. See
[the mastering workflow](docs/MULTI_TAKE_MEDIA_WORKFLOW.md#increment-5--multi-take-audio-mastering).

**Multi-take multimodal evidence (increment 6):** select up to six short
original-clock intervals in Studio, explicitly choose JPEG frames, original
mono WAV, muted lightweight MP4 motion and optional cached transcripts,
review locally, download a temporary bounded ZIP/individual files and
manually attach to a compatible chat. No full-source upload or semantic
inference in Pausio. The existing per-variant proposal review remains
mandatory. [Usage and privacy](docs/MULTI_TAKE_MEDIA_WORKFLOW.md#increment-6--multimodal-evidence-package).

**Multi-take recovery and review:** Studio now checkpoints proxy, audio QC
and transcription batches between takes. Resume with verified cache reuse,
download a 360×640 montage review with audio, or grant local MCP clients
temporary access to selected sample frames or sound.
See [multi-take workflow](docs/MULTI_TAKE_MEDIA_WORKFLOW.md).

### Automatic local Studio discovery

After updating, restart Studio once so it publishes its actual port. Use `pausio mcp` (without `--studio-port`) for automatic discovery; explicit ports remain supported. For a custom Studio `--data-dir`, pass the same directory to `pausio mcp --data-dir`. On macOS the default private descriptor is `~/Library/Application Support/Pausio/Studio/service.json`. TunnelPulse can use this file as its optional discovery input while retaining the configured loopback path and identity marker. Existing tunnel profiles need a one-time removal of `--studio-port 8765` to opt in. Never expose the Studio HTTP port directly.

In the multi-take workbench, grant only the selected takes and separate transcript/preparation permissions before invoking the scoped MCP tools. Discovery supplies the HTTP port, never the sharing grant. Existing v10 projects remain in their private Studio directory; the media library is separate. A connector may need to refresh its MCP tool catalog after upgrade.

### Multi-take editing parity (development)

In **Sessioni multi-take → Montaggio**, each timeline clip now has
**Analizza pause** with a separate AI Natural review/apply step. The montage
also exposes **Sottotitoli** (reuse cached take transcripts, edit text/timing,
font/style/position) and **Video FX** (manual zoom/motion and dip-black).
These use typed history and the same FFmpeg preview/export engine alongside
clip gain/mastering. See the [parity workflow](docs/MULTI_TAKE_MEDIA_WORKFLOW.md#parity-increment--ai-natural-subtitles-and-motion-in-montaggio).
The single-take editor remains supported; multi-take composition and scoped MCP authoring are available on the v11 development branch.

### AI-native multi-take authoring (development)

From Montaggio, authorize proposals for the selected variant. An external
MCP client can read the scoped timeline, stage typed edit batches, analyze
pauses, prepare transcripts, suggest motion, add editorial scenes and render
a local review preview. The creator reviews and applies each batch; final
approval/export stay in Studio. Separate per-revision switches authorize real
preview JPEG/WAV samples. See the [UI/MCP parity matrix](docs/UI_MCP_PARITY.md)
for exact tool contracts, permissions and remaining gaps. v11 includes imported audio, role buses, fades and source offsets, PIP images,
silent MP4/MOV B-roll, and graphic overlays. Bounded agent asset import
requires a separate grant; the local picker handles larger files. Optional
`pip install '.[face]'` enables stable-face crop proposals; no dynamic tracking.
The live connector still needs a catalog refresh and real-client QA.

### AI Director (v11)

In the main Monta con AI card select a draft (or create one by leaving
Nuovo montaggio selected), review the permissions and click **Avvia AI Director** once.
Optional individual permissions and proposal-only mode are in the collapsed settings.
If Studio reports a version mismatch after git pull, stop and restart the running Studio process. The default is 60 minutes; for longer work explicitly select **Mantieni attivo fino a revoca o chiusura di Studio** in the collapsed settings before starting. That option has no clock deadline while Studio is running, does not persist after restart and retains the same grant budgets. The
connected AI can inspect authorized media, apply reversible typed draft edits,
render and inspect previews, and iterate without accepting each batch.
Revoke at any time; final approval/export remain human-only. Proposal-only mode
remains available. See [the Director workflow](docs/AI_DIRECTOR.md) and
[UI/MCP parity](docs/UI_MCP_PARITY.md).
Multi-take voice trials use webrtcvad-wheels locally. Update the editable install and restart Studio and the MCP bridge to load the new preset. See docs/UI_MCP_PARITY.md.

### Offline Silero trials
Install the optional ONNX model and runtime with
`python -m pip install -e '.[asr,face,silero]'` on supported CPython 3.11–3.13
Mac environments. Restart Studio and the MCP bridge. The pinned silero-vad-lite
wheel includes the model, with no inference-time downloads. WebRTC remains
available without this extra. See docs/UI_MCP_PARITY.md for settings.

[Libreria sonora Moltisanti Signature e configurazione Drive](docs/BRAND_SOUND_LIBRARY.md)
