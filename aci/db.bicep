targetScope = 'resourceGroup'
param location string = 'spaincentral'
param serverName string = 'pg-bus-${uniqueString(resourceGroup().id)}'
param adminLogin string = 'buspgadmin'
@secure()
param adminPassword string
var tags = { progetto: 'tesina-iot-bus' }

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: serverName
  location: location
  tags: tags
  sku: { name: 'Standard_B1ms', tier: 'Burstable' }
  properties: {
    createMode: 'Default'
    version: '16'
    administratorLogin: adminLogin
    administratorLoginPassword: adminPassword
    storage: { storageSizeGB: 32, autoGrow: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    network: { publicNetworkAccess: 'Enabled' }
  }
}

resource db 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: pg
  name: 'thingsboard'
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
}
output pgHost string = pg.properties.fullyQualifiedDomainName
output pgName string = pg.name
