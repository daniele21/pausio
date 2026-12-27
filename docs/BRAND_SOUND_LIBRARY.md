# Moltisanti Signature | Libreria sonora

## M1 · Catalogo e cache

Apri Brand Kit anche senza progetto. Il catalogo incluso contiene 75 voci. Il contatore indica quanti WAV sono pronti per ascolto e montaggio. In Google Drive per desktop rendi disponibile offline la cartella **05 — Video Assets** mantenendo le sottocartelle originali. Su macOS, nell'ambiente di Pausio, avvia Studio così

```bash
export PAUSIO_DRIVE_VIDEO_ASSETS="$(osascript -e 'POSIX path of (choose folder with prompt "Seleziona 05 — Video Assets")')"
pausio studio
```

Per gli avvii successivi mantieni la variabile nel tuo ambiente locale. Solo l'operatore sceglie la radice. Studio controlla i file all'avvio e su richiesta con **Sincronizza da Drive**. La cache è comune alle sessioni della stessa libreria. I file validi restano utilizzabili offline. Se il conteggio è incompleto, verifica la disponibilità locale e i nomi originali e ripeti la sincronizzazione. Una versione diversa del WAV richiede una revisione del manifesto con nuovo SHA-256. Verifica i diritti prima della pubblicazione.

Gli asset personali restano separati. Nessun tetto numerico per l'import. Restano i controlli per file e i limiti dei singoli job di analisi.

## M2 · Preferenze della variante

Scegli una variante e apri il pannello audio. Configura profilo e intensità, poi seleziona per ciascun evento auto, disattivato o una traccia compatibile. Regola guadagno e offset. Le 22 scelte comprendono musica, post-hook, riser, risposta AI, firme A/B e 16 eventi grafici. Salva e ricarica in caso di conflitto di versione.

Con accesso Director all'intera sessione usa questi strumenti con scope e variante.

1. `pausio_get_sound_library` restituisce catalogo, stato, impostazioni, versione e revisione.
2. `pausio_sync_sound_library` avvia il controllo. Rileggi lo stato fino al termine.
3. `pausio_audition_brand_sound` restituisce un estratto per sound_id e start_ms.
4. `pausio_save_sound_profile` salva le preferenze con controllo di concorrenza. Rileggi il profilo risolto prima di preparare il montaggio.

Le preferenze guidano il Director. Il salvataggio lascia invariata la timeline. Per applicare un suono disponibile usa il comando audio.add con asset_sha256 e filename della clip valorizzati da catalog.asset_id e catalog.asset_filename. Verifica la preview e mantieni l'approvazione umana per l'export.

## M3 · Regia sonora

Apri **Brand Kit → Regia sonora** con una variante selezionata e Moltisanti Signature attivo. Configura gli eventi e salva le preferenze audio.

- **Applica alle proposte Video** abilita il calcolo durante la costruzione delle anteprime e l'applicazione della proposta Video. È disattivato inizialmente anche sulle varianti precedenti. Un WAV necessario assente blocca questa modalità e indica gli ID da sincronizzare.
- **Calcola sulla bozza** esamina il montaggio corrente. Mostra tempi, guadagni, motivi e omissioni. **Applica alla bozza** verifica nuovamente la proposta e invia un gruppo di comandi v11. Con una cache parziale puoi applicare i soli suoni disponibili a una bozza senza regia precedente. La sostituzione di una regia esistente richiede tutti i suoni previsti.
- Per sospendere l'automatismo togli la spunta. Per rimuovere i posizionamenti automatici esistenti scegli intensità off, salva, calcola e applica. Le clip manuali o ritoccate sono preservate. Dopo un cambio di ritmo ricalcola la bozza.

### Scelte del Director

| Segnale | Regola |
| --- | --- |
| Hook | Imposta la fine in ms di uscita. Con 0 viene usata la prima fine sottotitolo fra 1 e 5,5 s, poi il primo stacco fra 0,9 e 5,5 s, infine un terzo del video fino a 3 s. È una stima temporale. Usa il testo per scegliere il punto preciso via MCP o Studio. |
| Salita e accento | La salita termina sull'hook. With Impact usa la durata della salita prima della coda ed esclude il secondo colpo. Gli offset si sommano agli ancoraggi. |
| Musica | Ripresa ogni 90 s, dissolvenze brevi, bus music. Una traccia manuale sul bus music ha precedenza. Il mixer esistente rimane invariato. |
| Zoom e transizioni | U14 o U15 secondo la scala. Sweep, stacchi dip e B-roll usano U13. |
| Overlay e scene | Testo U06, metriche U07, codice U08, permessi U01, processi U09, immagini e card U05, insight U03, takeaway con accento di completamento. |
| Marker | Fino a 12 eventi espliciti in ms di uscita, fra U01–U16 e complete. Ad esempio aggiungi complete alla comparsa della risposta AI. Hanno precedenza sulle associazioni visive. |
| Chiusura | La firma termina alla fine del corpo, prima della card aggiunta dal renderer. La scelta A/B/off nella proposta prevale sul valore di variante. |

Il limite configurabile di 1–12 posizionamenti riguarda il piano, musica inclusa. La timeline v11 ammette 16 clip audio complessive. Il planner riserva spazio alle clip manuali. Gli accenti visivi e i marker rispettano una distanza minima dagli attacchi già occupati. Con distanza 0 usa 450 ms per dynamic, 800 per creator, 1700 per documentary e 1000 per auto. Controlla gli eventi esclusi prima di applicare.

### MCP

1. Con consenso Director completo leggi `pausio_get_sound_library`. Conserva gli slot e modifica `settings.director` tramite `pausio_save_sound_profile`. Esempio del sotto-oggetto per un video con hook a 2,35 s e risultato a 8,4 s

```json
{"automatic":true,"visuals":true,"hook_ms":2350,"spacing_ms":800,"max_cues":10,"markers":[{"slot":"complete","at_ms":8400}]}
```

2. Nel workflow v2 inserisci le istruzioni visive nella proposta Video. Pausio calcola i suoni dopo le istruzioni visive sul candidato. Non duplicarli nel payload Video. Rigenera la preview dopo le modifiche.
3. Per una bozza già montata chiama `pausio_plan_sound_direction` con scope, variant, revision e version aggiornati. È una lettura. Controlla cues, skipped, missing e blocked. Verifica e applica i commands tramite gli strumenti di montaggio esistenti solo sulla stessa revisione. Salta i batch vuoti. Ricalcola dopo cambi di profilo o revisione.
4. Verifica la voce e i raccordi su una preview renderizzata. La conferma finale resta umana.
