# Tesina AMTS

Progetto di IoT per monitorare la flotta autobus AMTS di Catania. Il collector Python acquisisce le posizioni tramite BusOne e le invia via MQTT a ThingsBoard CE. PostgreSQL conserva lo storico. La web app Flask confronta i fix GPS con fermate, orari e percorsi GTFS e li presenta su una mappa Leaflet.

| Cartella | Contenuto |
| --- | --- |
| [aci/](aci/) | Collector, configurazione ThingsBoard, test e modelli Bicep per Azure Container Instances e PostgreSQL. |
| [dashboard/](dashboard/) | Backend Flask, frontend Leaflet, analisi di puntualità, dati statici GTFS e SQL di lettura. |

## Analisi della puntualità

Il [rapporto statistico AMTS del 10-20 dicembre 2026 (PDF)](docs/AMTS-statistiche-storiche.pdf) raccoglie i dati di 49 linee e 164 autobus. Le pagine 5-7 confrontano la puntualità osservata con quella simulata dopo una revisione degli orari.

## Anteprima locale

Servono Python 3 e un browser con accesso alla cartografia OpenStreetMap.

```bash
python3 -m http.server 8766 --bind 127.0.0.1 --directory dashboard/web
```

Aprire [la demo locale](http://127.0.0.1:8766/?sample). L’anteprima usa posizioni simulate. Collaudo e prestazioni richiedono il backend con PostgreSQL.

## Collaborazione

Per ogni modifica creare un branch e aprire una pull request verso `main`. Il deploy Azure è un’operazione separata e usa credenziali e parametri forniti fuori da Git. Configurazioni di produzione ed esportazioni GPS vanno conservate fuori dal checkout.

```bash
cd aci
python3 -m unittest -v test_collector
```

[Wiki](https://github.com/andrealeonardii/tesina-amts/wiki) · [Raccolta e infrastruttura](aci/README.md) · [Dashboard e dati](dashboard/README.md)

## Sviluppo con backend e database di prova

Il profilo `dev` usa Docker Compose, PostgreSQL 16 e la web app Flask con due autobus simulati. Il database resta nella rete dei container e la web app ascolta solo in loopback. Questo ambiente permette di provare UI, API e query SQL con un’identità simulata. I dati e le credenziali Azure restano fuori dall’ambiente di sviluppo.

```bash
docker compose -f dev/compose.yaml up --build -d
```

Aprire [la dashboard locale](http://127.0.0.1:8766/). Per aggiornare i fix alla data corrente e provare di nuovo la mappa, eseguire:

```bash
docker compose -f dev/compose.yaml exec -T db psql -U postgres -d amts_dev -f /docker-entrypoint-initdb.d/40-fixtures.sql
```

Per provare una modifica a vista o funzioni SQL, applicare il singolo file al database locale. Questo esempio ricarica la vista della mappa dal checkout corrente.

```bash
docker compose -f dev/compose.yaml exec -T db psql -v ON_ERROR_STOP=1 -U postgres -d amts_dev < dashboard/dashboard_view.sql
```

I fix di prova non corrispondono a corse GTFS reali, quindi il collaudo mostra il caso di storico GPS presente senza corse confrontabili. Per vedere modifiche Python riavviare il container `dashboard`. I test del collector girano separatamente senza interrogare BusOne.

```bash
python3 -m unittest discover -s aci -p test_collector.py -v
```

Il merge su `main` pubblica frontend e backend su App Service. Le modifiche a SQL e al collector si possono provare qui e revisionare in pull request. La loro applicazione in produzione segue la configurazione operativa separata da App Service.

## Rilasci manuali di database e collector

Dalla scheda **Actions** di GitHub, selezionare il workflow e usare **Run workflow** sul branch `main`.

| Workflow | `validate` | `apply` |
| --- | --- | --- |
| **Deploy SQL della dashboard** | Prova in una transazione con rollback i tre file SQL della dashboard su PostgreSQL. | Applica le stesse definizioni in una sola transazione. Il ruolo è proprietario di vista e funzioni della dashboard e può leggere le tabelle di telemetria. |
| **Deploy collector AMTS** | Compila il template, esegue i test del collector e valida su Azure la configurazione del gruppo HTTPS esistente. | Aggiorna quel gruppo, controlla il suo IPv4 di uscita e verifica il collegamento MQTT della nuova revisione. Il gruppo riavvia brevemente anche ThingsBoard e Caddy. |

Il codice da distribuire deve essere su `main`. Il login in GitHub Actions usa due identità federate distinte. I parametri riservati sono in Azure Key Vault. Il workflow SQL apre una regola PostgreSQL temporanea per il solo IPv4 del job e la rimuove al termine. I deploy manuali vengono eseguiti uno alla volta. Il merge della dashboard continua a usare il workflow App Service.

Per ripristinare il codice del collector o una definizione SQL, riportare su `main` la versione desiderata con un revert e lanciare il workflow dedicato. Le operazioni su tabelle e dati di ThingsBoard richiedono un intervento separato.
