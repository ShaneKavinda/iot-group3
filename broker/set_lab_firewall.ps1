#Requires -RunAsAdministrator
<# Lab-specific TCP 8883 policy; preserves unrelated Windows application rules.
   References: https://learn.microsoft.com/powershell/module/netsecurity/new-netfirewallrule
   https://learn.microsoft.com/windows/security/operating-system-security/network-security/windows-firewall/rules
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'

function Set-LabRule {
    param([string]$Name, [hashtable]$Settings)
    if (Get-NetFirewallRule -PolicyStore PersistentStore -Name $Name -ErrorAction SilentlyContinue) {
        Set-NetFirewallRule -PolicyStore PersistentStore -Name $Name @Settings
    } else {
        New-NetFirewallRule -PolicyStore PersistentStore -Name $Name @Settings | Out-Null
    }
}

function Save-LabFirewallEvidence {
    $records = foreach ($name in @('iot-group3-m03-block-outside-lab', '{8aaa1759-d116-4513-925e-bf61db6faa3a}')) {
        $rule = Get-NetFirewallRule -PolicyStore ActiveStore -Name $name
        $port = $rule | Get-NetFirewallPortFilter
        $address = $rule | Get-NetFirewallAddressFilter
        [pscustomobject]@{
            Name = $rule.Name; DisplayName = $rule.DisplayName
            Enabled = [string]$rule.Enabled; Direction = [string]$rule.Direction
            Action = [string]$rule.Action; Profile = [string]$rule.Profile
            Protocol = $port.Protocol; LocalPort = $port.LocalPort
            RemoteAddress = @($address.RemoteAddress)
            Source = $rule.PolicyStoreSource
        }
    }
    if (@($records | Where-Object { $_.Enabled -ne 'True' -or $_.LocalPort -ne '8883' }).Count) {
        throw 'Effective TCP 8883 rules are not enabled as expected.'
    }
    $evidence = [ordered]@{
        RecordedUtc = [DateTime]::UtcNow.ToString('o')
        Rules = @($records)
        Profiles = @(Get-NetFirewallProfile -PolicyStore ActiveStore |
            Select-Object Name, Enabled, DefaultInboundAction, AllowLocalFirewallRules)
        Network = @(Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex 3 |
            Select-Object InterfaceIndex, IPAddress, PrefixLength)
        Verification = 'ActiveStore inspection; no external off-subnet probe performed'
    }
    $directory = Join-Path $PSScriptRoot '../data/m03'
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
    $evidence | ConvertTo-Json -Depth 7 |
        Set-Content -Encoding UTF8 (Join-Path $directory 'firewall-verified.json')
    $records | ConvertTo-Json -Depth 5
}

function Main {
    $address = Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex 3 |
        Where-Object { $_.IPAddress -eq '192.168.8.248' -and $_.PrefixLength -eq 24 }
    if (-not $address) { throw 'Expected lab address 192.168.8.248/24 on interface 3.' }
    if ((Get-NetConnectionProfile -InterfaceIndex 3).NetworkCategory -ne 'Private') {
        throw 'Expected Private Wi-Fi profile on interface 3.'
    }
    if (Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object { $_.Enabled -ne 'True' }) {
        throw 'All firewall profiles must be enabled.'
    }
    $bypass = Get-NetFirewallRule -PolicyStore ActiveStore -Enabled True -Direction Inbound |
        Get-NetFirewallSecurityFilter | Where-Object { $_.OverrideBlockRules -eq $true }
    if ($bypass) { throw 'Review authenticated bypass rules before applying this policy.' }
    # Block the complement of the lab IPv4 subnet, exempting local loopback.
    # Block non-loopback IPv6 as this lab only provisions IPv4 network access.
    $blocked = @('0.0.0.0-126.255.255.255', '128.0.0.0-192.168.7.255',
                 '192.168.9.0-255.255.255.255', '::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff')
    Set-LabRule 'iot-group3-m03-block-outside-lab' @{
        DisplayName = 'IoT Group 3 M03 - block TCP 8883 outside lab'
        Enabled = 'True'; Direction = 'Inbound'; Action = 'Block'; Profile = 'Any'
        Protocol = 'TCP'; LocalPort = '8883'; RemoteAddress = $blocked
        EdgeTraversalPolicy = 'Block'
    }
    # Keep the existing lab allow rule's identity for reproducible evidence.
    Set-NetFirewallRule -PolicyStore PersistentStore -Name '{8aaa1759-d116-4513-925e-bf61db6faa3a}' `
        -Enabled True -Direction Inbound -Action Allow -Profile Private `
        -Protocol TCP -LocalPort 8883 -RemoteAddress '192.168.8.0/24' -EdgeTraversalPolicy Block
    Save-LabFirewallEvidence
}

Main
