# Checklist di parità prima della rimozione del legacy (traccia I1)

Vincolante per le PR I3 (`/library`, notebook v1, UI/tool v2) e I4 (editor v10 `/`).
Una riga è **verde** solo quando la destinazione v3 è implementata **e** ha un test
che la esercita davvero: Playwright per la UI, HTTP/MCP per il servizio.
Una rinuncia richiede l'approvazione esplicita del proprietario, annotata nella
colonna Stato.

Legenda stato: ☐ da fare · ◐ in corso · ☑ verde · ✗ rinuncia approvata

**Stato allo switch (M6, 2026-12-28, traccia I).** Il legacy è stato rimosso su
decisione del proprietario (ADR «Switch to v3 at `/`» in [DECISIONS.md](DECISIONS.md))
prima che tutte le righe fossero verdi. Le righe ◐ hanno il servizio coperto da test
HTTP/MCP e la UI da test di componente (Vitest, `studio_web/src/studio/**/*.test.tsx`),
ma manca ancora il test Playwright su `tests/browser/v3/` (traccia H); le righe ☐ non
hanno ancora una destinazione v3 completa. Abbreviazioni dei test: `ops` =
`tests/test_production_tree_ops_http.py`, `dom` = `test_production_tree_domain.py`,
`ren` = `test_production_render.py`, `fin` = `test_production_finals.py`,
`evi` = `test_production_evidence.py`, `mcp` = `test_production_mcp.py`,
`ana` = `test_production_mcp_analysis.py`, `grant` = `test_production_grant.py`,
`mig` = `test_production_migrate.py`, `leg` = `test_legacy_migrate.py`.

## A. Editor multi-take `/library` (v11)

