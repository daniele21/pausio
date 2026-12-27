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
