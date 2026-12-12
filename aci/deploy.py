"""Attiva solo il gruppo dedicato alla tesina su una sottoscrizione studenti."""
import argparse
import getpass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time
from urllib.request import urlopen

from preflight import AZ, REGION, azj, check

HERE=Path(__file__).resolve().parent
RG="rg-tesina-bus-aci"
ACI="aci-tesina-bus"


def az(*args):
    subprocess.run([AZ,*args,"--only-show-errors","-o","none"],check=True)


def state(sid):
    dirname=Path.home()/'.local'/'state'/'tesina-iot-bus'/sid
    dirname.mkdir(mode=0o700,parents=True,exist_ok=True)
    dirname.chmod(0o700)
    path=dirname/'accessi.json'
    if not path.exists():
        values={k: secrets.token_urlsafe(34) for k in ('pg_admin','pg_runtime','system','tenant','gateway')}
        with path.open('x') as out: json.dump(values,out)
    return json.loads(path.read_text())


def arm(name,params, validation=False, background=False, deployment_name=None):
    with tempfile.NamedTemporaryFile(mode='w',suffix='.json') as f:
        json.dump({k:{'value':v} for k,v in params.items()},f); f.flush()
        args=['deployment','group','validate' if validation else 'create','-g',RG,'-n',deployment_name or 'tesina-'+name,
              '--template-file',str(HERE/(name+'.json')),'--parameters','@'+f.name]
        if background: args.append('--no-wait')
        az(*args)


def fw(pg,name,ip):
    ip=ipaddress.IPv4Address(ip)
    if not ip.is_global: raise ValueError("È necessario un IPv4 pubblico")
    az("postgres","flexible-server","firewall-rule","create","-g",RG,"-s",pg,"-n",name,
       "--start-ip-address",str(ip),"--end-ip-address",str(ip))


def sql_admin(host,pw,username='buspgadmin'):
    import psycopg
    for attempt in range(24):
        try:
            return psycopg.connect(host=host,dbname='thingsboard',user=username,password=pw,
                                   sslmode='verify-full',sslrootcert='/etc/ssl/certs/ca-certificates.crt',
                                   connect_timeout=7,autocommit=True)
        except psycopg.OperationalError:
            if attempt==23: raise
            time.sleep(5)


def prepare_role(host,s):
    from psycopg import sql
    with sql_admin(host,s['pg_admin']) as c:
        if c.execute("SELECT 1 FROM pg_roles WHERE rolname='tb_runtime'").fetchone() is None:
            c.execute(sql.SQL("CREATE ROLE tb_runtime LOGIN PASSWORD {}").format(sql.Literal(s['pg_runtime'])))
        c.execute('GRANT CONNECT ON DATABASE thingsboard TO tb_runtime')
        c.execute('GRANT USAGE,CREATE ON SCHEMA public TO tb_runtime')


def cloud_setup(s):
    import pexpect
    child=pexpect.spawn(AZ,['container','exec','-g',RG,'-n',ACI,'--container-name','collector','--exec-command','/bin/sh'],
                        encoding='utf-8',timeout=150)
    try:
        # Non inserire segreti finché il programma non ha mostrato il prompt nascosto.
        child.expect(r'(?m)[#$] ?$')
        child.sendline('python /opt/tesina/gateway_setup.py')
        child.expect_exact('Password amministratore: '); child.sendline(s['system'])
        child.expect_exact('Password tenant: '); child.sendline(s['tenant'])
        prompts = ['Tenant e gateway verificati.', 'Password iniziale ThingsBoard: ']
        if child.expect_exact(prompts) == 1:
            initial = os.environ.get('TB_INITIAL_SYSTEM_PASSWORD') or getpass.getpass(prompts[1])
            child.sendline(initial)
            child.expect_exact(prompts[0])
        child.sendline('exit')
    finally:
        child.close(force=True)


def logs(name):
    p=subprocess.run([AZ,'container','logs','-g',RG,'-n',ACI,'--container-name',name,'--only-show-errors'],
                     capture_output=True,text=True,timeout=40)
    return p.stdout if p.returncode==0 else ''


