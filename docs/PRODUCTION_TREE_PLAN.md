# Pausio vNext — Albero delle proposte

**Stato:** in esecuzione. Le decisioni di prodotto sono approvate (2026-12-28). **M6 (switch) fatto:** Studio v3 è servito su `/` e gli editor legacy sono stati rimossi (ADR «Switch to v3 at `/`»); le lacune residue sono nella [checklist di parità](PRODUCTION_TREE_PARITY_CHECKLIST.md).
**Branch di integrazione:** `feature/production-tree`.
**ADR:** [DECISIONS.md › Albero delle proposte v3](DECISIONS.md#adr--albero-delle-proposte-v3-accesso-di-progetto-e-rimozione-degli-editor-legacy).
**Sostituisce:** il modello di selezione e la UI di [SEQUENTIAL_EDITORIAL_STUDIO_PLAN.md](SEQUENTIAL_EDITORIAL_STUDIO_PLAN.md) (workflow v2). Il v2 è stato rimosso allo switch (M6).

---

## 0. Decisioni di partenza

| # | Decisione | Conseguenza nel piano |
|---|---|---|
| 1 | Nessun limite di prodotto su quante proposte creare o portare avanti. | Spariscono i tetti 4 storie / 1 ritmo per storia / 8 direzioni / 4 alternative per analisi. Restano solo limiti tecnici anti-abuso (dimensione payload, quote MCP, coda render), larghi e documentati. |
| 2 | Il suono (effetti e sottofondo) è uno step con proposte, come gli altri, l'ultimo prima dell'export. | Nuovo step **Suono** dopo Grafica. La regia sonora non gira più di nascosto dentro la materializzazione Video. |
| 3 | La conferma finale si può dare a un video alla volta o a più video insieme, a scelta. | Lo step **Esporta** offre «Conferma» per riga e «Conferma selezionati (n)» con dialog che elenca i video esatti. |
| 4 | L'accesso AI Director copre tutto il progetto. | Il grant passa da variante a progetto (sessione). Confermare un video non revoca l'accesso sugli altri rami. Serve una revisione del trust boundary (traccia D). |
| 5 | Gli editor legacy `/` (v10) e `/library` vengono rimossi. | `/workflow` diventa l'unica UI e viene servita su `/`. Prima della rimozione c'è un inventario di parità vincolante (traccia I). |
| 6 | **Le proposte le crea solo l'AI Director** (ad esempio ChatGPT collegato via MCP), in tutti gli step. Pausio non genera proposte. | Niente pulsanti «Genera» e nessun generatore automatico. Pausio fornisce evidenze (trascrizioni, parole, pause, VAD, frame, audio), valida e misura le proposte, le renderizza, conserva l'albero e raccoglie le **richieste dell'autore** da passare al Director. |
| 7 | Il Director può avviare l'export dei video **già confermati** dall'autore. | La conferma resta solo umana. L'export, legato al digest confermato, si può avviare da Studio o dal Director (`pausio_export_final_videos`). Il file resta in locale e nessun byte del video va al client. |

## 1. Obiettivo e principi

Dal girato a N video finali con un **albero di proposte**: per ogni proposta portata avanti l'AI Director crea nuove proposte nello step successivo, fino all'export. Autore (Studio) e Director (MCP) lavorano sullo stesso albero con le stesse operazioni, ciascuno nel suo ruolo.

1. **Un solo concetto: la proposta.** «Porta avanti» è una spunta, non un blocco. Spuntare o togliere una proposta non invalida le altre.
2. **Le proposte sono immutabili.** Modificare significa creare una proposta derivata («Derivata da …»). Così non ci sono cascate di invalidazione tra rami.
3. **Una sola interazione, ripetuta in ogni step.** Domanda, proposte raggruppate per percorso, spunta, continua.
4. **Progressive disclosure su tre livelli.** Decidere (L1), capire (L2), intervenire (L3). Vedi §3.2.
5. **Tre ruoli distinti.**
   - **Il Director** (agente via MCP) è il direttore artistico: legge le evidenze e crea tutte le proposte.
   - **Pausio** è lo strumento: fornisce evidenze, valida, misura, renderizza, conserva l'albero e non decide nulla.
   - **L'autore** sceglie, rifinisce e chiede al Director nuove proposte.
   - La UI rende evidente cosa aspetta chi: «tocca a te» oppure «tocca al Director».
6. **Il render costa.** Si renderizza su richiesta, si deduplica per digest e si confronta prima sugli estratti (apertura, momento chiave, chiusura).
7. **La conferma resta umana.** L'agente non può confermare né revocare. Può avviare l'export solo dei video che l'autore ha già confermato, con lo stesso digest.

## 2. Glossario (UI in italiano)

| In UI | Significato | Nel codice |
|---|---|---|
| Progetto | Una sessione con i suoi video sorgente | `session` |
| Girato | I video importati | `takes` |
| Proposta | Un nodo dell'albero in uno step | `node` |
| Porta avanti / Scarta | Stato della proposta | `status: kept / discarded` |
| Percorso | Catena Storia › Taglio › Grafica › Suono | `path` |
| Video finale | Percorso completo, pronto per conferma ed export | `final` (+ `assembly` interno) |
| Conferma / Esporta | La conferma è solo umana; l'export di un video confermato lo avvia l'autore o il Director | `approve` / `export` |

Parole **vietate** in UI: variante, analisi, lock, selezione bloccata, materializza, by_source, revisione (salvo nei dettagli tecnici).

**Step:** `0 Girato · 1 Storie · 2 Tagli · 3 Grafica · 4 Suono · 5 Esporta`

Ogni step risponde a una sola domanda, scritta come titolo della schermata:

| Step | Domanda | Cosa propone il Director | Cosa fornisce Pausio |
|---|---|---|---|
| Girato | «Il materiale è pronto?» | — | Preparazione (proxy, trascrizione, controllo audio) avviata dall'autore o dal Director |
| Storie | «Quale storia raccontiamo?» | Storie: frasi scelte dai take, ordine, motivo, esclusioni | Trascrizioni con tempi parola, copertura dei take, durata e testo ricomposto dalle parole reali |
| Tagli | «Che ritmo diamo a ogni storia?» | Tagli e ritmo dentro ogni storia | Evidenze di pausa (VAD Silero/WebRTC, parole protette, bordi a rischio, finestre d'ascolto); misura secondi tolti e raccordi; rifiuta tagli dentro parole verificate |
| Grafica | «Che aspetto ha?» | Direzione, sottotitoli, elementi grafici, testi, chiusura | Catalogo di brand, scene e HyperFrames; applica i token del brand; render e controllo di layout |
| Suono | «Come suona?» | Sottofondo, effetti, intensità, mix | Libreria suoni e ascolto; aiuto al piazzamento sul tempo d'uscita (`plan_sound_direction`, usato dal Director); QC sottofondo vs parlato |
| Esporta | «Quali video esporti?» | Legge prontezza e QC; può avviare l'export dei video già confermati | Anteprime, controllo qualità, coda export; conferma solo umana |

## 3. Esperienza utente

### 3.1 Architettura delle informazioni

```
Home · Progetti ──► Progetto
                     ├─ Header: nome · stato salvataggio · AI Director (attività, richieste aperte) · coda render · menu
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
| **L2 · Capire** | Valutare una proposta | Player unico 9:16 con Originale/Proposta, motivo completo e compromessi del Director, contenuto specifico dello step (testo, raccordi, momenti grafici, eventi sonori), confronto A/B su richiesta, **«Chiedi una nuova versione al Director»** con nota | Clic sulla card (pannello laterale; su mobile, foglio a schermo intero) |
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
│ Che ritmo diamo a ogni storia?                          Chiedi al Director… │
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

**Step in attesa del Director (es. Grafica appena dopo aver portato avanti i tagli)**

```
│ Che aspetto ha?                                                              │
│ ┌──────────────────────────────────────────────────────────────────────────┐ │
│ │ ⏳ Tocca al Director: 3 tagli aspettano proposte grafiche                 │ │
│ │ Richiesta inviata 2 min fa · Director attivo 40 s fa                      │ │
│ │ [Copia il messaggio per la chat]        ▸ Aggiungi indicazioni             │ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
│ Storia A › Naturale            in attesa                                     │
│ Storia A › Bilanciato          in attesa                                     │
│ Storia B › Bilanciato          2 proposte arrivate ✓                         │
```

**Chiedi al Director (dialog, da un gruppo o da una card)**

```
┌ Chiedi al Director ─────────────────────────────────────────┐
│ Per: Storia A › Naturale                                     │
│ ( ) Nuove proposte   (•) Una nuova versione di «Minimale»    │
│ Indicazioni: [ più contrasto sui numeri, niente zoom      ]  │
│ Suggerimenti rapidi: Più corto · Più sobrio · Più dinamico   │
│                         [Annulla]  [Invia richiesta]         │
└──────────────────────────────────────────────────────────────┘
→ la richiesta resta in Pausio (il Director la legge da MCP) e il
  messaggio pronto da incollare in chat viene copiato negli appunti.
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
│ ☑ A · Naturale · Didattico · Dinamico       0:52  Senza anteprima    [Crea anteprima]│
│ ☐ B · Bilanciato · Minimale · Senza suoni   0:44  Esportato ✓        [Scarica]     │
│ ▸ Controllo qualità (2 avvisi)                                               │
├──────────────────────────────────────────────────────────────────────────────┤
│ 2 selezionati          [Crea anteprime]     [Conferma ed esporta (2)…]       │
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
- **Aggiornamenti live.** Le proposte del Director appaiono da sole: toast «3 nuove proposte dall'AI Director · Mostra».
- **Richieste al Director.** Pausio non può scrivere nella chat, quindi l'autore lascia una richiesta in Pausio:
  - la richiesta è legata a un percorso o a una proposta;
  - tipi: nuove proposte o una nuova versione di una proposta, con indicazioni libere e suggerimenti rapidi;
  - nello stesso momento Pausio copia negli appunti il messaggio da incollare in chat.
  - Il Director legge le richieste aperte da MCP e risponde pubblicando proposte collegate. La richiesta si chiude da sola e la UI mostra «Risposta arrivata».
  - Portare avanti una proposta crea in automatico la richiesta per lo step successivo, che si può disattivare nel menu progetto.
- **«Tocca a te» / «Tocca al Director».** Ogni step e ogni gruppo mostra chi deve agire. La pillola AI Director mostra l'ultima attività («attivo 40 s fa», «non collegato») e il numero di richieste aperte.
- **Stati sempre progettati.** Ogni step ha questi stati, con copy dedicato:
  - Director non collegato (come collegarlo, «Copia istruzioni»);
  - in attesa del Director (richiesta aperta, «Copia il messaggio per la chat»);
  - render o preparazione in corso (progresso reale);
  - proposte pronte da valutare;
  - creato con un brief precedente (informativo, non bloccante);
  - errore (con «Riprova» e cosa fare).
- **Tastiera.** `J`/`K` scorrono le card, `Spazio` porta avanti, `Invio` apre il dettaglio, `Esc` chiude, `[`/`]` cambiano step. I tasti non scattano mentre si scrive.
- **Export avviato dal Director.** In Esporta la riga mostra «In esportazione · avviato dal Director», poi una notifica «Pronto da scaricare». Il download resta in Studio.
- **AI Director.** È una pillola nell'header; il menu spiega cosa può fare («leggere le evidenze, proporre, vedere e ascoltare anteprime su tutto il progetto, esportare i video che hai già confermato; non può confermare»). Contiene «Copia istruzioni per la chat» e «Revoca».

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
| `SmartMix`, `SoundQuality` | Dentro `SoundEditor` / QC di Esporta |
| `SoundDirection` (piano automatico dalla UI) | **Rimosso dalla UI**: `plan_sound_direction` resta uno strumento del Director via MCP |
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
| `proposal_nodes_v3` | `node_id` PK, `session`, `stage` ∈ {story, cut, look, sound}, `parent_id` (NULL solo per story), `derived_from` (NULL o nodo fratello), `origin` ∈ {director, author, migrated}, `actor` ∈ {mcp, studio} (assegnato dal server), `answers_request_id`, `title`, `rank`, `recommended`, `payload_json`, `payload_digest`, `brief_fp`, `takes_fp`, `status` ∈ {proposed, kept, discarded}, `status_version`, `created_at` |
| `director_requests_v3` | `request_id` PK, `session`, `stage`, `target` (nodo genitore o proposta da variare), `kind` ∈ {proposals, variant}, `note` (limitata), `status` ∈ {open, answered, cancelled}, `answered_by[]`, `created_at`, `updated_at` |
| `proposal_events_v3` | Log append-only: creazione, cambio stato, derivazione, conferma, export, con `actor` e `seq`. Serve per l'audit e per «Annulla». |
| `final_videos_v3` | `leaf_node_id` PK (nodo sound), `session`, `assembly_variant` (interno, nascosto in UI), `composed_digest`, `approved_digest`, `approved_at`, `export_digest`, `export_status` |

Cascata su `assemblies`/`sessions` come oggi; permessi 0600/0700.

### 4.2 Invarianti

- Catena degli stadi: story → cut → look → sound. Il nodo sound è sempre la foglia. Per esportare senza suoni aggiunti, il Director propone «Senza suoni» oppure l'autore usa l'azione rapida «Esporta senza suoni aggiunti», che crea una proposta vuota con `origin=author`. Pausio non la crea da solo.
- Pausio non crea mai nodi in autonomia. I nodi nascono da `propose` (Director), da `derive` (modifica dell'autore o del Director su una proposta esistente) o dalla migrazione.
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
| `GET /api/v3/requests` · `POST /api/v3/requests` · `POST /api/v3/requests/cancel` | Richieste dell'autore al Director (con testo pronto per la chat) |
| `POST /api/v3/status` | Porta avanti / scarta / ripristina uno o più nodi |
| `POST /api/v3/derive` | Crea una proposta derivata da una modifica tipizzata |
| `POST /api/v3/render` · `GET /api/v3/queue` · `POST /api/v3/queue/cancel` | Anteprime ed estratti |
| `POST /api/v3/undo` | Annulla l'ultima azione sull'albero dell'autore |
| `POST /api/v3/finals/approve` | **Solo umano** (Origin esatto obbligatorio); uno o più video, con digest |
| `POST /api/v3/finals/export` · `GET /api/v3/finals/download` | Export in coda dei soli video confermati, al digest confermato (stesso servizio di `pausio_export_final_videos`); download solo da Studio |

### 5.2 MCP

**Regola: consolidare senza perdere capacità.** Il Director deve poter analizzare tutto ciò che gli serve per le decisioni di direzione artistica. Si tolgono solo tre tipi di tool:
- quelli che agiscono sull'editor v10 `/`, che viene rimosso;
- quelli del vecchio processo v1/v2, sostituiti dall'albero;
- i doppioni esatti.

Ogni capacità dei 69 tool di oggi ha una destinazione nell'[Appendice A](#appendice-a--mappatura-dei-69-tool-mcp-attuali). Un test fallisce se un tool sparisce senza mappatura. Il numero finale (circa 35) è una conseguenza, non un obiettivo.

**Albero e decisioni (nuovi)**

| Tool | Scopo |
|---|---|
| `pausio_get_overview` | Take e preparazione, brief, copertura, catalogo asset del progetto, albero riassunto, **richieste aperte dell'autore**, cosa manca per ogni percorso, video finali, coda |
| `pausio_save_brief` | Brief di progetto |
| `pausio_propose` | `stage`, `parent_id`, `proposals[]` (+ `coverage` per story), `answers_request_id?`, `dry_run` con gli stessi errori indicizzati di `validate_montage_edits`. Il server calcola le metriche e rifiuta ciò che viola i vincoli |
| `pausio_derive_proposal` | Stesse modifiche tipizzate dell'editor UI (taglio, velocità, ripristino, testo sottotitoli, comandi). Accetta più proposte insieme, ad esempio per applicare un brand a tutte le proposte grafiche |
| `pausio_set_proposal_status` | Porta avanti / scarta / ripristina più nodi, con motivo e verdetto. Sostituisce il registro esperimenti |
| `pausio_get_proposal` | Sezioni a richiesta: timeline composta, parole sul tempo d'uscita, metriche, evidenze, anteprime disponibili |
| `pausio_compare_proposals` | Le misure di `compare_montage_drafts` (durata, clip, raccordi, parole tagliate, sottotitoli, problemi, loudness, istanti corrispondenti) tra **due proposte qualsiasi, anche di rami diversi**; `record` salva il confronto sulla proposta |
| `pausio_render_proposals` | Estratti o anteprime di più nodi, anche non ancora portati avanti |
| `pausio_get_job` | Unico stato job e coda |
| `pausio_get_proposal_frame` | Frame reale o contact sheet di una proposta renderizzata |
| `pausio_get_proposal_audio` | Audio reale (0,5–6 s) di una proposta renderizzata |
| `pausio_export_final_videos` | Avvia l'export (1080×1920) di uno o più video finali **già confermati** dall'autore e invariati; non conferma, non restituisce byte |

**Analisi e osservazione (restano, estese all'albero)**

| Tool | Scopo |
|---|---|
| `pausio_list_sessions`, `pausio_list_takes` | Come oggi |
| `pausio_get_take_evidence` | Metriche audio e trascrizione con parole; ora **più take per chiamata** |
| `pausio_prepare_takes` | Un solo tool con tipo, risoluzione proxy, lingua e modello; assorbe `prepare_take_proxies` e `prepare_take_transcripts` |
| `pausio_get_take_frame`, `pausio_get_take_audio` | Frame e audio del girato al tempo sorgente |
| `pausio_prepare_samples`, `pausio_list_shared_samples`, `pausio_read_shared_sample` | Campionamento **in batch** (più finestre per volta, frame e audio) sotto il grant di progetto, senza consenso separato |
| `pausio_get_evidence` | Evidenze per costruire una proposta su un nodo genitore. Sono di sola lettura e non diventano mai modifiche automatiche:<br>• **cut**: pause candidate per profilo VAD, parole protette, risparmio grezzo e protetto da ASR, bordi a rischio, finestre d'ascolto (oggi ramo clip di `analyze_montage_pauses`);<br>• **look**: momenti chiave, spazio libero, punti di movimento (oggi `suggest_montage_visual_fx`/`suggest_visual_fx`), numeri, nomi di file e passaggi pratici letti nei sottotitoli (oggi `suggest_editorial`);<br>• **sound**: eventi e livelli del parlato sul tempo d'uscita |
| `pausio_analyze_montage_pauses` | Benchmark VAD a sette impostazioni sui take interi |
| `pausio_analyze_montage_face` | Inquadratura stabile su una proposta |
| `pausio_get_readiness` | Oggi `get_montage_readiness`, ma su **qualsiasi proposta renderizzata** o video finale: leggibilità e raggruppamento sottotitoli, loudness, frame neri o congelati, sovrapposizioni, integrità del parlato |
| `pausio_check_sound_quality` | Su qualsiasi proposta suono |
| `pausio_get_brand_kit` | **Nuovo**: profili brand, compresi quelli personalizzati, oggi invisibili via MCP |

**Risorse creative (restano):**
- `get_scene_templates`, `generate_hyperframes_asset`;
- `import_montage_asset`;
- `get_sound_library`, `sync_sound_library`, `audition_brand_sound`;
- `plan_sound_direction`, riferito a un nodo look: aiuto al piazzamento che il Director usa per costruire la sua proposta.

**Meta:** `get_capabilities`.

I nomi definitivi si fissano in F0.3. Si tengono i nomi attuali dove la semantica non cambia.

**Capacità che oggi mancano al Director e che il piano aggiunge:**
- confronto misurato tra rami diversi;
- anteprima e osservazione di una proposta non applicata (oggi solo in Studio);
- lettura delle richieste dell'autore;
- brand kit personalizzati;
- trascrizioni di più take in una chiamata;
- parole sul tempo d'uscita di una proposta.

**Transizione.** I tool attuali restano attivi fino a M6, perché il v2 funziona fino allo switch. Prima di rimuoverli, ChatGPT reale fa una sessione completa di direzione artistica usando **solo** il nuovo catalogo: storie da più take, tagli, grafica, suono, confronti e QC. Ogni lacuna trovata blocca la rimozione.

**Permessi.**
- Un grant AI Director **di progetto**: tutte le proposte e tutti i video finali della sessione.
- Resta auto-attivato su loopback per policy del proprietario e revocabile per progetto.
- L'agente non può confermare, revocare o ampliarsi il grant.
- Può avviare l'export solo di video confermati dall'autore e invariati (stesso `approved_digest`). Il file resta in locale e il download avviene solo da Studio; nessun byte del video va al client.
- Un video confermato è in sola lettura per l'agente. Il grant resta attivo sul resto.
- Le quote orarie e al minuto attuali restano.

## 6. Rimozione legacy: inventario di parità

Nessuna rimozione prima che ogni riga abbia una destinazione implementata e testata, o una rinuncia esplicita approvata.

| Funzione oggi (`/library`, `/`) | Destinazione | Livello |
|---|---|---|
| Import take, preparazione batch, riprendi/annulla | Girato | L1 |
| Svuota proxy, dati locali | Menu progetto › Dati locali | L3 |
| Taglio, trim, split, velocità, estratto | Tagli › Modifica (`TextCutEditor`) | L3 |
| Benchmark VAD, analisi pause | Evidenze per il Director (`pausio_get_evidence`); per l'autore in Tagli › «Dettagli tecnici» | L3 |
| Suggerimenti automatici (Regia assistita, Visual FX auto) | **Tolti dalla UI dell'autore**; per il Director restano come evidenze grafiche in `pausio_get_evidence` (look) | — |
| Sottotitoli: genera, correggi, raggruppa, enfasi | Li crea il Director dentro la proposta grafica; l'autore li corregge in Grafica › Modifica › Sottotitoli | L3 |
| Profili stile e brand | Direzione in Grafica (L1); Risorse › Brand kit | L1/L3 |
| Scene, ricette, template, HyperFrames | Grafica › Modifica › Elementi | L3 |
| Immagini/video B-roll (composition upload) | Grafica › Modifica › Inserti | L3 |
| Visual FX/zoom, reframe | Grafica › Modifica › Inquadratura | L3 |
| Master audio, gain clip, voice-over, mixer | Suono › Modifica › Mix | L3 |
| Import audio | Suono › Modifica › Importa | L3 |
| Prontezza, contact sheet, QC segnale/visivo | Esporta › Controllo qualità (autore); `pausio_get_readiness` e contact sheet su qualsiasi proposta (Director) | L2 |
| Confronto bozze ed esperimenti | Confronto A/B tra proposte | L2 |
| Import/export progetto portabile | Menu progetto | L3 |
| Duplica variante | Deriva proposta / percorso | L2 |
| Editor comandi, dry-run, descrittori | **Rimosso dalla UI** (dry-run resta via `pausio_propose`) | — |
| Evidence pack, condivisione campioni | **Tolto dalla UI**; per il Director resta come campionamento in batch (`prepare_samples` / `read_shared_sample`) sotto il grant di progetto | — |
| Proposte agente in modalità proposta; grant ristretti | **Rimosso** (le proposte agente sono nodi; un solo grant) | — |
| Notebook editoriale v1, trial di ritmo natural/balanced/tight | **Rimosso** (sostituito da Storie e Tagli proposti dal Director); il codice VAD e di protezione parole confluisce in `pausio_get_evidence` | — |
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
| F0.2 ✅ | Schema `schemas/pausio-production-tree-v3.schema.json`, tipi Python (dataclass/TypedDict) e TypeScript (`studio_web/src/api/v3.ts`), test che verifica che enum e campi coincidano | M |
| F0.3 ✅ | Contratto HTTP e MCP con esempi richiesta/risposta ed errori (`docs/PRODUCTION_TREE_API.md`) | M |
| F0.4 ◐ | Fixture condivise (albero demo fatto; media sintetici e Director simulato nella traccia H):<br>• albero sintetico (3 take, 2 storie × 2 tagli × 2 grafiche × 2 suoni) in JSON per mock e test;<br>• script FFmpeg per i media sintetici;<br>• **Director simulato**: script di test che recita il ruolo dell'agente via MCP con proposte scritte a mano. Serve a sviluppare UI e test senza un vero ChatGPT ed è dichiarato come strumento di test, mai come funzione di prodotto | M |
| F0.5 ✅ | Scaffolding anti-conflitto:<br>• moduli vuoti con interfacce;<br>• tabella di registrazione route `/api/v3` in un solo punto;<br>• sezione catalogo MCP v3;<br>• cartelle frontend;<br>• adapter mock dell'API sulle fixture;<br>• CI frontend (typecheck, build, Vitest) | M |

**M0 — contratti congelati:** F0 nel branch di integrazione. Da qui i contratti cambiano solo con una PR che aggiorna schema, tipi e fixture insieme.

### 7.2 Tracce parallele

| Traccia | Obiettivo | File posseduti | Dipende da | Fatto quando |
|---|---|---|---|---|
| **A · Dominio e store** | Nodi, stati, derivazioni, eventi/annulla, copertura, obsolescenza; **richieste al Director** (apertura, risposta, chiusura); validator per stadio estratti dal v2; migrazione v2→v3 | `production_tree.py`, `proposal_payloads.py`, `proposal_metrics.py`, `production_tree_store.py`, `production_tree_ops.py`, `production_requests.py`, `production_migrate.py` | M0 | Unit test su catena degli stadi, immutabilità, concorrenza per nodo, assenza di invalidazione tra rami, brief/take obsoleti, ciclo di vita delle richieste, nessun nodo creato senza `propose`/`derive`, migrazione idempotente su un DB v2 reale anonimo |
| **B · Servizio, composizione e coda** | `compose(path)`, cache per digest, video finali + `assembly` interno con percorso d'origine, coda render, conferma singola e multipla, export in coda; route `/api/v3` | `production_render.py`, `render_queue.py`, `production_finals.py` (la facciata `production_tree_service.py` e la tabella route `studio_v3_routes.py` sono di F0 e non si toccano) | A (interfacce); M0 | Test HTTP: composizione identica al reducer, deduplica, annulla coda, conferma legata al digest, export multiplo, nessuna mutazione di tape non richiesta |
| **C · Evidenze e validazione** | Evidenze di sola lettura per nodo genitore:<br>• **cut**: VAD Silero/WebRTC, parole protette, bordi a rischio, finestre d'ascolto. Si riusa il codice di `pause_evidence`, `speech_trials`, `speech_integrity` ed `editorial_trials`, togliendo la generazione di proposte;<br>• **look**: momenti chiave e spazio libero;<br>• **sound**: eventi e livelli del parlato; `plan_sound_direction` riferito a un nodo.<br>Metriche e validazione lato server per ogni stadio: `cut_review` esteso, nessun taglio dentro parole verificate, QC sottofondo | `production_evidence.py` (+ refactor locale dei moduli sorgente; le metriche delle proposte sono della traccia A) | M0 (solo schema) | Funzioni pure o di sola lettura; nessuna funzione crea proposte; test con media sintetici; FFmpeg E2E; limiti di dimensione delle risposte |
| **D · MCP, permessi e playbook del Director** | Catalogo v3 secondo §5.2 e Appendice A, con **test di non regressione delle capacità** (nessun tool rimosso senza mappatura), dispatch, grant di progetto, conferma che non revoca, sola lettura sui confermati, **ultima attività del Director** esposta alla UI; testo pronto per la chat per richieste e prossimi passi; riscrittura della skill `pausio-ai-director` e delle skill di fase come **playbook** del direttore artistico (leggere evidenze → proporre → renderizzare e osservare → rispondere alle richieste); docs `TOOL_CATALOG`, `CHATGPT_EDITOR_TRIAL`, `UI_MCP_PARITY` | `mcp_tool_catalog.py` (sezione v3), `local_mcp.py`, `session_access.py`, `montage_access.py` (grant), docs, `.agents/skills/*` | M0; B per l'integrazione | Test avversari del trust boundary (scope, stale, ID esterni, conferma negata, export negato su video non confermati o cambiati dopo la conferma, revoca, quote); parità HTTP↔MCP sullo stesso albero; **smoke con ChatGPT reale** che percorre Storie→Esporta rispondendo a una richiesta dell'autore; prima di I3/I4, sessione completa di direzione artistica con il solo catalogo nuovo |
| **E · Fondamenta frontend** | Design system, AppShell, Home Progetti, Stepper, DirectorPill (attività e richieste), QueueIndicator, Player9x16, **flusso «Chiedi al Director»** (dialog, copia per la chat, stato richiesta), client v3 con aggiornamenti live, adapter mock, Vitest | `studio_web/src/design/**`, `app/**`, `api/**`, `media/**`, `features/director/**` | M0 | **Prototipo navigabile sui mock (M1)**, compreso l'arrivo simulato di proposte; viewport e tastiera verificati; nessuna dipendenza runtime nuova senza licenza approvata |
| **F · Schermate degli step** | F1 Girato + brief · F2 Storie · F3 Tagli · F4 Grafica · F5 Suono · F6 Esporta · F7 Mappa, menu progetto, Risorse | `features/<step>/**` (una cartella per sotto-traccia) | E (primitive + StageBoard) | Ogni step con tutti gli stati di §3.4, «tocca a te / tocca al Director» sempre chiaro, L1/L2 completi, test di componente; collegato prima ai mock, poi a B |
| **G · Editor (L3)** | G1 `TextCutEditor` (Storia e Tagli; unisce `CutReview` + `QuickCutDrawer`), G2 `LookEditor` (sottotitoli, elementi, inserti, inquadratura, chiusura), G3 `SoundEditor` (eventi, sottofondo, mix) | `editors/<nome>/**` | E (Player, Waveform, Timeline); B `/derive` (mockabile) | Ogni modifica produce una proposta derivata via `/derive`; parità con `pausio_derive_proposal`; tastiera completa |
| **H · Qualità** | Harness Playwright sulla nuova UI con backend reale, media sintetici e **Director simulato** via MCP; screenshot multi-viewport; a11y; test di parità UI↔MCP; gate Mac nativo | `tests/browser/v3/**`, `tests/test_production_*`, `tests/fixtures/director_sim/**` | M0 (fixture); cresce con le altre tracce | Percorso completo Girato→Esporta con richieste dell'autore e risposte del Director simulato, 2 video finali confermati insieme ed esportati; screenshot rivisti |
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
| 3 | B `/derive` + `/render` | F4 · F5 · F6 · F7 · G1 · G2 · G3 · C (evidenze look e sound) |
| 4 | M5 | H completa · I3 · I4 · I5 |

| Milestone | Cosa si può fare | Verifica |
|---|---|---|
| **M1** | Prototipo navigabile sui mock: tutti gli step a L1/L2, Mappa, Esporta, «Chiedi al Director» con risposte simulate | **Revisione UX con te** prima di collegare il backend |
| **M2** | Storie e Tagli reali: il Director propone via MCP usando le evidenze; l'autore sceglie e chiede varianti in UI | Parità HTTP↔MCP, Playwright con Director simulato, primo smoke con ChatGPT |
| **M3** | Grafica e Suono reali proposti dal Director, anteprime per percorso | Render reali, QC sottofondo |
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
| Grant di progetto più ampio | Test avversari, conferma e revoca solo umane, export dell'agente solo su video confermati e invariati, video confermati in sola lettura per l'agente, quote invariate, ADR |
| Funzioni perse con la rimozione | Checklist §6 vincolante (I1), rimozione solo da M5 |
| Conflitti di merge tra tracce | Scaffolding F0.5, file posseduti, asset compilati solo a milestone |
| UX che non convince a fine lavori | **M1 prototipo navigabile** rivisto con te prima di collegare il backend |
| Migrazione dati v2 imperfetta | Migrazione idempotente e non distruttiva, dati v2 intatti fino a I3, test su DB reale anonimizzato |
| Albero grande difficile da leggere | L1 mostra solo i percorsi portati avanti; Mappa su richiesta; scartate richiuse; filtri per storia |
| Il Director non risponde o non è collegato | Stato «Tocca al Director» sempre visibile con ultima attività; richieste persistenti che il Director ritrova in `pausio_get_overview` anche da una nuova chat; «Copia il messaggio per la chat»; l'autore può sempre derivare a mano dalle proposte esistenti |
| Proposte del Director costose da costruire (molti ms scritti a mano) | `pausio_get_evidence` per nodo, metriche calcolate dal server, `dry_run` con errori puntuali, letture in batch; playbook nelle skill |
| Sviluppo e test dipendenti da un agente reale | Director simulato (F0.4) per UI e CI; smoke con ChatGPT reale solo alle milestone |

## 10. Sequenza PR consigliata

1. **F0** — contratti, fixture, scaffolding (una PR per F0.2–F0.5).
2. **Ondata 1 in parallelo:** A1 dominio e richieste · C1 evidenze tagli · D1 grant di progetto · E1 design system e shell · H1 harness e Director simulato · I1 checklist · I2 capture.
3. **E2** — prototipo navigabile → **revisione UX (M1)**.
4. **Ondata 2:** A2 migrazione · B1 composizione e route · B2 coda · D2 tool nucleo · F1 Girato · F2 Storie · F3 Tagli → **M2**.
5. **Ondata 3:** C2 evidenze grafica e suono · D3 playbook del Director · F4 Grafica · F5 Suono · G1/G2/G3 · F7 Mappa → **M3**.
6. **B3 video finali e conferme · F6 Esporta · H2 percorso completo** → **M4**.
7. **Chiusura editor, checklist verde (M5)** → I3 · I4 · I5 → **M6**, poi merge su `main` dopo il gate Mac.

## Appendice A — Mappatura dei 69 tool MCP attuali

Legenda:
- **Resta**: invariato o esteso.
- **→ X**: la capacità passa al tool X.

Nessuna capacità viene persa.

**Sessione e take (7)**

| Tool attuale | Destino |
|---|---|
| `list_sessions` | Resta |
| `list_takes` | Resta (assorbe `get_batch_status`) |
| `get_take_evidence` | Resta, più take per chiamata (assorbe `get_transcript`) |
| `prepare_takes` | Resta, con risoluzione, lingua e modello |
| `prepare_take_proxies` | → `prepare_takes` |
| `prepare_take_transcripts` | → `prepare_takes` |
| `prepare_samples` | Resta (batch, grant di progetto) |

**Montaggio v11 (39)**

| Tool attuale | Destino |
|---|---|
| `check_sound_quality` | Resta, su qualsiasi proposta suono |
| `plan_sound_direction` | Resta, su un nodo look |
| `get_sound_library` · `sync_sound_library` · `audition_brand_sound` | Restano |
| `save_sound_profile` | → impostazioni nel payload della proposta suono; default di progetto nel brand kit |
| `get_montage` | → `get_proposal` (timeline composta) e `get_overview` (catalogo asset) |
| `stage_montage_edits` | → `propose` (ogni proposta è già in revisione dell'autore) |
| `apply_montage_edits` | → `derive_proposal` con comandi tipizzati |
| `validate_montage_edits` | → `dry_run` di `propose` / `derive_proposal`, stessi errori indicizzati |
| `get_take_frame` · `get_take_audio` | Restano |
| `import_montage_asset` · `generate_hyperframes_asset` | Restano |
| `suggest_montage_visual_fx` | → `get_evidence` (look) |
| `analyze_montage_pauses` | Resta per il benchmark sui take; ramo clip → `get_evidence` (cut) |
| `analyze_montage_face` | Resta, su una proposta |
| `prepare_montage_preview` | → `render_proposals` |
| `get_montage_frame` · `get_montage_audio` | → `get_proposal_frame` (contact sheet incluso) · `get_proposal_audio` |
| `get_montage_job` | → `get_job` |
| `get_montage_readiness` | → `get_readiness`, su qualsiasi proposta o video finale |
| `compare_montage_drafts` | → `compare_proposals`, anche tra rami diversi |
| `record_montage_experiment` | → verdetto con misure in `set_proposal_status` / `compare_proposals` con `record` |
| `generate_editorial_trials` | → il Director propone i ritmi come proposte di taglio, li renderizza e li confronta |
| `get_editorial_plan` · `get_editorial_workflow` | → `get_overview` |
| `save_editorial_step` | → brief + motivazioni e verdetti sulle proposte |
| `save_editorial_brief` | → `save_brief` |
| `save_editorial_analysis` | → `propose` |
| `get_editorial_alternative` | → `get_proposal` |
| `select_editorial_alternative` | → `set_proposal_status` |
| `apply_editorial_selection` | Non serve più: il percorso si compone da solo |
| `branch_editorial_choices` | Non serve più: ogni percorso portato avanti è già un ramo |
| `restore_editorial_analysis` | → `set_proposal_status` (ripristina) |
| `apply_editorial_brand` | → `derive_proposal` su più proposte con un brand |
| `list_variants` | → `get_overview` (video finali) |
| `create_variant` | → `propose` di una nuova storia |
| `duplicate_variant` | → `derive_proposal` |

**Editor v10 `/` (23), che viene rimosso**

| Tool attuale | Destino |
|---|---|
| `get_capabilities` · `get_scene_templates` | Restano |
| `list_shared_samples` · `read_shared_sample` | Restano (batch) |
| `get_project` | → `get_proposal` |
| `get_transcript` | → `get_take_evidence` |
| `list_assets` | → `get_overview` (catalogo asset) |
| `import_image` · `import_audio` | → `import_montage_asset` + comando nella proposta grafica o suono |
| `place_existing_image` · `place_existing_audio` | → comando `image.overlay.add` / `audio.add` nella proposta |
| `get_visual_context` · `get_audio_context` | → `get_take_frame` / `get_proposal_frame` · `get_take_audio` / `get_proposal_audio` |
| `get_batch_status` · `get_job_status` | → `list_takes` · `get_job` |
| `suggest_visual_fx` · `suggest_editorial` | → `get_evidence` (look) |
| `apply_command` | → `derive_proposal` |
| `start_pause_analysis` | → `get_evidence` (cut) / `analyze_montage_pauses` |
| `start_transcription` | → `prepare_takes` |
| `render_preview` · `preview_range` | → `render_proposals` |
| `render_approved_video` | → `pausio_export_final_videos`: il Director avvia l'export di uno o più video **già confermati** dall'autore (decisione 7) |
