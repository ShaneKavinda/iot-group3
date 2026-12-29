<# Read-only network observation. AP/channel/location are operator-reported.
   https://learn.microsoft.com/en-us/powershell/module/netadapter/get-netadapteradvancedproperty
#>
param(
    [Parameter(Mandatory=$true)][string]$Output,
    [Parameter(Mandatory=$true)][string]$Ap,
    [Parameter(Mandatory=$true)][string]$Channel,
    [Parameter(Mandatory=$true)][string]$Location,
    [string]$AdapterName = 'Wi-Fi'
)
$ErrorActionPreference = 'Stop'
$property = Get-NetAdapterAdvancedProperty -Name $AdapterName -RegistryKeyword 'MIMOPowerSaveMode'
$adapter = Get-NetAdapter -Name $AdapterName
if ($property.DisplayValue -ne 'No SMPS' -or $adapter.Status -ne 'Up') {
    throw 'The selected adapter must be Up with No SMPS enabled before collection'
}
$guid = $adapter.InterfaceGuid.ToString().Trim('{', '}').ToUpper()
[ordered]@{
    observed_utc = (Get-Date).ToUniversalTime().ToString('o')
    adapter = $AdapterName
    smps = $property.DisplayValue
    capture_interface = '\Device\NPF_{' + $guid + '}'
    ap = $Ap
    channel = $Channel
    location = $Location
    context_provenance = 'AP/channel/location supplied by operator; SMPS/interface observed from Windows'
} | ConvertTo-Json | Set-Content -LiteralPath $Output -Encoding UTF8