def apply():
    sub=check()
    contact = os.environ.get('BUSONE_CONTACT', '').strip()
    if not contact:
        raise ValueError('Impostare il contatto del progetto in BUSONE_CONTACT')
    if azj('group','exists','--name',RG):
        g=azj('group','show','-n',RG)
        if (g.get('tags') or {}).get('progetto')!='tesina-iot-bus':
            raise RuntimeError('Il gruppo esistente non appartiene a questo deployment')
    else:
        az('group','create','-n',RG,'-l',REGION,'--tags','progetto=tesina-iot-bus')
    # Non adottare una risorsa esistente con lo stesso nome e senza il tag.
    pg='pg-bus-'+hashlib.sha256((sub['id']+RG+REGION).encode()).hexdigest()[:14]
    resources=azj('resource','list','-g',RG)
    if any(res['type'].lower() == 'microsoft.containerinstance/containergroups'
           and res['name'] == 'aci-tesina-bus-https' for res in resources):
        raise RuntimeError("Il gruppo sostitutivo HTTPS è già presente. Verificare quale gruppo raccoglie prima di avviare altri container.")
    for res in resources:
        if res['type'].lower() in {'microsoft.dbforpostgresql/flexibleservers','microsoft.containerinstance/containergroups'} and res['location']!=REGION:
            raise RuntimeError("Verificare la risorsa già presente in un'altra regione prima di avviare un secondo servizio")
        if res['name'] in {pg,ACI} and (res.get('tags') or {}).get('progetto')!='tesina-iot-bus':
            raise RuntimeError('Risorsa omonima di altro progetto')
    s=state(sub['id'])
    db={'serverName':pg,'location':REGION,'adminPassword':s['pg_admin']}
    host=pg+'.postgres.database.azure.com'
    group={'pgHost':host,'location':REGION,'pgPassword':s['pg_runtime'],'gatewayToken':s['gateway'],'busoneContact':contact}
    arm('db',db,validation=True); arm('containers',group,validation=True)
    existing=any(r['type'].lower()=='microsoft.dbforpostgresql/flexibleservers' and r['name']==pg for r in resources)
    if existing and azj('postgres','flexible-server','show','-g',RG,'-n',pg)['state']=='Ready' and any(d['name']=='thingsboard' for d in azj('postgres','flexible-server','db','list','-g',RG,'-s',pg)):
        print("Modelli convalidati. Riprendo dal database già pronto.",flush=True)
    else:
        print("Modelli convalidati. Avvio PostgreSQL.",flush=True)
        arm('db',db)
    addr=urlopen('https://api.ipify.org',timeout=10).read(64).decode().strip()
    fw(pg,'setup-tesina',addr)
    try:
        prepare_role(host,s)
        arm('containers',group,background=True)
        for i in range(90):
            txt=logs('collector')
            m=re.search(r'^Egress IPv4: ([0-9.]+)$',txt,re.M)
            if m: break
            time.sleep(5)
        else: raise RuntimeError("Il gruppo non ha fornito l'IPv4 di uscita. Verificare gli eventi ACI.")
        fw(pg,'egress-tesina',m[1])
        print('Regola limitata al gruppo configurata. Attendo ThingsBoard.',flush=True)
        for i in range(150):
            if 'Started ThingsboardServerApplication' in logs('thingsboard'): break
            time.sleep(6)
        else: raise RuntimeError("Avvio ThingsBoard non confermato. Verificare gruppo e database.")
        cloud_setup(s)
        print('Gateway pronto. Attendo il primo dato proveniente da BusOne.',flush=True)
        for i in range(30):
            if re.search(r'Nuove posizioni confermate via MQTT: [1-9]',logs('collector')):
                with sql_admin(host,s['pg_runtime'],'tb_runtime') as c:
                    row=c.execute("SELECT d.name, max(t.ts) FROM ts_kv t JOIN device d ON d.id=t.entity_id JOIN key_dictionary k ON k.key_id=t.key WHERE d.name LIKE 'AMTS-%' AND k.key='latitude' GROUP BY d.name ORDER BY max(t.ts) DESC LIMIT 1").fetchone()
                if row:
                    print('Verifica PostgreSQL completata:',row,flush=True)
                    return
            time.sleep(8)
        raise RuntimeError("Nessuna nuova osservazione persistita nel tempo di prova")
    finally:
        az('postgres','flexible-server','firewall-rule','delete','-g',RG,'-s',pg,'-n','setup-tesina','--yes')


if __name__=='__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--apply',action='store_true',help='crea risorse Azure a consumo dopo la convalida')
    if ap.parse_args().apply: apply()
    else: check()
