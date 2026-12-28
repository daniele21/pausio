# M6 · Revisione del sound design

## Una sola bozza

Una proposta è un'alternativa da valutare. Una variante è un montaggio indipendente. Una revisione identifica lo stato della timeline all'interno della variante. L'anteprima serve al controllo della revisione e l'export richiede l'approvazione umana.

Per lavorare solo sul suono parti dal montaggio già applicato e non approvato. Mantieni sessione, variante e revisione. Evita di riapplicare la fase Video o il brand per sostituire effetti audio. Queste operazioni possono ricostruire il montaggio. Usa la creazione di varianti solo su richiesta esplicita di copie indipendenti.

In Suoni, apri Regia e preferenze e scegli «Calcola sulla bozza». Espandi il confronto fra le tre intensità. Ogni riga simula gli eventi sulla stessa revisione con lo stesso catalogo, gli stessi marker e le assegnazioni manuali già salvate. Le preferenze esplicite possono produrre piani identici. Le righe descrivono gli eventi previsti e gli asset mancanti. Non sono anteprime audio né misure di loudness.

In MCP leggi revisione e versione da `pausio_get_sound_library`, poi usa `pausio_plan_sound_direction`. Il campo `comparison` contiene le tre simulazioni. Solo `commands` del piano salvato è applicabile. Se mancano suoni, sincronizza il catalogo prima di procedere. Quando cambia l'intensità, salva le preferenze, rileggi versione e revisione e ricalcola. Non usare comandi di una revisione precedente.

## Controllo prima della consegna

1. Annota revisione, profilo, template e frase dell'outro. Conserva una preview di riferimento. Se l'outro manca già nella base, segnalalo prima di lavorare sul mix.
2. Verifica gli eventi e i livelli. Applica un solo piano per volta. Le modifiche a clip audio e mixer tramite ProjectTape.append proteggono gli altri campi di ProjectView. Il controllo non copre operazioni video indipendenti, file esterni o un batch misto.
3. Controlla in M5 eventi mancanti, eccessi e sincronizzazione. Rigenera l'anteprima della revisione e ripeti M5 finché compare «Anteprima misurata». Le misure della sola timeline non attestano la qualità del file.
4. Per il confronto delle tre intensità conserva i risultati M5 con revisione e profilo. Se cambi l'intensità, ricontrolla le tracce manuali. Riascolta la voce, i finali di parola e la chiusura. Confronta titoli, sottotitoli, transizioni e ultimo fotogramma con la base.
5. Seleziona il mix preferito e genera la relativa anteprima. Lascia l'approvazione finale alla persona che monta.

## Test ripetibili

- `python -m unittest discover -s tests -p test_sound_director.py -v` verifica il replay con titolo, profilo Ibrida Avorio, entrambe le outro e tre intensità. Il test usa dati sintetici e controlla la timeline M5.
- `python -m unittest discover -s tests/browser -p test_brand_sound_playwright.py -v` esercita Studio con media temporanei, sincronizzazione, confronto, preview FFmpeg e trascinamento.