| # | Funzione oggi | Dove oggi | Destinazione v3 | Test di accettazione | Stato |
|---|---|---|---|---|---|
| A1 | Crea sessione, importa take (multi-file), etichette | `library.js` `create`/`upload` | Home Progetti + Girato | Playwright: crea progetto, carica 2 take, li vede in Girato | ◐ HTTP `ops` `test_projects_are_created_and_listed_by_the_author`, `test_mobile_capture.py` `test_choose_or_create_project_then_upload_take`, `test_multisource_studio.py` `test_upload_security_dedupe_and_clear_proxies`; Vitest `TakesStep.test.tsx`; manca Playwright |
| A2 | Preparazione batch proxy / audio-QC / trascrizione, riprendi, annulla, scarta | `library.js` job + `resume/cancel/discard-batch` | Girato (L1), errori per take con Riprova | Playwright + HTTP: batch interrotto e ripreso | ◐ HTTP `ops` `test_prepare_takes_runs_the_missing_kinds_one_after_the_other` (riprende solo ciò che manca, ripulisce un lotto lasciato `running`), servizio `test_multisource_studio.py` `test_batch_lease_cancel_restart_and_cache`; annulla/scarta un lotto non hanno più un comando UI (le route HTTP sono state rimosse); manca Playwright |
| A3 | Svuota proxy (cache condivisa) | `clear-proxies` | Menu progetto › Dati locali | HTTP + Playwright conferma esplicita | ☐ route `POST /api/library/clear-proxies` mantenuta e testata (`test_upload_security_dedupe_and_clear_proxies`) e CLI `pausio library clear-proxies --confirm`; manca la voce «Dati locali» nel menu progetto v3 |
| A4 | Taglio, trim, split, velocità e muto su clip | `library_edit_ui.js` | Tagli › Modifica (`TextCutEditor`, derive `cut_range`/`speed`) | Playwright: deriva una proposta tagliata e la vede come «Derivata da» | ◐ HTTP `ops` `test_derive_creates_a_sibling_and_never_mutates_the_original`, `test_stage_command_rules_and_word_cuts`; `dom` `test_edit_shapes`; Vitest `TextCutEditor.test.tsx`; manca Playwright |
| A5 | Ripristino taglio | v2 `restore_cut` | derive `restore_cut` | HTTP + UI | ☑ `dom` `test_story_cut_is_restorable_and_original_untouched`, `test_gap_cuts_restore_round_trip`; Vitest `TextCutEditor.test.tsx` «restores a removed piece with restore_cut» |
| A6 | Estratto (range preview 0,5–8 s) | `library_range_ui.js` | Player L2 «Crea anteprima» (estratto) | HTTP render excerpt + media 206 | ☑ `ren` `test_excerpt_bounds_quantization_and_media`, `test_http_media_route_streams_a_preview_without_private_paths` |
| A7 | Benchmark VAD e analisi pause | `pause-analysis`, `vad-benchmark` | `pausio_get_evidence` (cut) + Tagli › Dettagli tecnici | MCP evidence su storia sintetica | ☑ `evi` `test_cut_evidence_on_a_story`, `test_director_tool_reaches_the_evidence_service`; benchmark `ana` `test_analysis_jobs_run_at_session_level_and_report_in_get_job` |
| A8 | Sottotitoli: genera, correggi testo, raggruppa, enfasi | `library_caption_group_ui.js` | Proposta grafica del Director + Grafica › Modifica › Sottotitoli (derive `caption_text`) | Playwright correzione testo → proposta derivata | ◐ HTTP `ops` `test_look_derivations_brand_commands_and_captions`; Vitest `LookEditor.test.tsx`; il raggruppamento automatico (`caption_grouping` della vecchia prontezza) non ha un'azione v3 dedicata; manca Playwright |
| A9 | Profili stile e brand (dry-run, applica) | `library_style_ui.js` | Direzione in Grafica + Risorse › Brand kit + derive `brand` | HTTP derive brand; UI Brand kit | ◐ HTTP `ops` `test_look_derivations_brand_commands_and_captions`, `mcp` `test_brand_kit_is_read_only_and_bounded`, CRUD `test_brand_kit_http.py` (route mantenute); manca la schermata «Risorse › Brand kit» |
| A10 | Scene, ricette, template | `library_scene_ui.js`, `library_recipe_ui.js` | Grafica › Modifica › Elementi (comandi nella proposta) | Render reale con scena | ◐ comandi `scene.template.*` validati nelle proposte look (`dom` `test_command_rules_per_stage`, `test_look_payload`); **lacuna:** l'espansione delle ricette (`pausio_validate_montage_edits {recipe}`) è stata rimossa senza sostituto v3 — da reimplementare o da approvare come rinuncia; manca il render reale con scena su un percorso v3 |
| A11 | HyperFrames | job `hyperframes` | Grafica › Modifica › Elementi + `generate_hyperframes_asset` | Smoke nativo esistente | ☑ `ana` `test_asset_import_catalog_and_hyperframes_go_into_proposals`; smoke nativo `test_hyperframes_native.py` (gate Mac) |
| A12 | Asset di composizione: immagini, video B-roll, audio | `library_composition_ui.js` | Grafica › Inserti; Suono › Importa | Playwright upload + comando nella proposta | ◐ MCP `ana` `test_asset_import_catalog_and_hyperframes_go_into_proposals`; route `composition-upload` mantenuta (exact Origin) ma senza UI v3 «Inserti/Importa» |
| A13 | Visual FX, zoom, reframe del volto | `library_edit_ui.js`, `face-reframe` | Grafica › Modifica › Inquadratura | Render reale con zoom | ◐ analisi volto `ana` `test_analysis_jobs_run_at_session_level_and_report_in_get_job`; comandi `video.transform.*` validati nelle proposte look; manca la scheda «Inquadratura» e il render reale con zoom su un percorso v3 |
| A14 | Master audio, gain clip, voice-over, mixer | `library_audio_ui.js` | Suono › Modifica › Mix | Render reale, loudness misurata | ◐ `ana` `test_sound_plan_on_a_look_becomes_a_sound_proposal_and_passes_quality`, `ren` `test_readiness_uses_the_measured_preview`; Vitest `SoundEditor.test.tsx`; manca Playwright |
| A15 | Prontezza, contact sheet, QC segnale/visivo | `library_readiness_ui.js`, `library_contact_ui.js` | Esporta › Controllo qualità + `get_readiness` | HTTP readiness su video finale | ☑ `ren` `test_readiness_uses_the_measured_preview`, `fin` `test_readiness_counts_appear_once_a_preview_is_measured`; contact sheet `mcp` `test_frame_on_the_output_clock_of_preview_and_excerpt` |
| A16 | Confronto bozze ed esperimenti | `library_compare_ui.js` | Confronto A/B tra proposte (`compare`) | HTTP compare due rami | ☑ `ren` `test_compare_two_cuts_and_reject_mixed_stages` |
| A17 | Import/export progetto portabile | `import-project`, `GET project` | Menu progetto | Round-trip export→import | ☐ nessun formato portabile v3; le route v11 per variante sono state rimosse. Da costruire o da approvare come rinuncia |
| A18 | Duplica variante | `duplicate-variant` | derive / nuovo percorso | — | ☑ `ops` `test_derive_creates_a_sibling_and_never_mutates_the_original` |
| A19 | Conferma montaggio, export 1080×1920, download | `library.js` approve/export | Esporta: conferma singola o multipla, export (autore o Director), Scarica | Playwright conferma 2 video insieme + download verificato | ◐ `fin` `test_approval_is_bound_to_the_composed_digest`, `test_director_exports_an_approved_final_1080x1920_with_audio`, `test_export_media_requires_an_unchanged_approval`; Vitest `ExportStep.test.tsx`; manca Playwright |
| A20 | Grant AI Director (completo, ristretto, proposta) | `library.js` grant | Grant di progetto unico (pillola AI Director) | Test trust boundary traccia D | ☑ `grant` (tutti), `mcp` `test_no_grant_legacy_grant_wrong_scope_and_revoked_scope_are_forbidden`, `ana` `test_trust_boundary_refused_grants_scopes_and_other_projects`; i grant per variante sono rifiutati |
| A21 | Proposte agente in modalità proposta (apply/discard) | `apply/discard-agent-proposal` | Le proposte sono nodi dell'albero | — (rimozione) | ☑ rimosso: `test_studio.py` `test_removed_editors_redirect_to_v3_and_their_apis_are_gone`, `grant` `test_variant_bound_grants_are_refused_since_the_switch` |
| A22 | Editor comandi, dry-run, descrittori | `library_command_editor_ui.js` | Rimosso dalla UI; dry-run via `pausio_propose` | — (rinuncia UI da approvare) | ✗ rinuncia UI prevista dal piano (§6); **da confermare esplicitamente dal proprietario**. Dry-run MCP: `ops` `test_dry_run_reports_indexed_errors_and_writes_nothing`; descrittori `test_montage_command_catalog.py` |
| A23 | Evidence pack, condivisione campioni | `evidence`, `share-pack` | Campionamento batch MCP sotto grant di progetto | MCP `prepare_samples` con grant di progetto | ☑ `ana` `test_batch_samples_need_no_studio_consent_under_the_project_grant`, `test_multisource_studio.py` `test_project_grant_preparation_samples_and_revocation` |
| A24 | Notebook editoriale v1 e trial di ritmo | `editorial-plan/step`, job `editorial-trials` | Storie e Tagli proposti dal Director | — (rimozione, dati archiviati) | ☑ `mig` `test_notebook_v1_is_archived_read_only`; tool e route rimossi (`test_local_mcp.py`) |

