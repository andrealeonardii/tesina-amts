# Raccolta AMTS su Azure Container Instances

Il gruppo ospita il collector Python, ThingsBoard CE e, quando è configurato un nome DNS, Caddy per l’accesso HTTPS a ThingsBoard. MQTT e il backend ThingsBoard comunicano in loopback fra container del gruppo. PostgreSQL Flexible Server conserva lo storico su una risorsa gestita separata.

Il collector richiede il feed BusOne ogni dieci secondi nella configurazione di base. Filtra i fix non validi o troppo vecchi e invia le osservazioni valide via MQTT con QoS 1, conservando il timestamp GPS. Ogni mezzo corrisponde a un dispositivo. Il collector tiene in memoria il timestamp più recente inviato per mezzo e PostgreSQL conserva un punto per dispositivo, chiave e istante.

## Test e compilazione

```bash
python3 -m unittest -v test_collector
javac -source 8 -target 8 SchemaCheck.java
az bicep build --file db.bicep
az bicep build --file containers.bicep
```

Compilare prima `SchemaCheck.java`, perché il template dei container include la classe Java. I JSON ARM sono output locali di Bicep. Prima di ogni distribuzione ricompilarli quando cambia il contenuto incorporato, incluso il collector.

`smoke_replay.py` accetta un JSON di test nel formato del feed e un file privato di credenziali. Il test richiede un’istanza ThingsBoard di test in loopback. Verifica pubblicazione, deduplicazione e timestamp via API.

## Configurazione Azure

Sono richiesti Azure CLI, un JDK, Python con `psycopg` e `pexpect`, una sottoscrizione Azure for Students attiva e i permessi sulle risorse. Selezionare la sottoscrizione di test prima di eseguire operazioni di deploy.

- `python3 preflight.py` controlla la sottoscrizione, le quote e la disponibilità regionale.
- `python3 deploy.py` esegue il preflight. L’opzione `--apply` crea o configura risorse Azure a consumo nel gruppo dedicato.
- Impostare `BUSONE_CONTACT` con il contatto autorizzato del progetto. Al primo avvio, lo script richiede in modo nascosto la password iniziale ThingsBoard se deve sostituirla. Si può fornire tramite `TB_INITIAL_SYSTEM_PASSWORD` in un ambiente privato.
- Per convalidare la variante HTTPS su un ambiente già predisposto, impostare anche `BUS_THINGSBOARD_DNS_LABEL` e usare `stage_thingsboard_https.py`. L’opzione `--migrate` sposta la raccolta sul nuovo gruppo e interrompe quello precedente.
- Le credenziali di runtime si forniscono tramite parametri protetti del deployment. Gli script conservano lo stato operativo in una cartella privata fuori da Git. Il firewall PostgreSQL ammette gli indirizzi necessari ai servizi e le eventuali regole di configurazione sono temporanee.

[Feed BusOne AMTS](https://proxy.busone.app/amts/) · [MQTT Gateway di ThingsBoard](https://thingsboard.io/docs/reference/gateway-api/telemetry/)

### Monitoraggio della raccolta

Il workflow **Monitoraggio AMTS** è pianificato ogni 10 minuti su GitHub Actions e può essere avviato manualmente. Il collector registra ogni due minuti un IPv4 pubblico solo se due servizi HTTPS concordano. Il controllo accetta una misura recente e aggiorna esclusivamente la regola singola `egress-tesina-https`. Il container ThingsBoard legge ogni due minuti il timestamp più recente della latitudine AMTS in PostgreSQL.

Con GPS fermo da oltre 10 minuti il controllo confronta il feed BusOne con le corse attese. Se il servizio è fuori orario e il feed è vuoto, conserva lo stato. Un errore MQTT o l’assenza della sonda del database indica un problema interno. Il ritorno di dati recenti chiude l’interruzione.

Le transizioni sono registrate come distribuzioni ARM incrementali senza risorse, con nome `amts-busone-fermo`, `amts-raccolta-ferma`, `amts-verifica-fallita` o `amts-ripristino`. Azure Monitor controlla gli eventi di scrittura riusciti su questi ID e invia le email tramite il gruppo di azioni della tesina. Le esecuzioni ripetute nello stesso stato non creano nuovi eventi. Se il login federato o GitHub Actions sono indisponibili, controllare direttamente il registro del workflow.
