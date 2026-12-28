# Pausio Mobile Capture — gobbo e download sul telefono

## Prova gobbo prima di registrare (desktop e mobile)

Puoi usare **▶ Prova gobbo** appena apri la pagina Capture, anche
**senza autorizzare fotocamera e microfono**. Il gobbo appare sullo sfondo
verticale e inizia a scorrere in base ai WPM configurati. Durante la prova:

- Lo slider **Velocità gobbo** modifica i WPM in tempo reale senza riportare
  il testo alla prima riga.
- **Ⅱ Pausa prova** ferma testo e timer nel punto corrente; **▶ Riprendi prova**
  riparte dalla stessa riga, senza salti.
- **↺ Dall'inizio** azzera timer e posizione e riavvia la prova.
- L'etichetta **PROVA GOBBO · Nessun video registrato** distingue
  chiaramente questa modalità da REC.
- Il gobbo può essere provato senza webcam; quando la fotocamera è già
  attiva, la prova si sovrappone all'anteprima 9:16 reale. Cambiare
  fotocamera ripristina la posizione iniziale.
- Premendo **Registra**, Pausio termina la prova, torna alla prima riga,
  esegue il countdown e **solo allora** crea un MediaRecorder. Lo scorrimento
  durante la registrazione rispetta il toggle «Scorrimento automatico
  durante il take»; la prova, invece, scorre sempre per poter valutare i WPM.
- Se il browser perde visibilità, la prova viene messa automaticamente
  in pausa. Il testo, la velocità e le altre preferenze non sensibili
  rimangono locali; la prova non genera alcun file.

La prova non ascolta la tua voce e non sincronizza automaticamente le
parole lette: serve a scegliere la velocità più naturale prima del take.
Verificare manualmente l'esperienza su Safari/macOS e Samsung A56.

## Estensione desktop (Capture PC verticale)

La stessa pagina `/capture` funziona da `pausio studio` su
`http://127.0.0.1:<porta>/capture`, senza secondo server né ambiente Python.
Da desktop compaiono la selezione delle webcam e dei microfoni disponibili,
un indicatore del livello audio, il ritaglio orizzontale/verticale, lo zoom,
e la qualità della composizione (540×960, 720×1280, 1080×1920).
I device ID non sono salvati in `localStorage`; lo script, la velocità
del gobbo e i parametri non sensibili del crop lo sono.

Per fotocamere non 9:16 il recorder utilizza `canvas.captureStream(30)`
e crea una registrazione da traccia **verticale 9:16** e traccia audio
**originale** dal microfono. L'anteprima canvas mostra il medesimo crop
che viene registrato. Le preferenze `width`, `height` e `aspectRatio`
di `getUserMedia` da sole non garantirebbero un MP4 verticale.
Quando un dispositivo touch ha già uno stream nativo esattamente 9:16
con ritaglio default, usa la traccia nativa per evitare CPU aggiuntiva.
Un input 16:9 può perdere risoluzione orizzontale: le dimensioni
dell'output non implicano qualità superiore al sorgente.

**Dalla pagina locale 127.0.0.1**, dopo la registrazione il pannello
«Take pronto» mostra **Progetto in Pausio Studio**: un elenco dei progetti
(`GET /api/v3/projects`, il più recente preselezionato) più la voce
**+ Nuovo progetto** con un nome modificabile. Il pulsante
**Aggiungi il take al progetto** (o **Crea il progetto e aggiungi il take**):

1. chiede conferma se il take non è stato ancora scaricato o condiviso;
2. per un progetto nuovo chiama `POST /api/v3/projects` `{title}`: è
   un'azione solo umana e Studio la accetta solo con l'`Origin` esatto
   della pagina locale (Capture è servita dallo stesso Studio, quindi la
   richiesta è same-origin);
3. carica il Blob con lo stesso importer e gli stessi header dell'app v3
   (`POST /api/library/upload`, `Content-Type: application/octet-stream`,
   `X-Pausio-Client: studio`, `X-Pausio-Session`, `X-Filename`): nessun
   secondo importer, stessi limiti di dimensione e tempo, copia privata
   nella libreria con SHA-256;
4. apre `/studio?project=<progetto>&step=takes` (Girato), dove il take va
   preparato come gli altri.

Se il progetto è stato creato ma il caricamento fallisce, il progetto
resta e viene selezionato per riprovare; il messaggio invita a scaricare
il take prima di uscire. Il vecchio import v10 (`POST /api/import` con
ritorno a `/`) non è più usato da Capture.

Su qualunque origine diversa da `127.0.0.1` (GitHub Pages compresa) il
pannello e il pulsante restano nascosti come prima, Capture non chiama
alcuna API locale e rimane solo il download manuale. Mai inoltrare video a
servizi esterni o esporre il backend locale su Internet/LAN.

### QA desktop

- Browser Chromium headless con webcam/microfono simulati: dopo
  `MediaRecorder` verificare **con FFprobe** le effettive dimensioni
  720×1280 e la presenza di traccia audio, oltre al download non vuoto.
- Layout 1440, 1100, 950, 860, 768, 390, 320px senza overflow.
- Take aggiunto a un progetto v3 nuovo e a uno esistente fino all'apertura
  di Girato (`tests/browser/test_mobile_capture_playwright.py`), richieste
  esatte di Capture su Studio reale con libreria privata temporanea e
  rifiuto senza `Origin` esatto (`tests/test_mobile_capture.py`), nessuna
  chiamata API e pannello nascosto fuori da `127.0.0.1`.