## B. Editor v10 `/`

| # | Funzione oggi | Destinazione v3 | Stato |
|---|---|---|---|
| B1 | Importa un video singolo, sessione v10 | Progetto con un take + `pausio migrate-legacy` per le sessioni esistenti | ☑ `leg` `test_v10_workspace_becomes_v11_project_with_migrated_path`, `test_cli_migrate_legacy` |
| B2 | Analisi pause, segmenti KEEP, undo/redo | Tagli (proposte + derive) e annulla dell'albero | ☑ `evi` `test_cut_evidence_on_a_story`, `ops` `test_undo_reverts_the_last_author_batch` |
| B3 | Sottotitoli, scene template v8, grafiche, split dashboard v9, editorial motion v10 | Grafica (comandi v11 equivalenti) | ◐ conversione `leg` (sottotitoli, grafiche, scene, transform, transizioni, PIP come comandi look; ciò che non supera la validazione v3 è elencato come «non supportato»), regole `dom` `test_command_rules_per_stage`; manca un render reale v3 di ciascun tipo |
| B4 | Overlay immagini, audio importato, mixer, monitor audio | Grafica › Inserti, Suono › Mix | ◐ conversione `leg` (PIP, audio, mixer); Vitest `SoundEditor.test.tsx`; mancano «Inserti» e il monitor audio live |
| B5 | Regia assistita / suggerimenti Visual FX | Evidenze per il Director (`get_evidence` look) | ☑ `evi` `test_look_evidence_on_a_composed_cut`, `test_motion_points_follow_visual_fx_rules`, `test_literal_moments_reuse_planner_rules` |
| B6 | Consenso frame/audio volatile | Incluso nel grant di progetto | ☑ `ana` `test_source_frames_and_audio_with_budgets`, `mcp` `test_frame_quotas_per_minute_and_hourly` |
| B7 | Import/export progetto v10 | `migrate-legacy` (sola importazione) | ☑ `leg` (tutti) |
| B8 | 23 tool MCP v10 | Mappatura in Appendice A del piano (test di non regressione, traccia D) | ☑ `mcp` `test_every_legacy_tool_has_a_destination`; `test_local_mcp.py` `test_removed_tools_are_refused_before_any_studio_request` |

## C. Altre superfici

| # | Funzione | Destinazione | Stato |
|---|---|---|---|
| C1 | `/capture` «Apri in Studio» (oggi `/api/import` v10) | Upload nel progetto v3 (`/api/library/upload`) e apertura di `/` | ☑ `test_mobile_capture.py` (HTTP reale); Playwright `tests/browser/test_mobile_capture_playwright.py` (non eseguito in questa sessione: Playwright non installato) |
| C2 | CLI `library open --variant` (workspace v10) | Rimosso; `pausio studio` apre `/` = nuova app | ☑ `test_media_library.py` `test_multiple_sessions_and_reopen` (il comando non esiste più), `test_studio.py` `test_startup_opens_url_of_actual_port` |
| C3 | Workflow v2 `/workflow` (React) | Sostituito da Studio v3, servito su `/` | ☑ `test_studio.py` `test_v3_app_is_served_at_root_and_studio_alias`, `test_removed_editors_redirect_to_v3_and_their_apis_are_gone` |
| C4 | Test browser legacy (`tests/browser/*`) | Riscritti su `tests/browser/v3/` | ◐ legacy eliminati (resta Capture); suite v3 in corso (traccia H) |
| C5 | Documentazione legacy (`STUDIO_UI.md`, `STUDIO_FRONTEND_MODULES.md`, `MULTI_TAKE_MEDIA_WORKFLOW.md`, `EDITORIAL_WORKFLOW.md`) e regole `AGENTS.md` | Aggiornate o archiviate in I5 | ☑ archiviate con avviso; `AGENTS.md`, README e skill aggiornati (`scripts/validate_skills.py`) |
