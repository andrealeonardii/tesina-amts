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