- Test hardware da completare: Safari/macOS, webcam 1080p, microfono
  esterno, A/V sync, continuità della traccia, temperatura/CPU e browser
  mobili reali. Il frame rate canvas può essere inferiore su dispositivi
  lenti. Il file conserva solo il ritaglio, mai il testo del gobbo.

## Stato e responsabilità

La pagina `capture.html` è una **webapp statica**, originale, senza dipendenze JS, upload, account o connessioni obbligatorie. È distinta dal server Studio, che resta vincolato a `127.0.0.1` e **non va esposto su Internet o in LAN**.

Il video che scarichi sullo smartphone è il **take registrato originale** con audio, non il montaggio FFmpeg di Pausio. Il gobbo è un overlay HTML della sola anteprima e **non** viene inserito nel filmato. Il montaggio, i sottotitoli e il render finale si eseguono successivamente in Pausio Studio sul computer.

## Flusso per un creator

1. Apri `https://daniele21.github.io/pausio/` dal telefono **dopo** la pubblicazione GitHub Pages (la funzione non richiede Pausio installato sul telefono).
2. Incolla o modifica lo script, scegli velocità, dimensione, posizione.
3. Attiva fotocamera e microfono, controlla l'inquadratura e tocca **Registra**.
4. Dopo il countdown leggi il gobbo, premi **Termina registrazione**.
5. Guarda l'anteprima, premi **Scarica video**; su Safari usa anche **Condividi / Salva su File**, se disponibile.
6. **Verifica** che il video sia presente nell'app File/Download prima di chiudere la pagina; trasferiscilo sul PC con il metodo che preferisci (USB, AirDrop, Files/Drive, ecc.).
7. In Pausio Studio apri il progetto, vai in **Girato** e aggiungi il file MP4/WebM scaricato. La webapp non trasferisce automaticamente il take al Mac.

## Distribuzione HTTPS

Il workflow `.github/workflows/mobile-capture-pages.yml` pubblica solamente i tre asset statici `capture.html`, `capture.css`, `capture.js` da `main` tramite GitHub Pages. Per attivarlo: nella pagina GitHub del repository vai in **Settings → Pages → Build and deployment → GitHub Actions**, poi esegui il workflow o pubblica una modifica su `main`. Non esporre il server Python di Studio: la versione statica permette a iPhone/Android di usare `getUserMedia` su HTTPS senza accesso al Mac.

Per test locale desktop, avvia `pausio studio` e apri `http://127.0.0.1:8765/capture` (o la porta comunicata da Pausio). `localhost` è un contesto sicuro, ma lo stesso URL **non funziona** su un telefono diverso. Verifica sempre la disponibilità del Pages URL prima di condividerlo.

## Compatibilità e limiti

- Browser: Safari iOS recente e Chrome Android recente, previa autorizzazione fotocamera+microfono. L'app non garantisce supporto su browser vecchi o embedded. MediaRecorder sceglie MP4 dove disponibile, altrimenti WebM; Pausio Studio importa entrambi, ma alcuni player di sistema non riproducono WebM.
- La richiesta `width/height/frameRate` è una **preferenza**: il device può produrre diversa risoluzione, frame rate od orientamento. Non si forza un transcode 1080×1920 sul telefono. Verificare i metadati dell'originale dopo l'import.
- Il microfono esterno è selezionato dal sistema operativo/browser. Controllare audio e sincronia su hardware reale. Le videocamere anteriori possono mostrare l'anteprima specchiata; l'effetto è solo CSS, non un filtro del video registrato.
- Non bloccare il display o passare ad altre app durante la registrazione: i sistemi mobili possono interrompere capture/MediaRecorder. Preferire take brevi (1–3 minuti); i blob sono mantenuti in memoria fino al download e una navigazione/refresh può far perdere il video.
- Il testo e le impostazioni del gobbo si conservano localmente in `localStorage` quando disponibile. **Le registrazioni non si salvano automaticamente**, non vengono inviate ad alcun server e non restano disponibili dopo aver chiuso/ricaricato la pagina. Il download è un'azione esplicita.
- Alcuni Safari ignorano `<a download>` sui blob o mostrano un player. In tal caso usa il pulsante Share Sheet per **Salva su File** (quando offerto); verifica che il file sia salvato. Mai dichiarare salvato un file senza una verifica visiva.
- La PWA installabile e i take persistenti (OPFS/IndexedDB a chunk) sono fasi successive: servono test su limiti storage, eviction, interruzione e ripresa.
- Questa prima fase non implementa ASR voice-follow, pairing, sincronizzazione col desktop, editing mobile, rendering FFmpeg o final MP4 garantito.

## QA richiesta prima della release

Playwright Chromium: 320 e 390px senza overflow, device simulato, permessi, camera, countdown, registrazione, preview e download non vuoto; Safari iOS reale e Samsung Galaxy A56 reale: file apribile, rotazione verticale, format/container coerente, audio udibile, nessun gobbo nel video, salvataggio in File/Download, perdita permesso, interruzione da blocco schermo, compatibilità microfono esterno. Il test browser fake-media verifica API e download, non la qualità ottica o i codec su hardware reale.


## Mobile framing preserved after desktop Capture integration

The default **Campo completo** option preserves the full source image within a fixed portrait canvas (with blurred/darkened background), rather than zoom-cropping wide camera feeds. The optional **Schermo pieno** mode crops with pan/zoom, and matches the actual recorded 9:16 output. The mobile quick 'Aa' button opens the collapsed gobbo settings; visible lines are adjustable (3–7). Rehearsal is separate from recording and never creates a MediaRecorder. Verify this on Samsung A56/Safari real hardware in addition to the synthetic Playwright cases.
