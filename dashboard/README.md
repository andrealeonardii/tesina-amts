# Dashboard della flotta AMTS

La mappa mostra i bus con posizione disponibile, con ricerca, filtri per linea, servizio, stato e alimentazione e segnalazioni attive. Il pulsante **i** apre il collaudo del mezzo. La pagina **Puntualità e rallentamenti** aggrega i passaggi per linea e fascia oraria. Le frecce saltano i riepiloghi privi di corse confrontabili. Il calendario permette di aprire ogni giornata nel fuso Europe/Rome, inclusa quella in corso. Il pulsante **Ultime 24 ore** ripristina la finestra mobile.

## File principali

- `app.py` espone Flask e le API. `web/` ospita HTML, CSS e JavaScript.
- `fleet.py` classifica lo stato recente e le segnalazioni. `history.py` ricostruisce la traccia della corsa.
- `gtfs_report.py` confronta il singolo bus con gli orari e `performance.py` produce gli indicatori della rete.
- `import_gtfs.py` prepara i dati di fermate e tracciati. `vehicle_catalog.json` collega le matricole al modello e all’alimentazione documentati.

## Dati statici e attribuzioni

`gtfs.json`, `shapes.json` e `schedule.json.gz` derivano dal GTFS di AMTS Catania. Includono fermate, linee, geometrie, calendari e orari. La classificazione geografica delle linee deriva dalle fermate e dai confini comunali ISTAT tramite SITR Sicilia. L’anteprima usa solo un campione simulato. La telemetria di esercizio si legge da PostgreSQL o dal feed BusOne nelle installazioni autorizzate.

Per aggiornare il GTFS, eseguire i due import con lo stesso archivio.

```bash
python3 import_gtfs.py /percorso/gtfs-amts.zip
python3 gtfs_report.py /percorso/gtfs-amts.zip
```

Per ricalcolare anche il servizio urbano o intercomunale, usare Python con GDAL e passare a `import_gtfs.py` un GeoJSON dei confini comunali in EPSG:4326. Il layer SITR usato include le province 87, 89 e 86 e il campo `PRO_COM_T`.

