#Requires -RunAsAdministrator
<# Temporary M05 TCP 8884 policy; invoke -Remove after stopping the test broker.
   Uses the same lab subnet/complement policy as set_lab_firewall.ps1.
   Reference: https://learn.microsoft.com/powershell/module/netsecurity/new-netfirewallrule
#>
[CmdletBinding()]
param([switch]$Remove)
$ErrorActionPreference = 'Stop'

function Main {
    $names = @('iot-group3-m05-temp-allow-8884', 'iot-group3-m05-temp-block-8884')
    $directory = Join-Path $PSScriptRoot '../data/m05'
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
    if ($Remove) {
        foreach ($name in $names) {
            if (Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue) {
                Remove-NetFirewallRule -Name $name
            }
        }
        $remaining = @(Get-NetFirewallRule -Name 'iot-group3-m05-temp-*' -ErrorAction SilentlyContinue)
        $listeners = @(Get-NetTCPConnection -LocalPort 8884 -State Listen -ErrorAction SilentlyContinue)
        @{ RecordedUtc = [DateTime]::UtcNow.ToString('o'); RemainingRules = $remaining.Count
           RemainingListeners = $listeners.Count } | ConvertTo-Json |
            Set-Content -Encoding UTF8 (Join-Path $directory 'cleanup.json')
        if ($remaining.Count -or $listeners.Count) { throw 'M05 temporary resources remain.' }
        Write-Output 'M05 cleanup verified: no temporary rules or TCP 8884 listener.'
        return
    }
    if (-not (Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
        $_.IPAddress -eq '192.168.8.248' -and $_.PrefixLength -eq 24 })) {
        throw 'Expected lab broker address 192.168.8.248/24.'
    }
    $address = Get-NetIPAddress -IPAddress '192.168.8.248'
    if ((Get-NetConnectionProfile -InterfaceIndex $address.InterfaceIndex).NetworkCategory -ne 'Private') {
        throw 'Expected Private lab network profile.'
    }
    if (Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object { $_.Enabled -ne 'True' }) {
        throw 'All firewall profiles must be enabled.'
    }
    if (Get-NetFirewallRule -PolicyStore ActiveStore -Enabled True -Direction Inbound |
        Get-NetFirewallSecurityFilter | Where-Object { $_.OverrideBlockRules -eq $true }) {
        throw 'Review authenticated bypass rules before applying the temporary policy.'
    }
    foreach ($name in $names) {
        if (Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue) {
            throw 'Temporary M05 rules already exist; clean up or inspect before repeating.'
        }
    }
    $created = @()
    try {
        # Install the block first, then the narrow allow.
        New-NetFirewallRule -Name $names[1] -DisplayName 'IoT Group 3 M05 TEMP - block outside lab' `
            -Direction Inbound -Action Block -Profile Any -Protocol TCP -LocalPort 8884 `
            -EdgeTraversalPolicy Block -RemoteAddress '0.0.0.0-126.255.255.255', `
            '128.0.0.0-192.168.7.255','192.168.9.0-255.255.255.255', `
            '::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff' | Out-Null
        $created += $names[1]
        New-NetFirewallRule -Name $names[0] -DisplayName 'IoT Group 3 M05 TEMP - allow lab' `
            -Direction Inbound -Action Allow -Profile Private -Protocol TCP -LocalPort 8884 `
            -RemoteAddress '192.168.8.0/24' -EdgeTraversalPolicy Block | Out-Null
        $created += $names[0]
        $records = foreach ($name in $names) {
            $rule = Get-NetFirewallRule -PolicyStore ActiveStore -Name $name
            $port = $rule | Get-NetFirewallPortFilter
            $remote = $rule | Get-NetFirewallAddressFilter
            if ($rule.Enabled -ne 'True' -or $port.LocalPort -ne '8884') {
                throw 'Expected enabled effective TCP 8884 policy.'
            }
            @{ Name = $name; Enabled = [string]$rule.Enabled; Action = [string]$rule.Action
               Profile = [string]$rule.Profile; LocalPort = $port.LocalPort
               RemoteAddress = @($remote.RemoteAddress) }
        }
        @{ RecordedUtc = [DateTime]::UtcNow.ToString('o'); Rules = @($records)
           Verification = 'ActiveStore inspection; no external off-subnet probe' } |
            ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 (Join-Path $directory 'firewall.json')
        Write-Output 'M05 temporary TCP 8884 policy installed and inspected.'
    } catch {
        foreach ($name in $created) { Remove-NetFirewallRule -Name $name }
        throw
    }
}

Main
