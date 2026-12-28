<# Reversible, single-setting physical M16 comparison; restarts Wi-Fi twice.
   Intel: https://www.intel.com/content/www/us/en/support/articles/000005585/wireless/intel-wireless-products.html
   Microsoft: https://learn.microsoft.com/en-us/powershell/module/netadapter/set-netadapteradvancedproperty
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ReferenceRun,
    [string]$AdapterName = 'Wi-Fi',
    [string]$Python = '.venv/Scripts/python.exe',
    [string]$TranscriptPath
)
$ErrorActionPreference = 'Stop'

function Invoke-Comparison {
    $workspace = Split-Path -Parent $PSScriptRoot
    Push-Location $workspace
    try {
        $property = Get-NetAdapterAdvancedProperty -Name $AdapterName -RegistryKeyword 'MIMOPowerSaveMode'
        $trialValues = @($property.ValidDisplayValues | Where-Object { $_ -match '(^|[. ])No SMPS$' })
        if ($trialValues.Count -ne 1) { throw 'Driver does not advertise an unambiguous No SMPS value' }
        $trialValue = $trialValues[0]
        if ($property.DisplayValue -eq $trialValue) { throw 'Adapter already uses No SMPS; this would not be a comparison' }
        $trialDirectory = Join-Path $workspace 'data/m16-network-trials'
        New-Item -ItemType Directory -Path $trialDirectory -Force | Out-Null
        $recordPath = Join-Path $trialDirectory ((Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmss_fffffffZ') + '.json')
        $record = [ordered]@{
            adapter = $AdapterName
            property = $property.RegistryKeyword
            original_value = $property.DisplayValue
            original_registry_value = @($property.RegistryValue)
            trial_value = $trialValue
            started_utc = (Get-Date).ToUniversalTime().ToString('o')
            restored = $false
        }
        $record | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $recordPath -Encoding UTF8
        Write-Output "Network trial record: $recordPath"
        try {
            # The cmdlet restarts the adapter by default; apply only this one property.
            Set-NetAdapterAdvancedProperty -Name $AdapterName -RegistryKeyword $property.RegistryKeyword -DisplayValue $trialValue
            $deadline = (Get-Date).AddSeconds(45)
            do {
                Start-Sleep -Seconds 1
                $ipv4 = @(Get-NetIPAddress -InterfaceAlias $AdapterName -AddressFamily IPv4 -ErrorAction SilentlyContinue |
                    Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -notlike '169.254.*' })
            } until ($ipv4.Count -gt 0 -or (Get-Date) -ge $deadline)
            if ($ipv4.Count -eq 0) { throw 'Wi-Fi did not recover a usable IPv4 address within 45 s' }
            $actual = Get-NetAdapterAdvancedProperty -Name $AdapterName -RegistryKeyword $property.RegistryKeyword
            if ($actual.DisplayValue -ne $trialValue) { throw 'Wi-Fi trial setting was not applied' }
            & $Python pc/run_m16_comparison.py --reference-run $ReferenceRun --network-trial $recordPath
            $stressExit = $LASTEXITCODE
            if ($stressExit -eq 0) {
                # Sign-off needs a healthy recording of the same deployed sources.
                & $Python pc/run_m16_comparison.py --reference-run $ReferenceRun --network-trial $recordPath --workload healthy
                $healthyExit = $LASTEXITCODE
                if ($healthyExit -ne 0) { throw "Healthy comparison failed with exit $healthyExit" }
            } else {
                throw "Stress comparison failed with exit $stressExit; failed recording retained"
            }
        } finally {
            # Restore even after an unsuccessful trial; retain a durable recovery record.
            $restored = $false
            try {
                $current = Get-NetAdapterAdvancedProperty -Name $AdapterName -RegistryKeyword $property.RegistryKeyword
                if ($current.DisplayValue -ne $property.DisplayValue) {
                    Set-NetAdapterAdvancedProperty -Name $AdapterName -RegistryKeyword $property.RegistryKeyword -RegistryValue $property.RegistryValue
                }
                $after = Get-NetAdapterAdvancedProperty -Name $AdapterName -RegistryKeyword $property.RegistryKeyword
                $restored = ($after.DisplayValue -eq $property.DisplayValue)
            } finally {
                $saved = Get-Content -LiteralPath $recordPath -Raw | ConvertFrom-Json
                $saved.restored = $restored
                $saved | Add-Member -NotePropertyName finished_utc -NotePropertyValue ((Get-Date).ToUniversalTime().ToString('o')) -Force
                $saved | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $recordPath -Encoding UTF8
            }
            if (-not $restored) { throw "Original Wi-Fi setting needs recovery; see $recordPath" }
        }
    } finally {
        Pop-Location
    }
}

if ($TranscriptPath) { Start-Transcript -Path $TranscriptPath -Force | Out-Null }
try {
    Invoke-Comparison
} finally {
    if ($TranscriptPath) { Stop-Transcript | Out-Null }
}