[Open Data AMTS, licenza IODL 2.0](https://www.amts.ct.it/open-data) · [Confini comunali ISTAT, SITR Sicilia](https://map.sitr.regione.sicilia.it/gis/rest/services/ambiti_amministrativi/confini_istat/MapServer/0) · [BusOne](https://proxy.busone.app/amts/)

## Backend e distribuzione

Installare `requirements.txt` in un ambiente Python dedicato. Il backend usa `BUS_DB_HOST` e `BUS_DB_PASSWORD` per collegarsi con TLS tramite il ruolo di lettura `bus_dashboard_reader`. Le API si appoggiano agli oggetti definiti in `dashboard_view.sql`, `trip_history.sql` e `performance_history.sql`. Applicare gli script SQL con il ruolo di configurazione del database prima di pubblicare il backend.

L’App Service applica il login Microsoft Entra a pagine e API e fornisce al backend l’identità autenticata. In un ambiente condiviso il backend va eseguito dietro un ingresso che verifichi e imposti quell’identità.

Per i comandi operativi impostare `BUS_WEB_APP` e `BUS_PG_SERVER` con i nomi delle risorse dell’ambiente scelto. Per configurare Entra serve anche `BUS_ENTRA_APP_ID`. `configure_azure.py --help` elenca le operazioni disponibili. Il deploy precompilato usa `BUS_DASHBOARD_VENDOR` con una cartella di dipendenze compilate per Python 3.12 su Linux. Le impostazioni riservate si forniscono attraverso Azure o lo stato privato fuori dal repository.

Per l’anteprima condivisibile usare la demo locale descritta nel [README principale](../README.md). `serve.py` è uno strumento di anteprima privata per operatori Azure e ascolta su loopback.

I criteri di calcolo e i limiti delle stime sono descritti in [Dati e collaudo](https://github.com/andrealeonardii/tesina-amts/wiki/Dati-e-collaudo).

## Deploy automatico con GitHub Actions

Il workflow **Deploy dashboard Azure** prepara la dashboard con Python 3.12 e pubblica su App Service dopo ogni aggiornamento di `main`, inclusi i merge. GitHub ottiene un token a breve durata tramite OpenID Connect. L’identità gestita di Azure è dedicata alla pubblicazione della dashboard e ha il ruolo Website Contributor sul solo App Service.

In **Settings → Secrets and variables → Actions → Variables** si configurano gli identificativi non riservati `AMTS_AZURE_CLIENT_ID`, `AMTS_AZURE_TENANT_ID`, `AMTS_AZURE_SUBSCRIPTION_ID`, `AMTS_AZURE_WEBAPP_NAME` e `AMTS_AZURE_RESOURCE_GROUP`. La federazione Azure usa il subject immutabile `repo:andrealeonardii@163638837/tesina-amts@1493700445:ref:refs/heads/main`, che include gli ID pubblici del proprietario e del repository. Il workflow pubblica il pacchetto della web app. Collector, database e impostazioni di accesso restano gestiti separatamente.

Il deploy è visibile dalla scheda **Actions**. Al termine il workflow verifica su App Service il marcatore con il commit pubblicato.

### Riepiloghi giornalieri

Il workflow GitHub Actions **Deploy SQL della dashboard** esegue la modalità
`reports` alle 00:17 e alle 04:17 UTC. Calcola i giorni conclusi in Europe/Rome
ancora assenti dal 10 dicembre 2026 e registra ogni risultato in
`public.bus_dashboard_daily_reports`, comprese le giornate senza corse confrontabili.
Per recuperare i giorni mancanti si può avviare manualmente la stessa modalità.
La modalità `apply` installa lo schema prima del primo calcolo.
Il giorno corrente e le ultime 24 ore continuano ad aggiornarsi ogni cinque minuti.

### Replay storico e stime per n8n

Aprire **Replay storico** dalla mappa oppure usare `/?replay=2026-12-11&time=12:30`
(ora italiana). I controlli consentono pausa, riavvio, ricerca per ora e velocità
1×, 5×, 10×, 30×. Si vedono i punti GPS registrati con identificativo di corsa.
La posizione cambia al campione successivo e scompare dopo 120 secondi senza dati.
La traccia si interrompe al cambio di corsa o dopo un intervallo superiore a 90 secondi.
Il replay esclude segnalazioni e collaudo live. Non scrive su MQTT o ThingsBoard.

La modalità `reports` prepara per ogni giorno concluso anche il JSON gzip della flotta
e le stime in `amts_llm.arrival_delays`, nella stessa transazione del riepilogo.
La migrazione presuppone lo schema n8n della tesina e il ruolo bus_llm_reader.
Per conoscere le date effettive interrogare `amts_llm.delay_days` (giorno,
primo e ultimo GPS, punti, arrivi). Gli estremi di `delay_coverage` possono
includere interruzioni. Filtrare `observed_at` nel fuso Europe/Rome.
Il 16 e 17 dicembre 2026 per le corse 189 senza archivio originale vengono
usati gli orari 188 solo se linea, sequenze, fermate e orari coincidono con
la versione 190 e il calendario 188 è valido. Il campo `schedule_reconstructed`
identifica queste stime. Il limite di abbinamento è ±45 minuti.

### Analisi mobilità

La pagina autenticata `/mobilita` legge `/api/mobilita?day=AAAA-MM-GG` per il giorno selezionato e i sei precedenti. Il processo notturno `reports` riutilizza i replay delle giornate concluse, anche nel recupero iniziale. Installare `mobility.sql` dopo `performance_history.sql`. La tabella aggregata è in sola lettura per la dashboard.

- **Tempi per km** mostra 24 ore su rete o linea, su tutto lo storico, sette giorni civili, un giorno o oggi. Il totale dei secondi diviso per la percorrenza GTFS degli stessi intervalli include le soste in corsa. Il calcolo separa matricole e corse, ripartisce gli intervalli a cavallo dell’ora e scarta salti oltre 100 km/h, lacune oltre 90 s, tempi non positivi e proiezioni ambigue o oltre 75 m. Il campione è ridotto sotto 3 corse con movimento o 5 km. Il confronto a piedi assume pari distanza e attesa impostata dall’utente. I profili chiusi sono in `metrics.hourly`. Per oggi la lettura avviene a richiesta con cache di 5 minuti.
- **Copertura e frequenze** usa il giorno di servizio, anche senza GPS. Il pacchetto contiene i riepiloghi per data in `service-days`. I programmi coincidenti sono contati una volta, quelli discordanti bloccano i conteggi. Lo spessore di 1, 3, 5, 7 o 9 px dipende dal totale giornaliero della linea, con soglie a 20, 50, 100 e 200 corse. Segmenti identici affiancati da zoom 14. Il confronto GPS separato usa le partenze del giorno civile con almeno due intervalli e 300 metri GPS per corsa. Le assenze GPS non certificano soppressioni.
- **Elettrificazione** confronta strategie per CO₂, NOx, PM, NOx entro 1 km da piazza Duomo, media delle tre quote di massa evitata e classe ambientale più vecchia. Quest’ultima dà precedenza a EEV, poi Euro VI e infine classi sconosciute. A parità di classe prevale la CO₂ stimata, poi la matricola. Il numero di mezzi viene arrotondato all’intero più vicino. Le percorrenze restano uguali. Gli elettrici hanno emissioni allo scarico nulle. Sono esclusi produzione dell’energia, usura, batterie e alimentazioni da verificare.
- **Mappa emissioni** aggrega i termici della flotta iniziale per ora locale e celle di circa 500 m. Ogni porzione di segmento contribuisce nella cella e nell’ora del suo punto medio. La mappa è indipendente dai filtri del simulatore e indica masse, senza stimare dispersione o concentrazione.

### Come leggere il modello ambientale

[Atmosphere 2025, 16, 293](https://www.mdpi.com/2073-4433/16/3/293) esamina 28 autobus Euro VI in area parigina. In emissions.py interpoliamo letture grafiche approssimate delle figure 10–12 a passi di 10 km/h per diesel e CNG. La velocità media include le soste su finestre da 200 m e sull’ultimo tratto residuo. Intervalli invalidi, interruzioni oltre 90 s e cambi corsa separano le finestre. Sotto 8 m lo spostamento è azzerato. Un tratto interamente fermo è escluso perché il GPS non indica l’accensione del motore. I valori sono limitati agli estremi 10 e 70 km/h, con evidenza più debole ad alta velocità.

La [tabella 1 VTT-CR-00544-19](https://cris.vtt.fi/ws/portalfiles/portal/26400446/City_bus_performance_evaluation.pdf) fornisce il confronto fisso e i rapporti in g CO₂/MJ (1117/15,2 gasolio e 1068/19,4 metano). Il PM resta in g/km fissi perché lo studio esprime il numero di particelle. Le differenze fra metodi riflettono anche campioni e cicli di guida diversi. Nessuna misurazione a bordo AMTS.

La classe Euro VI è attribuita per serie, capitolato o gamma, con fonti nel catalogo. Non equivale alla verifica del libretto. I filtri consentono di isolare Euro VI o EEV. Nel totale le classi ignote dei termici sono simulate come VI. Non si deducono classi IV o V dall’anno. Il catalogo SQL distingue euro_class, euro_basis, euro_confidence, engine e series_year. Anno di serie o consegna e motore di riferimento non attestano immatricolazione e dotazione individuali. Gli aggregati giornalieri environment per matricola contengono grammi di CO₂, CO, NOx e PM, km sotto e sopra i limiti, NOx in centro in grammi, secondi totali e senza movimento significativo e km in centro. Per installazioni precedenti eseguire il ricalcolo dello storico prima del rilascio.

Per la serie 3401–3404 la [scheda Avancity+ L CNG](https://wikibus.blob.core.windows.net/sources2078/Avancity%2BL%20CNG.pdf#page=2) suggerisce EEV con attendibilità media. Solo 3403 e 3404 risultano nello storico al 20 dicembre 2026. Per entrambi si usano in ogni modalità e sulla mappa i coefficienti VTT della tabella 1 per CNG EEV a due assi. Media ponderata di 6, 2 e 3 prove sulle tre fasce di chilometraggio, senza assumere un valore del contachilometri. Per km si stimano 1270,455 g CO₂, 4,011 g CO, 3,773 g NOx e 0,007 g PM. Sono valori di ciclo, indipendenti dalla velocità. Le curve parigine si applicano ai soli Euro VI e alle classi ignote simulate come VI.

Per i test eseguire `python -m unittest -v test_mobility test_replay` nella cartella dashboard.

### Catalogo e attendibilità

In `/mobilita?period=all#ambiente` i chilometri giornalieri sono sommati per matricola. Lo scenario seleziona i mezzi una sola volta sull’intero periodo, quindi i benefici non sono la somma di graduatorie giornaliere diverse. Per ogni mezzo la scheda riporta le fonti e il livello di attendibilità dell’alimentazione.

- `confirmed` indica documentazione ufficiale per matricola o serie.
- `secondary` indica identificazioni supportate da registri specializzati. Per 4204 e 4206 resta segnalato il conflitto del capitolato. Queste identificazioni sono incluse per impostazione iniziale. Il filtro “Solo confermate” le esclude.
- `unverified` indica dati insufficienti. Il 2033 conserva l’ipotesi K-Bus elettrico in un campo separato. Alimentazione e modello effettivi restano nulli e il veicolo non entra nelle emissioni.

Dopo una modifica di vehicle_catalog.json, il migratore può eseguire `refresh_catalog.refresh(db)` per la verifica e `refresh_catalog.refresh(db, apply=True)` per scrivere in transazione catalogo n8n, metadati dei replay e aggregati ambientali. Usare una connessione psycopg dedicata. L’operazione verifica i punti e le distanze e lascia intatte le serie temporali. Il catalogo SQL espone anche confidence, hypothesis, source_note e source_conflict.

### Ottimizzazione della flotta

La scheda `/mobilita#ottimizzazione` confronta l’intero storico osservato, la riassegnazione giornaliera e l’elettrificazione bilanciata del 20% dei termici. I benefici sono alternativi. La prima versione usa profili giornalieri precalcolati in `metrics.duties` dal processo notturno. Per archivi precedenti rigenerare gli aggregati con il migratore prima della pubblicazione. L’endpoint autenticato `/api/ottimizzazione` ricalcola abbinamenti e percorrenze massime sull’insieme dei giorni disponibili. Le geometrie mostrano le linee prevalenti. In assenza della variante di una corsa si segnalano i tracciati indicativi della stessa linea.

Per ogni coppia confrontiamo i km GPS del giorno, includendo tutte le linee percorse. Si richiedono almeno 40 km per mezzo, 70% su una linea prevalente distinta, copertura temporale valida del 50%, finestre sovrapposte di tre ore e almeno 10 km storici reciproci sulle due linee. Le serie ammesse sono 8–8,5 m o 12 m. Il termico percorre più km dell’elettrico, entro il massimo giornaliero storico dell’elettrico. I km massimi osservati possono includere ricariche. Si simulano le emissioni del termico sul servizio dell’elettrico con il modello ambientale della flotta. Per ogni giorno si scelgono in ordine di risparmio netto di CO₂ le coppie che riducono anche gli NOx, senza assegnare due volte lo stesso mezzo. Il metodo è euristico e retrospettivo. Prima di applicarlo occorrono turni, accessibilità, carichi, capacità delle batterie, ricariche e trasferimenti da deposito.
