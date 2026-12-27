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

## M4 · Mix intelligente

Apri **Brand Kit → Mix intelligente**, scegli la modalità e salva. Su una bozza usa **Calcola sulla bozza → Applica alla bozza**. Per le proposte Video abilita anche la regia automatica. Nel mixer voce / asset del montaggio puoi impostare gli stessi parametri direttamente sulla timeline.

Con MCP leggi `pausio_get_sound_library`, conserva le altre proprietà e aggiorna `settings.smart_mix` con `pausio_save_sound_profile`. Invia la revisione e la versione correnti. Il profilo iniziale usa `inherit` per mantenere il mixer esistente. `on` lo configura al calcolo del piano, `off` rimuove soltanto la componente intelligente. Esempio di profilo attivo

```json
{
  "mode": "on",
  "music_duck_db": 9,
  "effect_duck_db": 3,
  "accent_duck_db": 4,
  "threshold_db": -34,
  "attack_ms": 15,
  "release_ms": 350,
  "level_match_db": 4,
  "ceiling_db": -2
}
```

Per le bozze già montate verifica il risultato di `pausio_plan_sound_direction` e applica il batch sulla stessa revisione. Il comando v11 `audio.mixer.configure` contiene il mixer completo con gain, mute e bus. Quando attivo include anche l'oggetto `smart_mix` senza il campo mode. Omettere smart_mix nel comando completo disabilita l'intervento. Anteprima ed export usano lo stesso grafo. Ricalcola l'anteprima per valutare il risultato.

| Parametro | Intervallo | Funzione |
| --- | --- | --- |
| music_duck_db | 0–24 dB | Riduzione massima della musica durante il parlato |
| effect_duck_db | 0–18 dB | Riduzione massima di riser ed effetti durante il parlato |
| accent_duck_db | 0–12 dB | Riduzione massima della musica sotto gli accenti |
| threshold_db | −55…−12 dB | Soglia RMS dei segnali di controllo |
| attack_ms / release_ms | 1–200 / 50–2000 ms | Velocità di ingresso e ritorno |
| level_match_db | 0–8 dB | Massima correzione per gli effetti del catalogo |
| ceiling_db | −9…−1 dBFS | Limite dei picchi campionati dopo il mastering |

Il segnale di controllo usa audio camera e voiceover dopo gain e mute. Il rilevatore misura il livello sonoro, quindi anche rumore forte può attivarlo. La riduzione effettiva dipende dalla soglia. Le riduzioni della musica per voce e accenti possono sommarsi. Ascolta il mix completo per valutare attacco e rilascio, specialmente se un estratto inizia a metà parola.

Per i WAV del brand verificati con SHA-256, il campo max_momentary_lufs riporta il massimo momentaneo misurato con FFmpeg ebur128, finestre di 400 ms e 400 ms di silenzio in coda per gli eventi brevi. Solo i bus sfx e riser con effetti noti ricevono una correzione verso −20 LUFS momentanei entro il limite scelto, prima del guadagno creativo. Il limiter protegge il PCM del mix. Controlla separatamente i picchi reali del file AAC e l'eventuale card finale.

### Aggiornare Studio e TunnelPulse sul Mac

Chiudi Studio dopo aver terminato i job e disconnetti il profilo pausio in TunnelPulse. Nel checkout della versione desiderata esegui

```bash
source .venv/bin/activate
python -m pip install -e .
python scripts/check_audio_mcp.py
pausio studio
```

Conserva la variabile Drive descritta in M1. Riconnetti il profilo pausio con lo stesso eseguibile della virtualenv e argomento mcp. Il controllo locale usa stdio e verifica tool e schema M4. Sul tunnel richiama pausio_get_capabilities e confronta tools_fingerprint con il valore locale. M3 e M4 hanno entrambi 67 tool. M4 espone anche feature_flags.smart_mix.available. Se necessario aggiorna il catalogo degli strumenti nel client.

## M5 · Controllo qualità audio e sincronizzazione

In **Brand Kit → Controllo qualità audio** scegli **Verifica audio**. La prima verifica può avvenire prima del render. Controlla la densità degli accenti, le sovrapposizioni e la disponibilità dei canali vocali. Con Moltisanti Signature confronta inoltre le clip gestite dal Director con un nuovo piano calcolato sugli effetti visivi della timeline e verifica il mixer. Le tracce modificate manualmente restano manuali.

Genera l'anteprima completa della bozza e ripeti la verifica. Solo con questa anteprima Pausio misura volume integrato, picco reale, dinamica e silenzi del mix decodificato. Un risultato parziale resta da verificare. Se la revisione, le preferenze, il catalogo o il file cambiano durante la misura, ripeti il controllo.

| Preferenza in settings.quality | Default | Intervallo |
| --- | --- | --- |
| silence_ms | 1000 | 250–5000 ms |
| silence_db | −50 | −80…−25 dB |
| peak_tenths | −10 | −60…0 decimi di dBTP |
| sync_tolerance_ms | 50 | 0–500 ms |

L'interfaccia mostra i picchi in dBTP. Con mastering attivo valgono il limite del master e il suo target di volume con tolleranza di 1 LU. Altrimenti la fascia di riferimento è −24…−12 LUFS. Le soglie servono alla revisione e non alterano il mix. Il confronto temporale riguarda gli eventi della timeline. Ascolta il parlato e guarda i raccordi per verificare comprensibilità e sincronizzazione percepita.

**Confronto.** Lo storico temporaneo mostra fino a tre misure di anteprime nella stessa sessione, identificate da variante, revisione e versione del profilo. Confronta lo stesso taglio a intensità minimal, balanced ed expressive. Applica la regia a ciascuna bozza prima del render. Svuota lo storico dal pannello oppure ricarica la pagina.

**MCP.** Dopo aver letto pausio_get_sound_library, usa pausio_save_sound_profile per modificare le soglie. Chiama pausio_check_sound_quality con scope, variant, revision e version correnti. Occorre un consenso Director completo con audio. La misura di un'anteprima usa una lettura audio del budget. Il rapporto contiene solo indicatori e messaggi. Non inviare percorsi o media. Per confrontare varianti autorizzate conserva i risultati delle singole chiamate con metrics.preview_measured vero. Il controllo non applica modifiche e non autorizza l'export.

Con M5 il bridge espone 68 strumenti e feature_flags.sound_quality.available. Verifica sia la build locale con scripts/check_audio_mcp.py sia il fingerprint sul tunnel.
