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
