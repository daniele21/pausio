# Pausio vNext — Albero delle proposte

**Stato:** piano di sviluppo. Le decisioni di prodotto sono approvate (2026-12-28); l'implementazione non è ancora iniziata.
**Branch di integrazione:** `feature/production-tree`.
**ADR:** [DECISIONS.md › Albero delle proposte v3](DECISIONS.md#adr--albero-delle-proposte-v3-accesso-di-progetto-e-rimozione-degli-editor-legacy).
**Sostituisce:** il modello di selezione e la UI di [SEQUENTIAL_EDITORIAL_STUDIO_PLAN.md](SEQUENTIAL_EDITORIAL_STUDIO_PLAN.md) (workflow v2). Il v2 resta in funzione fino allo switch (M6).

---

## 0. Decisioni di partenza

| # | Decisione | Conseguenza nel piano |
|---|---|---|
| 1 | Nessun limite di prodotto su quante proposte creare o portare avanti. | Spariscono i tetti 4 storie / 1 ritmo per storia / 8 direzioni / 4 alternative per analisi. Restano solo limiti tecnici anti-abuso (dimensione payload, quote MCP, coda render), larghi e documentati. |
| 2 | Il suono (effetti e sottofondo) è uno step con proposte, come gli altri, l'ultimo prima dell'export. | Nuovo step **Suono** dopo Grafica. La regia sonora non gira più di nascosto dentro la materializzazione Video. |
| 3 | La conferma finale si può dare a un video alla volta o a più video insieme, a scelta. | Lo step **Esporta** offre «Conferma» per riga e «Conferma selezionati (n)» con dialog che elenca i video esatti. |
| 4 | L'accesso AI Director copre tutto il progetto. | Il grant passa da variante a progetto (sessione). Confermare un video non revoca l'accesso sugli altri rami. Serve una revisione del trust boundary (traccia D). |
| 5 | Gli editor legacy `/` (v10) e `/library` vengono rimossi. | `/workflow` diventa l'unica UI e viene servita su `/`. Prima della rimozione c'è un inventario di parità vincolante (traccia I). |

## 1. Obiettivo e principi

Dal girato a N video finali con un **albero di proposte**: ogni proposta portata avanti genera proposte nello step successivo, fino all'export. Autore (Studio) e agente (MCP) usano lo stesso modello e le stesse operazioni.

1. **Un solo concetto: la proposta.** «Porta avanti» è una spunta, non un blocco. Spuntare o togliere una proposta non invalida le altre.
2. **Le proposte sono immutabili.** Modificare significa creare una proposta derivata («Derivata da …»). Così non ci sono cascate di invalidazione tra rami.
3. **Una sola interazione, ripetuta in ogni step.** Domanda, proposte raggruppate per percorso, spunta, continua.
4. **Progressive disclosure su tre livelli.** Decidere (L1), capire (L2), intervenire (L3). Vedi §3.2.
5. **Pausio genera ciò che è deterministico, l'agente porta il giudizio.** Pausio genera tagli, suono e grafica di base. L'agente propone storie, testi e direzioni grafiche.
6. **Il render costa.** Si renderizza su richiesta, si deduplica per digest e si confronta prima sugli estratti (apertura, momento chiave, chiusura).
7. **Conferma ed export restano umani.** L'agente non può confermare, esportare o revocare.

## 2. Glossario (UI in italiano)

| In UI | Significato | Nel codice |
|---|---|---|
| Progetto | Una sessione con i suoi video sorgente | `session` |
| Girato | I video importati | `takes` |
| Proposta | Un nodo dell'albero in uno step | `node` |
| Porta avanti / Scarta | Stato della proposta | `status: kept / discarded` |
| Percorso | Catena Storia › Taglio › Grafica › Suono | `path` |
| Video finale | Percorso completo, pronto per conferma ed export | `final` (+ `assembly` interno) |
| Conferma / Esporta | Azioni solo umane | `approve` / `export` |

Parole **vietate** in UI: variante, analisi, lock, selezione bloccata, materializza, by_source, revisione (salvo nei dettagli tecnici).

**Step:** `0 Girato · 1 Storie · 2 Tagli · 3 Grafica · 4 Suono · 5 Esporta`

Ogni step risponde a una sola domanda, scritta come titolo della schermata:

| Step | Domanda | Chi genera le proposte |
|---|---|---|
| Girato | «Il materiale è pronto?» | — (preparazione: proxy, trascrizione, controllo audio) |
| Storie | «Quale storia raccontiamo?» | Agente (dalle trascrizioni); a mano dall'editor testo |
| Tagli | «Che ritmo diamo a ogni storia?» | **Pausio** (VAD + protezione parole); agente e autore ritoccano |
| Grafica | «Che aspetto ha?» | Pausio (base «Minimale» dal brand); agente (direzioni con beat e testi) |
| Suono | «Come suona?» | **Pausio** (`sound_director` per intensità e sottofondo); agente e autore ritoccano |
| Esporta | «Quali video esporti?» | — (conferma umana, coda export) |

## 3. Esperienza utente

### 3.1 Architettura delle informazioni

```
Home · Progetti ──► Progetto
                     ├─ Header: nome · stato salvataggio · AI Director · coda render · menu
                     ├─ Stepper: Girato · Storie · Tagli · Grafica · Suono · Esporta · [Mappa]
                     ├─ Stage board (contenuto dello step)
                     │    └─ Dettaglio proposta (pannello laterale, L2)
                     │         └─ Editor (drawer a tutto schermo, L3)
                     └─ Menu progetto: Brief · Importa/Esporta progetto · Dati locali
Risorse (globali, dal menu Home): Brand kit · Libreria suoni
```

Spariscono le tab Libreria / Workflow / Brand Kit / Suoni e il link «Editor avanzato».

### 3.2 I tre livelli

| Livello | Scopo | Cosa contiene | Come ci si arriva |
|---|---|---|---|
| **L1 · Decidere** | Vedere subito cosa conta e scegliere | Domanda dello step; gruppi per percorso; card con titolo, un motivo in una riga, max 2 metriche, badge «Consigliata», spunta «Porta avanti»; un avviso solo se blocca; barra «Continua (n) →» | Sempre visibile |
| **L2 · Capire** | Valutare una proposta | Player unico 9:16 con Originale/Proposta, motivo completo e compromessi, contenuto specifico dello step (testo, raccordi, momenti grafici, eventi sonori), confronto A/B su richiesta | Clic sulla card (pannello laterale; su mobile, foglio a schermo intero) |
| **L3 · Intervenire** | Modificare o verificare a fondo | Editor (testo e tagli, grafica, suono), «Dettagli tecnici» (parametri, evidenze, comandi), controllo qualità approfondito | «Modifica…» o «Dettagli tecnici» dentro L2 |

Cosa vedi a L1 in ogni step (tutto il resto sta in L2/L3):

| Step | Le due metriche della card | Avviso in L1 solo se… |
|---|---|---|
| Storie | durata stimata · take usati | mancano frasi necessarie per la tesi |
| Tagli | durata · secondi di pause tolti | ci sono raccordi «stretti» o «tagliati» da ascoltare |
| Grafica | stile · numero di elementi grafici | collisione con volto o sottotitoli |
| Suono | intensità · sottofondo (sì/no) | sottofondo copre il parlato (QC) |
| Esporta | durata · stato (anteprima/confermato/esportato) | il QC ha errori |

### 3.3 Wireframe (illustrativi, non misure)

**Desktop ≥ 1024 px — step Tagli**

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Pausio ‹ Password manager            ● Salvato   ⟳ 1 in coda   AI Director ● ▾│
├──────────────────────────────────────────────────────────────────────────────┤
│ Girato ✓  Storie ✓ 2   Tagli ● 3   Grafica ○   Suono ○   Esporta ○    ⌗ Mappa │
├──────────────────────────────────────────────────────────────────────────────┤
│ Che ritmo diamo a ogni storia?                                   Genera tagli │
│                                                                              │
│ Storia A · «Il password manager ti fa risparmiare tempo»            3 prop.  │
│ ┌────────────────────┐ ┌────────────────────┐ ┌────────────────────┐         │
│ │ ▶  0:52  Consigliata│ │ ▶  0:47            │ │ ▶  0:41            │         │
│ │ Naturale            │ │ Bilanciato         │ │ Serrato            │         │
│ │ Tiene i respiri     │ │ −5 s di pause      │ │ −11 s · ⚠ 2 raccordi│         │
│ │ [✓ Porta avanti]    │ │ [  Porta avanti]   │ │ [  Porta avanti]   │         │
│ └────────────────────┘ └────────────────────┘ └────────────────────┘         │
│                                                                              │
│ Storia B · «Perché il 2FA non basta»                                2 prop.  │
│ ┌────────────────────┐ ┌────────────────────┐                                │
│ │ …                   │ │ …                  │      ▸ Scartate (1)            │
├──────────────────────────────────────────────────────────────────────────────┤
│ 3 tagli portati avanti da 2 storie                  [ Continua alla Grafica →]│
└──────────────────────────────────────────────────────────────────────────────┘
```

**Dettaglio proposta (L2, pannello laterale)**

```
┌──────────────────────────────────────┐
│ Bilanciato · Storia A            ✕   │
│ ┌──────────────┐  Originale│Proposta │
│ │  player 9:16 │  ⇆ Confronta con…   │
│ └──────────────┘                      │
│ Perché: toglie le pause lunghe senza  │
│ toccare le frasi. Compromesso: …      │
│ ── Raccordi da ascoltare (2) ──────── │
│  0:12  ▶ prima/dopo        ok         │
│  0:31  ▶ prima/dopo        ⚠ stretto  │
│ ▸ Testo                               │
│ ▸ Dettagli tecnici                    │
│ [Modifica…]        [✓ Porta avanti]   │
└──────────────────────────────────────┘
```

**Mobile 390 px**

```
┌───────────────────────┐
│ ‹ Password m.   ● ⋯   │
│ Tagli · 3 di 6     ▾  │  stepper compatto (menu)
├───────────────────────┤
│ Che ritmo diamo…      │
│ Storia A          ▾   │  gruppi richiudibili
│ ┌───────────────────┐ │
│ │ ▶ Naturale   0:52 │ │
│ │ Consigliata       │ │
│ │ [✓ Porta avanti]  │ │
│ └───────────────────┘ │
├───────────────────────┤
│ [ Continua (3) → ]    │  barra fissa in basso
└───────────────────────┘
```

**Girato**

```
│ Il materiale è pronto?                                   [+ Aggiungi video] │
│ 11 video · 14:32 · trascritti 9/11 ●●●●●●●●●○○                [Prepara tutto]│
│ ┌ take ┐ ┌ take ┐ ┌ take ⚠ Trascrizione non riuscita · Riprova ┐ …           │
│ ┌ Di cosa parla il video? ─────────────────────────────────────────────────┐ │
│ │ A chi parli · Cosa deve capire · Durata indicativa      ▸ Altri dettagli │ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
│ Tutto pronto per le storie                          [ Continua alle Storie →]│
```

**Esporta**

```
│ Quali video esporti?                                                         │
│ ☐ Tutti (4)                                                                   │
│ ☑ A · Naturale · Minimale · Sobrio          0:52  Anteprima pronta   [▶][Conferma] │
│ ☑ A · Naturale · Didattico · Dinamico       0:52  Da generare        [Genera]      │
│ ☐ B · Bilanciato · Minimale · Senza suoni   0:44  Esportato ✓        [Scarica]     │
│ ▸ Controllo qualità (2 avvisi)                                               │
├──────────────────────────────────────────────────────────────────────────────┤
│ 2 selezionati          [Genera anteprime]   [Conferma ed esporta (2)…]       │
```

**Mappa (overlay, solo su richiesta)**

```
Storie          Tagli            Grafica           Suono            Video finale
A ✓ ──┬─ Naturale ✓ ──┬─ Minimale ✓ ─── Sobrio ✓ ──────── ● esportato
      │               └─ Didattico ✓ ─┬ Dinamico ✓ ────── ○ da confermare
      │                               └ Senza suoni ✓ ─── ○ anteprima pronta
      └─ Serrato ✗
B ✓ ──── Bilanciato ✓ ── …
C ✗
```

Clic su un nodo apre lo step con quella proposta in evidenza.

### 3.4 Pattern condivisi

- **Card proposta.** Anteprima statica (nessun autoplay), titolo, motivo in una riga, due metriche, badge, spunta. La card intera apre il dettaglio; la spunta è un bottone separato con `aria-pressed`.
- **Gruppi per percorso.** L'intestazione mostra il percorso abbreviato («Storia A › Naturale»). Gruppi senza proposte portate avanti restano chiusi.
- **Spunta immediata, annullabile.** «Porta avanti» e «Scarta» si salvano subito sul server, senza bozze solo nel browser. Ogni azione mostra un toast «Annulla».
- **Consigliata prima.** L'ordine è quello del giudizio (rank), mai per durata più corta. Le scartate finiscono in «Scartate (n)», richiuso.
- **Un solo CTA primario per schermata.** È la barra in basso, con il conteggio.
- **Un solo player.** Ce n'è un'istanza attiva alla volta. Il confronto A/B si apre su richiesta, sugli stessi estratti.
- **Aggiornamenti live.** Le proposte dell'agente appaiono da sole: toast «3 nuove proposte dall'AI Director · Mostra».
- **Stati sempre progettati.** Ogni step ha questi stati, con copy dedicato:
  - vuoto;
  - in attesa dell'agente (con «Copia il messaggio per la chat»);
  - generazione in corso (progresso reale);
  - pronto;
  - creato con un brief precedente (informativo, non bloccante);
  - errore (con «Riprova» e cosa fare).
- **Tastiera.** `J`/`K` scorrono le card, `Spazio` porta avanti, `Invio` apre il dettaglio, `Esc` chiude, `[`/`]` cambiano step. I tasti non scattano mentre si scrive.
- **AI Director.** È una pillola nell'header; il menu spiega cosa può fare («proporre, generare, vedere e ascoltare anteprime su tutto il progetto; non può confermare né esportare»). Contiene «Copia istruzioni per la chat» e «Revoca».

### 3.5 Design system

Si mantiene la direzione «cinematic workbench» scura con i token di `studio_web/src/styles.css`:
- **ambra** per l'azione dell'autore;
- **menta** per ciò che è tenuto o confermato;
- il colore non è mai l'unico segnale.

Primitive (`studio_web/src/design/`):

| Gruppo | Componenti |
|---|---|
| Azioni | Button, IconButton, Menu, Tooltip |
| Segnali | Badge, Chip, Toast con Annulla |
| Navigazione | Tabs, Stepper |
| Contenitori | Card, Disclosure, SideSheet (L2), FullDrawer (L3), Dialog, StickyActionBar |
| Stati | EmptyState, StatusBanner, ProgressBar, Skeleton |

Componenti di dominio:

| Area | Componenti |
|---|---|
| Media | Player9x16, WaveformStrip, TranscriptView, TimelineLanes |
| Proposte | ProposalCard, ProposalGroup, StageBoard, ProposalDetail (slot per step) |
| Progetto | TreeMap, DirectorPill, QueueIndicator, FinalVideoRow |

Requisiti di qualità:
- viewport 1440×900, 1024×768, 768×900, 390×844 e 320×700, più zoom al 200%;
- `prefers-reduced-motion`, focus visibile e target touch ≥ 44 px;
- numeri tabulari e testi italiani lunghi senza troncare l'essenziale.

### 3.6 Cosa succede ai componenti attuali

| Oggi | Domani |
|---|---|
| `CutReview` + `QuickCutDrawer` | `editors/TextCutEditor` (unico; modalità Storia e Tagli) |
| `SoundTimelineDrawer` | `editors/SoundEditor` (eventi e sottofondo) |
| `SoundPanel` | `resources/SoundLibrary` (catalogo, ascolto, sincronizzazione) + tab Mix in `SoundEditor` |
| `SmartMix`, `SoundQuality`, `SoundDirection` | Dentro `SoundEditor` / QC di Esporta / generatore Suono |
| `BrandControl` + `BrandKitView` | `resources/BrandKit` + scelta direzione nello step Grafica |
| `SignatureEnding` | Elemento «Chiusura» in `editors/LookEditor` |
| `AlternativePreview`, `AudioCompare` (morto) | `media/Player9x16` (eliminati) |
| `HistoryDrawer`, `QuickCutBanner` | Toast «Annulla» + «Scartate» + cronologia nel menu progetto |
| `LibraryView` + `ProjectsEmpty` | Home Progetti + step Girato |
| `ContentWorkspace`, `AudioWorkspace`, `VideoWorkspace`, `ReviewWorkspace` | `StageBoard` + slot per step |

## 4. Modello dati v3

### 4.1 Tabelle (SQLite privato esistente)

| Tabella | Contenuto |
|---|---|
| `production_v3` | `session` PK, `tree_version`, `brief_json`, `brief_fp`, `coverage_json` (copertura dei take dell'ultima pubblicazione storie), `updated_at` |
| `proposal_nodes_v3` | `node_id` PK, `session`, `stage` ∈ {story, cut, look, sound}, `parent_id` (NULL solo per story), `derived_from` (NULL o nodo fratello), `origin` ∈ {agent, pausio, manual, migrated}, `actor` ∈ {studio, mcp, pausio}, `title`, `rank`, `recommended`, `payload_json`, `payload_digest`, `brief_fp`, `takes_fp`, `status` ∈ {proposed, kept, discarded}, `status_version`, `created_at` |
| `proposal_events_v3` | Log append-only: creazione, cambio stato, derivazione, conferma, export, con `actor` e `seq`. Serve per l'audit e per «Annulla». |
| `final_videos_v3` | `leaf_node_id` PK (nodo sound), `session`, `assembly_variant` (interno, nascosto in UI), `composed_digest`, `approved_digest`, `approved_at`, `export_digest`, `export_status` |

Cascata su `assemblies`/`sessions` come oggi; permessi 0600/0700.

### 4.2 Invarianti

- Catena degli stadi: story → cut → look → sound. Il nodo sound è sempre la foglia; «Senza suoni aggiunti» è una proposta valida generata di default.
- Payload immutabile, validato per stadio (§4.3). Si cambia solo `status`.
- I nodi derivati hanno lo stesso `parent_id` del nodo d'origine e `derived_from` valorizzato.
- I figli sono visibili nello step successivo solo se il genitore è `kept`. Scartare un nodo nasconde il suo sottoalbero ma non lo cancella.
- **Obsolescenza.** Riguarda solo il brief (per le storie) e i take: un take rimosso o una trascrizione cambiata su intervalli usati. Non c'è invalidazione tra rami.
- **Concorrenza.**
  - Creare nodi è sempre un'aggiunta, senza conflitti.
  - Un cambio di stato usa `expected_status_version` del nodo.
  - Il brief usa `tree_version`.
  - Non esiste più un contatore globale per variante.
- **Conferma.** È legata a `composed_digest`. Se il percorso cambia (nuovo nodo foglia), la conferma vale solo per il vecchio digest.

### 4.3 Payload per stadio

Si riusano i validator v2 di `editorial_workflow.py`, estratti in un modulo puro.

| Stadio | Payload | Metriche calcolate dal server (mai dal client) |
|---|---|---|
| story | `clips[] {asset_id,start_ms,end_ms,reason,speed_pct?}`, `assembled_text`, `exclusions[]`, `rationale`, `tradeoffs` | durata, take usati, testo ricomposto dalle parole reali, bordi incerti |
| cut | `clips[]` come sottoinsieme ordinato delle clip della storia; `engine {vad, threshold, padding_ms}?`; `audio_commands[]` | pause tolte, raccordi, parole protette, bordi incerti |
| look | `direction {id,label}`, `style_profile`, `caption_settings`, `commands[]` (caption.\*, graphic.\*, scene.\*, video.\*, image.\*, style.\*), `visual_beats[]` (descrittivi), `outro?` | numero di elementi, collisioni di layout (dopo il render) |
| sound | `settings` (sottofondo, intensità, slot), `commands[]` (audio.add/update/mix), tutti sul tempo d'uscita del percorso | eventi, livelli, QC sottofondo vs parlato |

Tutti i tempi sono in millisecondi interi, con intervalli semiaperti. I comandi sono quelli tipizzati esistenti; la composizione passa dal reducer v11. Il nodo è un dato di proposta; ciò che finisce nell'output resta il tape ricostruito con comandi tipizzati.

### 4.4 Composizione, anteprime, video finali

- **`compose(path)`.** Costruisce un tape candidato in memoria: clip della storia, poi clip del taglio (con velocità), poi comandi audio del taglio, comandi look rimappati, comandi sound. Si riusa la logica di `_materialize_alt`/`build_candidate_tape`, ma per percorso. Non tocca mai un tape salvato.
- **Cache anteprime.** È indicizzata per `composed_digest`. Percorsi identici condividono il render e la UI li etichetta come identici.
- **Video finale.** Nasce quando l'autore lo apre in Esporta o chiede un'anteprima completa. Pausio crea o aggiorna un `assembly` interno con il tape composto e registra il percorso d'origine. Il nome è generato e non compare in UI.
- **Coda render (`render_queue.py`).** Generalizza la coda anteprime attuale:
  - tipi: estratto, anteprima, export;
  - esecuzione seriale con un solo lavoro pesante alla volta (limite tecnico);
  - deduplica per digest, annullamento e posizione visibile in UI.

## 5. Contratto HTTP e MCP

### 5.1 HTTP (`/api/v3/…`, same-origin, CSRF come oggi)

| Metodo e percorso | Uso |
|---|---|
| `GET /api/v3/projects` · `POST /api/v3/projects` | Elenco e creazione progetti |
| `POST /api/v3/takes/upload` · `POST /api/v3/takes/prepare` | Import e preparazione (proxy, trascrizione, QC), con riprova per take |
| `GET /api/v3/tree?session=&since=` | Proiezione dell'albero (nodi leggeri), prossime azioni per percorso, coda |
| `GET /api/v3/node?session=&node_id=&sections=` | Dettaglio proposta (testo, parole, raccordi, beat, eventi, anteprime) |
| `POST /api/v3/brief` | Salva il brief (`expected_tree_version`) |
| `POST /api/v3/propose` | Pubblica proposte (agente o autore); `dry_run` valida senza salvare |
| `POST /api/v3/generate` | Avvia i generatori Pausio per uno stadio su più genitori |
| `POST /api/v3/status` | Porta avanti / scarta / ripristina uno o più nodi |
| `POST /api/v3/derive` | Crea una proposta derivata da una modifica tipizzata |
| `POST /api/v3/render` · `GET /api/v3/queue` · `POST /api/v3/queue/cancel` | Anteprime ed estratti |
| `POST /api/v3/undo` | Annulla l'ultima azione sull'albero dell'autore |
| `POST /api/v3/finals/approve` | **Solo umano** (Origin esatto obbligatorio); uno o più video, con digest |
| `POST /api/v3/finals/export` · `GET /api/v3/finals/download` | **Solo umano**; export in coda; download |

### 5.2 MCP

Da 69 tool a circa 23.

**Nucleo (nuovi nomi, nessuna collisione con i tool attuali durante la transizione):**

| Tool | Scopo |
|---|---|
| `pausio_get_overview` | Take e preparazione, brief, copertura, albero riassunto, prossime azioni per percorso, coda |
| `pausio_prepare_takes` | Esistente; assorbe `prepare_take_proxies` e `prepare_take_transcripts` |
| `pausio_read_transcripts` | Più take per chiamata, parole opzionali, paginato |
| `pausio_save_brief` | Brief di progetto |
| `pausio_propose` | `stage`, `parent_id`, `proposals[]` (+ `coverage` per story), `dry_run` |
| `pausio_generate_proposals` | Generatori Pausio per cut, look-base o sound su più genitori |
| `pausio_set_proposal_status` | Porta avanti / scarta più nodi con motivo |
| `pausio_derive_proposal` | Stesse modifiche tipizzate dell'editor UI (taglio, velocità, ripristino, testo sottotitoli, comandi) |
| `pausio_get_proposal` | Sezioni a richiesta |
| `pausio_render_proposals` | Estratti o anteprime di più nodi |
| `pausio_get_job` | Unico stato job e coda |
| `pausio_get_proposal_frame`, `pausio_get_proposal_audio` | Osservazione di un nodo renderizzato |
| `pausio_check_final_video` | Prontezza e QC (sostituisce readiness + sound quality) |

**Avanzati (restano):**
- `get_capabilities`, `list_sessions`;
- `get_take_frame`, `get_take_audio`;
- `get_scene_templates`, `generate_hyperframes_asset`;
- `import_montage_asset`;
- `get_sound_library`, `sync_sound_library`, `audition_brand_sound`;
- `analyze_montage_pauses` (benchmark VAD come evidenza), `analyze_montage_face`.

**Rimossi (traccia I):**
- I 23 tool v10.
- Il notebook v1 (`get_editorial_plan`, `save_editorial_step`, `generate_editorial_trials`).
- Il workflow v2: `*_editorial_*`, `branch`, `restore`, `apply_editorial_brand`.
- Varianti: `list/create/duplicate_variant`.
- Montaggio: `stage/apply/validate_montage_edits`, `compare_montage_drafts`, `record_montage_experiment`.
- Il pacchetto campioni: `prepare_samples`, `list/read_shared_sample`.
- I duplicati di preparazione.

**Permessi.**
- Un grant AI Director **di progetto**: tutte le proposte e tutti i video finali della sessione.
- Resta auto-attivato su loopback per policy del proprietario e revocabile per progetto.
- L'agente non può confermare, esportare, revocare o ampliarsi il grant.
- Un video confermato è in sola lettura per l'agente. Il grant resta attivo sul resto.
- Le quote orarie e al minuto attuali restano.

## 6. Rimozione legacy: inventario di parità

Nessuna rimozione prima che ogni riga abbia una destinazione implementata e testata, o una rinuncia esplicita approvata.

| Funzione oggi (`/library`, `/`) | Destinazione | Livello |
|---|---|---|
| Import take, preparazione batch, riprendi/annulla | Girato | L1 |
| Svuota proxy, dati locali | Menu progetto › Dati locali | L3 |
| Taglio, trim, split, velocità, estratto | Tagli › Modifica (`TextCutEditor`) | L3 |
| Benchmark VAD, analisi pause | Generatore Tagli + «Dettagli tecnici» | L2/L3 |
| Sottotitoli: genera, correggi, raggruppa, enfasi | Grafica › Modifica › Sottotitoli | L3 |
| Profili stile e brand | Direzione in Grafica (L1); Risorse › Brand kit | L1/L3 |
| Scene, ricette, template, HyperFrames | Grafica › Modifica › Elementi | L3 |
| Immagini/video B-roll (composition upload) | Grafica › Modifica › Inserti | L3 |
| Visual FX/zoom, reframe | Grafica › Modifica › Inquadratura | L3 |
| Master audio, gain clip, voice-over, mixer | Suono › Modifica › Mix | L3 |
| Import audio | Suono › Modifica › Importa | L3 |
| Prontezza, contact sheet, QC segnale/visivo | Esporta › Controllo qualità | L2 |
| Confronto bozze ed esperimenti | Confronto A/B tra proposte | L2 |
| Import/export progetto portabile | Menu progetto | L3 |
| Duplica variante | Deriva proposta / percorso | L2 |
| Editor comandi, dry-run, descrittori | **Rimosso dalla UI** (dry-run resta via `pausio_propose`) | — |
| Evidence pack, condivisione campioni | **Rimosso** (sostituito da osservazione frame/audio) | — |
| Proposte agente in modalità proposta; grant ristretti | **Rimosso** (le proposte agente sono nodi; un solo grant) | — |
| Notebook editoriale v1, trial di ritmo | **Rimosso** (sostituito da Storie e Tagli) | — |
| Editor v10 `/` e sessioni v10 | **Rimosso**; convertitore one-shot `pausio migrate-legacy` verso un progetto v11 | — |
| `/capture` | **Resta**: «Apri in Studio» carica il take nel progetto tramite `/api/v3/takes/upload` | — |
| CLI `library open --variant` | **Rimosso**; `pausio studio` apre `/` | — |

**Migrazione dati.** È idempotente e non distruttiva fino a I3.
- Workflow v2: alternative → nodi (deduplicati per digest); selezioni → `kept`; scelte multiple → più nodi `kept`; varianti create con branch → video finali con percorso.
- Montaggi manuali senza workflow: diventano «Video finali importati» (`origin=migrated`). Si possono vedere in anteprima, confermare ed esportare; con «Modifica» generano nodi look/sound derivati.
- Note v1: archiviate in sola lettura (JSON nel workspace privato).

## 7. Piano di sviluppo parallelo

### 7.1 Fase 0 — Fondamenta (sequenziale; sblocca tutto il resto)

| ID | Deliverable | Dimensione |
|---|---|---|
| F0.1 | ADR in `DECISIONS.md`, sezione in `AGENTS.md`, questo piano | S (fatto in questo branch) |
| F0.2 | Schema `schemas/pausio-production-tree-v3.schema.json`, tipi Python (dataclass/TypedDict) e TypeScript (`studio_web/src/api/v3.ts`), test che verifica che enum e campi coincidano | M |
| F0.3 | Contratto HTTP e MCP con esempi richiesta/risposta ed errori (`docs/PRODUCTION_TREE_API.md`) | M |
| F0.4 | Fixture condivise: albero sintetico (3 take, 2 storie × 2 tagli × 2 grafiche × 2 suoni) in JSON per mock e test, più script FFmpeg per i media sintetici | M |
| F0.5 | Scaffolding anti-conflitto:<br>• moduli vuoti con interfacce;<br>• tabella di registrazione route `/api/v3` in un solo punto;<br>• sezione catalogo MCP v3;<br>• cartelle frontend;<br>• adapter mock dell'API sulle fixture;<br>• CI frontend (typecheck, build, Vitest) | M |

**M0 — contratti congelati:** F0 nel branch di integrazione. Da qui i contratti cambiano solo con una PR che aggiorna schema, tipi e fixture insieme.

### 7.2 Tracce parallele

| Traccia | Obiettivo | File posseduti | Dipende da | Fatto quando |
|---|---|---|---|---|
| **A · Dominio e store** | Nodi, stati, derivazioni, eventi/annulla, copertura, obsolescenza; validator per stadio estratti dal v2; migrazione v2→v3 | `production_tree.py`, `proposal_payloads.py`, `production_tree_store.py`, `production_migrate.py` | M0 | Unit test su catena degli stadi, immutabilità, concorrenza per nodo, assenza di invalidazione tra rami, brief/take obsoleti, migrazione idempotente su un DB v2 reale anonimo |
| **B · Servizio, composizione e coda** | `compose(path)`, cache per digest, video finali + `assembly` interno con percorso d'origine, coda render, conferma singola e multipla, export in coda; route `/api/v3` | `production_tree_service.py`, `render_queue.py`, `production_finals.py`, registrazione route | A (interfacce); M0 | Test HTTP: composizione identica al reducer, deduplica, annulla coda, conferma legata al digest, export multiplo, nessuna mutazione di tape non richiesta |
| **C · Generatori deterministici** | Tagli (refactor di `editorial_trials` + `speech_trials`: natural/balanced/tight, Silero/WebRTC, protezione parole); Suono (`sound_director` per intensità off/minimal/balanced/expressive, sottofondo sì/no); Grafica base (Minimale dal brand) | `proposal_generators.py` (+ refactor locale dei moduli sorgente) | M0 (solo schema) | Funzioni pure payload→proposte; test con media sintetici; nessuna parola verificata tagliata; FFmpeg E2E |
| **D · MCP e permessi** | Catalogo v3, dispatch, grant di progetto, conferma che non revoca, sola lettura sui confermati; docs `TOOL_CATALOG`, `CHATGPT_EDITOR_TRIAL`, `UI_MCP_PARITY`; riscrittura skill `pausio-ai-director` e skill di fase | `mcp_tool_catalog.py` (sezione v3), `local_mcp.py`, `session_access.py`, `montage_access.py` (grant), docs, `.agents/skills/*` | M0; B per l'integrazione | Test avversari del trust boundary (scope, stale, ID esterni, approve/export negati, revoca, quote); parità HTTP↔MCP sullo stesso albero; smoke con un client reale |
| **E · Fondamenta frontend** | Design system, AppShell, Home Progetti, Stepper, DirectorPill, QueueIndicator, Player9x16, client v3 con aggiornamenti live, adapter mock, Vitest | `studio_web/src/design/**`, `app/**`, `api/**`, `media/**` | M0 | **Prototipo navigabile sui mock (M1)**; viewport e tastiera verificati; nessuna dipendenza runtime nuova senza licenza approvata |
| **F · Schermate degli step** | F1 Girato + brief · F2 Storie · F3 Tagli · F4 Grafica · F5 Suono · F6 Esporta · F7 Mappa, menu progetto, Risorse | `features/<step>/**` (una cartella per sotto-traccia) | E (primitive + StageBoard) | Ogni step con tutti gli stati di §3.4, L1/L2 completi, test di componente; collegato prima ai mock, poi a B |
| **G · Editor (L3)** | G1 `TextCutEditor` (Storia e Tagli; unisce `CutReview` + `QuickCutDrawer`), G2 `LookEditor` (sottotitoli, elementi, inserti, inquadratura, chiusura), G3 `SoundEditor` (eventi, sottofondo, mix) | `editors/<nome>/**` | E (Player, Waveform, Timeline); B `/derive` (mockabile) | Ogni modifica produce una proposta derivata via `/derive`; parità con `pausio_derive_proposal`; tastiera completa |
| **H · Qualità** | Harness Playwright sulla nuova UI con backend reale e media sintetici, screenshot multi-viewport, a11y, test di parità UI↔MCP, gate Mac nativo | `tests/browser/v3/**`, `tests/test_production_*` | M0 (fixture); cresce con le altre tracce | Percorso completo Girato→Esporta con 2 video finali confermati insieme ed esportati; screenshot rivisti |
| **I · Rimozione legacy** | I1 inventario (§6) come checklist con link ai test; I2 `/capture` → upload v3; I3 via `/library` + notebook v1 + UI/tool v2; I4 via `/` v10 (`StudioWorkspace`, persistenza v10, tool v10, CLI `open`) + `migrate-legacy`; I5 pulizia docs, `AGENTS.md`, skill, test | file legacy elencati in §6 | I1, I2: M0. I3–I5: M5 + checklist verde | Nessuna funzione persa senza rinuncia approvata; suite completa verde; pacchetto wheel senza asset legacy |

### 7.3 Ondate e dipendenze

```
            ┌─► A ───────► B ───────────────┐
            ├─► C ──────────────────────────┤
F0 ─► M0 ───┼─► D (grant, catalogo) ──► D (tool, integrazione B)
            ├─► E ──► M1 ──► F1…F7 ─────────┤
            │              └► G1…G3 ────────┤
            ├─► H (fixture, harness) ─── continuo
            └─► I1, I2 ───────────────────── continuo
                                            ▼
            M2 Storie→Tagli reali ─► M3 Grafica+Suono ─► M4 Export multiplo
                                            ─► M5 Editor + checklist ─► I3–I5 ─► M6 Switch
```

| Ondata | Si avvia con | Tracce in parallelo |
|---|---|---|
| 1 | M0 | A · C · D (grant e catalogo) · E · H (harness) · I1 · I2 |
| 2 | Interfacce A + primitive E | B · F1 · F2 · F3 · D (tool) |
| 3 | B `/derive` + `/render` | F4 · F5 · F6 · F7 · G1 · G2 · G3 · integrazione C |
| 4 | M5 | H completa · I3 · I4 · I5 |

| Milestone | Cosa si può fare | Verifica |
|---|---|---|
| **M1** | Prototipo navigabile sui mock: tutti gli step a L1/L2, Mappa, Esporta | **Revisione UX con te** prima di collegare il backend |
| **M2** | Storie e Tagli reali: agente via MCP, autore in UI, generatore tagli | Parità HTTP↔MCP, Playwright |
| **M3** | Grafica e Suono reali, anteprime per percorso | Render reali, QC sottofondo |
| **M4** | Export multiplo: conferma singola e multipla, coda | Download verificati; gate Mac |
| **M5** | Editor L3 completi; checklist §6 verde | Audit di parità |
| **M6** | `/` serve la nuova app; legacy rimosso | Suite completa + pilota privato |

### 7.4 Regole per lavorare in parallelo

1. **Una worktree per traccia**, ramificata da `feature/production-tree`. Le PR sono piccole e vanno verso il branch di integrazione, non verso `main`.
2. **Contratti congelati dopo M0.** Una modifica a schema, tipi o fixture passa da una PR unica che li aggiorna insieme e avvisa le tracce.
3. **File posseduti** come in §7.2. I file condivisi «caldi» hanno un solo punto di registrazione creato in F0.5: tabella route, sezione catalogo MCP, `App` shell. Ognuno aggiunge una riga, mai blocchi intrecciati.
4. **Asset compilati.** Le PR di traccia **non** committano `src/pausio/studio_static/workflow/assets/*`; li ricompila un solo commit a ogni milestone. La CI verifica che la build passi. Così si evitano conflitti sui file con hash.
5. **Il frontend lavora sui mock** finché B non espone l'endpoint; poi cambia adapter senza toccare i componenti.
6. **Integrazione continua.** Rebase frequente, suite veloce a ogni PR e Playwright dalla milestone M2.
7. **Il v2 resta funzionante** fino a M6: nessuna correzione nuova sul v2, salvo bug che bloccano l'uso.

## 8. Test e gate

- **Ogni PR:**
  - `python -m unittest discover -s tests -v`, `python -m compileall -q src`, `python scripts/validate_skills.py`;
  - `npm run typecheck`, `npm run build` e Vitest in `studio_web`.
- **UI** (da M2): Playwright su `tests/browser/v3`, con screenshot e misure di layout a 1440/1024/768/390/320 px e al 200%, controllati a vista.
- **MCP:** test avversari del trust boundary e parità sullo stesso albero da UI e MCP. Lo smoke con un client reale è separato dal semplice elenco tool.
- **Media:** FFmpeg E2E su media sintetici per composizione, anteprime ed export. Ascolto e visione manuali dichiarati a parte.
- **Prima del merge su `main`:** gate Mac nativo sull'esatto commit (`.github/ci/local-test.sh`) e pilota privato.

## 9. Rischi e mitigazioni

| Rischio | Mitigazione |
|---|---|
| Esplosione di render senza limiti di prodotto | Render solo su richiesta, deduplica per digest, confronto su estratti, coda visibile e annullabile, nessun render automatico delle foglie |
| Grant di progetto più ampio | Test avversari, conferma/export/revoca solo umani, video confermati in sola lettura per l'agente, quote invariate, ADR |
| Funzioni perse con la rimozione | Checklist §6 vincolante (I1), rimozione solo da M5 |
| Conflitti di merge tra tracce | Scaffolding F0.5, file posseduti, asset compilati solo a milestone |
| UX che non convince a fine lavori | **M1 prototipo navigabile** rivisto con te prima di collegare il backend |
| Migrazione dati v2 imperfetta | Migrazione idempotente e non distruttiva, dati v2 intatti fino a I3, test su DB reale anonimizzato |
| Albero grande difficile da leggere | L1 mostra solo i percorsi portati avanti; Mappa su richiesta; scartate richiuse; filtri per storia |

## 10. Sequenza PR consigliata

1. **F0** — contratti, fixture, scaffolding (una PR per F0.2–F0.5).
2. **Ondata 1 in parallelo:** A1 dominio · C1 generatore tagli · D1 grant di progetto · E1 design system e shell · H1 harness · I1 checklist · I2 capture.
3. **E2** — prototipo navigabile → **revisione UX (M1)**.
4. **Ondata 2:** A2 migrazione · B1 composizione e route · B2 coda · D2 tool nucleo · F1 Girato · F2 Storie · F3 Tagli → **M2**.
5. **Ondata 3:** C2 suono + grafica base · F4 Grafica · F5 Suono · G1/G2/G3 · F7 Mappa → **M3**.
6. **B3 video finali e conferme · F6 Esporta · H2 percorso completo** → **M4**.
7. **Chiusura editor, checklist verde (M5)** → I3 · I4 · I5 → **M6**, poi merge su `main` dopo il gate Mac.
