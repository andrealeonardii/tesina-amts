targetScope = 'resourceGroup'
param location string = 'spaincentral'
param groupName string = 'aci-tesina-bus'
param pgHost string
param pgUser string = 'tb_runtime'
@secure()
param pgPassword string
@secure()
param gatewayToken string
@secure()
param busoneContact string
param thingsBoardDnsLabel string = ''
param collectorRevision string = ''

var sourceFiles = {
  'collector.py': base64(loadTextContent('collector.py'))
  'gateway_setup.py': base64(loadTextContent('gateway_setup.py'))
  'requirements.txt': base64(loadTextContent('requirements.txt'))
  'tb-start.sh': base64(loadTextContent('tb-start.sh'))
  'SchemaCheck.class': loadFileAsBase64('SchemaCheck.class')
}
var sourceMount = { name: 'code', mountPath: '/opt/tesina', readOnly: true }
var publishThingsBoard = !empty(thingsBoardDnsLabel)
var webPorts = [{ protocol: 'TCP', port: 80 }, { protocol: 'TCP', port: 443 }]
var webName = '${thingsBoardDnsLabel}.${location}.azurecontainer.io'
var proxy = {
  name: 'https'
  properties: {
    image: 'docker.io/library/caddy:2-alpine'
    command: ['caddy', 'reverse-proxy', '--from', webName, '--to', '127.0.0.1:8080']
    ports: [{ port: 80 }, { port: 443 }]
    resources: { requests: { cpu: json('0.1'), memoryInGB: json('0.2') } }
  }
}
var pyImage = 'docker.io/library/python:3.12-slim'
var collectorStart = '''
set -eu
python -c "import ipaddress,urllib.request; print('Egress IPv4:',ipaddress.IPv4Address(urllib.request.urlopen('https://api.ipify.org',timeout=10).read(64).decode().strip()),flush=True)"
python -m pip install --no-input --no-cache-dir --disable-pip-version-check --only-binary=:all: --target /tmp/bus-libs --require-hashes -r /opt/tesina/requirements.txt
export PYTHONPATH=/tmp/bus-libs
printf 'Collector revision: %s\n' "$COLLECTOR_REVISION"
exec python -u /opt/tesina/collector.py
'''
resource cg 'Microsoft.ContainerInstance/containerGroups@2023-05-01' = {
  name: groupName
  location: location
  tags: { progetto: 'tesina-iot-bus' }
  properties: {
    osType: 'Linux'
    restartPolicy: 'Always'
    // Solo il proxy TLS riceve connessioni pubbliche.
    ipAddress: publishThingsBoard ? {
      type: 'Public'
      dnsNameLabel: thingsBoardDnsLabel
      ports: webPorts
    } : null
    volumes: [{ name: 'code', secret: sourceFiles }]
    containers: concat([
      {
        name: 'thingsboard'
        properties: {
          image: 'docker.io/thingsboard/tb-node:4.3.1.9'
          command: ['sh', '/opt/tesina/tb-start.sh']
          volumeMounts: [sourceMount]
          resources: { requests: { cpu: json('0.8'), memoryInGB: json('3.5') } }
          environmentVariables: [
            { name: 'TB_SERVICE_ID', value: 'bus-aci' }
            { name: 'TB_QUEUE_TYPE', value: 'in-memory' }
            { name: 'SPRING_DATASOURCE_URL', value: 'jdbc:postgresql://${pgHost}:5432/thingsboard?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt' }
            { name: 'SPRING_DATASOURCE_USERNAME', value: pgUser }
            { name: 'SPRING_DATASOURCE_PASSWORD', secureValue: pgPassword }
          ]
        }
      }
      {
        name: 'collector'
        properties: {
          image: pyImage
          command: ['sh', '-ec', collectorStart]
          volumeMounts: [sourceMount]
          resources: { requests: { cpu: publishThingsBoard ? json('0.1') : json('0.2'), memoryInGB: publishThingsBoard ? json('0.3') : json('0.5') } }
          environmentVariables: [
            { name: 'BUSONE_CONTACT', secureValue: busoneContact }
            { name: 'TB_GATEWAY_TOKEN', secureValue: gatewayToken }
            { name: 'MQTT_HOST', value: '127.0.0.1' }
            { name: 'POLL_SECONDS', value: '10' }
            { name: 'COLLECTOR_REVISION', value: collectorRevision }
          ]
        }
      }
    ], publishThingsBoard ? [proxy] : [])
  }
}
