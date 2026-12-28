# Checklist di parità prima della rimozione del legacy (traccia I1)

Vincolante per le PR I3 (`/library`, notebook v1, UI/tool v2) e I4 (editor v10 `/`).
Una riga è **verde** solo quando la destinazione v3 è implementata **e** ha un test
che la esercita davvero: Playwright per la UI, HTTP/MCP per il servizio.
Una rinuncia richiede l'approvazione esplicita del proprietario, annotata nella
colonna Stato.

Legenda stato: ☐ da fare · ◐ in corso · ☑ verde · ✗ rinuncia approvata

## A. Editor multi-take `/library` (v11)

| # | Funzione oggi | Dove oggi | Destinazione v3 | Test di accettazione | Stato |
|---|---|---|---|---|---|
| A1 | Crea sessione, importa take (multi-file), etichette | `library.js` `create`/`upload` | Home Progetti + Girato | Playwright: crea progetto, carica 2 take, li vede in Girato | ☐ |
| A2 | Preparazione batch proxy / audio-QC / trascrizione, riprendi, annulla, scarta | `library.js` job + `resume/cancel/discard-batch` | Girato (L1), errori per take con Riprova | Playwright + HTTP: batch interrotto e ripreso | ☐ |
| A3 | Svuota proxy (cache condivisa) | `clear-proxies` | Menu progetto › Dati locali | HTTP + Playwright conferma esplicita | ☐ |
| A4 | Taglio, trim, split, velocità e muto su clip | `library_edit_ui.js` | Tagli › Modifica (`TextCutEditor`, derive `cut_range`/`speed`) | Playwright: deriva una proposta tagliata e la vede come «Derivata da» | ☐ |
| A5 | Ripristino taglio | v2 `restore_cut` | derive `restore_cut` | HTTP + UI | ☐ |
| A6 | Estratto (range preview 0,5–8 s) | `library_range_ui.js` | Player L2 «Crea anteprima» (estratto) | HTTP render excerpt + media 206 | ☐ |
| A7 | Benchmark VAD e analisi pause | `pause-analysis`, `vad-benchmark` | `pausio_get_evidence` (cut) + Tagli › Dettagli tecnici | MCP evidence su storia sintetica | ☐ |
| A8 | Sottotitoli: genera, correggi testo, raggruppa, enfasi | `library_caption_group_ui.js` | Proposta grafica del Director + Grafica › Modifica › Sottotitoli (derive `caption_text`) | Playwright correzione testo → proposta derivata | ☐ |
| A9 | Profili stile e brand (dry-run, applica) | `library_style_ui.js` | Direzione in Grafica + Risorse › Brand kit + derive `brand` | HTTP derive brand; UI Brand kit | ☐ |
| A10 | Scene, ricette, template | `library_scene_ui.js`, `library_recipe_ui.js` | Grafica › Modifica › Elementi (comandi nella proposta) | Render reale con scena | ☐ |
| A11 | HyperFrames | job `hyperframes` | Grafica › Modifica › Elementi + `generate_hyperframes_asset` | Smoke nativo esistente | ☐ |
| A12 | Asset di composizione: immagini, video B-roll, audio | `library_composition_ui.js` | Grafica › Inserti; Suono › Importa | Playwright upload + comando nella proposta | ☐ |
| A13 | Visual FX, zoom, reframe del volto | `library_edit_ui.js`, `face-reframe` | Grafica › Modifica › Inquadratura | Render reale con zoom | ☐ |
| A14 | Master audio, gain clip, voice-over, mixer | `library_audio_ui.js` | Suono › Modifica › Mix | Render reale, loudness misurata | ☐ |
| A15 | Prontezza, contact sheet, QC segnale/visivo | `library_readiness_ui.js`, `library_contact_ui.js` | Esporta › Controllo qualità + `get_readiness` | HTTP readiness su video finale | ☐ |
| A16 | Confronto bozze ed esperimenti | `library_compare_ui.js` | Confronto A/B tra proposte (`compare`) | HTTP compare due rami | ☐ |
| A17 | Import/export progetto portabile | `import-project`, `GET project` | Menu progetto | Round-trip export→import | ☐ |
| A18 | Duplica variante | `duplicate-variant` | derive / nuovo percorso | — | ☐ |
| A19 | Conferma montaggio, export 1080×1920, download | `library.js` approve/export | Esporta: conferma singola o multipla, export (autore o Director), Scarica | Playwright conferma 2 video insieme + download verificato | ☐ |
| A20 | Grant AI Director (completo, ristretto, proposta) | `library.js` grant | Grant di progetto unico (pillola AI Director) | Test trust boundary traccia D | ☐ |
| A21 | Proposte agente in modalità proposta (apply/discard) | `apply/discard-agent-proposal` | Le proposte sono nodi dell'albero | — (rimozione) | ☐ |
| A22 | Editor comandi, dry-run, descrittori | `library_command_editor_ui.js` | Rimosso dalla UI; dry-run via `pausio_propose` | — (rinuncia UI da approvare) | ☐ |
| A23 | Evidence pack, condivisione campioni | `evidence`, `share-pack` | Campionamento batch MCP sotto grant di progetto | MCP `prepare_samples` con grant di progetto | ☐ |
| A24 | Notebook editoriale v1 e trial di ritmo | `editorial-plan/step`, job `editorial-trials` | Storie e Tagli proposti dal Director | — (rimozione, dati archiviati) | ☐ |

## B. Editor v10 `/`

| # | Funzione oggi | Destinazione v3 | Stato |
|---|---|---|---|
| B1 | Importa un video singolo, sessione v10 | Progetto con un take + `pausio migrate-legacy` per le sessioni esistenti | ☐ |
| B2 | Analisi pause, segmenti KEEP, undo/redo | Tagli (proposte + derive) e annulla dell'albero | ☐ |
| B3 | Sottotitoli, scene template v8, grafiche, split dashboard v9, editorial motion v10 | Grafica (comandi v11 equivalenti) | ☐ |
| B4 | Overlay immagini, audio importato, mixer, monitor audio | Grafica › Inserti, Suono › Mix | ☐ |
| B5 | Regia assistita / suggerimenti Visual FX | Evidenze per il Director (`get_evidence` look) | ☐ |
| B6 | Consenso frame/audio volatile | Incluso nel grant di progetto | ☐ |
| B7 | Import/export progetto v10 | `migrate-legacy` (sola importazione) | ☐ |
| B8 | 23 tool MCP v10 | Mappatura in Appendice A del piano (test di non regressione, traccia D) | ☐ |

## C. Altre superfici

| # | Funzione | Destinazione | Stato |
|---|---|---|---|
| C1 | `/capture` «Apri in Studio» (oggi `/api/import` v10) | Upload nel progetto v3 (`/api/library/upload`) e apertura di `/studio` | ☐ |
| C2 | CLI `library open --variant` (workspace v10) | Rimosso; `pausio studio` apre `/` = nuova app | ☐ |
| C3 | Workflow v2 `/workflow` (React) | Sostituito da `/studio`, poi servito su `/` | ☐ |
| C4 | Test browser legacy (`tests/browser/*`) | Riscritti su `tests/browser/v3/` | ☐ |
| C5 | Documentazione legacy (`STUDIO_UI.md`, `STUDIO_FRONTEND_MODULES.md`, `MULTI_TAKE_MEDIA_WORKFLOW.md`, `EDITORIAL_WORKFLOW.md`) e regole `AGENTS.md` | Aggiornate o archiviate in I5 | ☐ |
