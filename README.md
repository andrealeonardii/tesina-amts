# Tesina AMTS

Progetto di IoT per monitorare la flotta autobus AMTS di Catania. Il collector Python acquisisce le posizioni tramite BusOne e le invia via MQTT a ThingsBoard CE. PostgreSQL conserva lo storico. La web app Flask confronta i fix GPS con fermate, orari e percorsi GTFS e li presenta su una mappa Leaflet.

| Cartella | Contenuto |
| --- | --- |
| [aci/](aci/) | Collector, configurazione ThingsBoard, test e modelli Bicep per Azure Container Instances e PostgreSQL. |
| [dashboard/](dashboard/) | Backend Flask, frontend Leaflet, analisi di puntualità, dati statici GTFS e SQL di lettura. |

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
