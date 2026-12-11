[CmdletBinding()]
param(
    [Parameter(Mandatory)][ipaddress] $Ip,
    [ValidateRange(1, 65535)][int] $Port = 8443,
    [switch] $Remove
)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this script in PowerShell as Administrator to manage the Wi-Fi firewall rule.'
}
$ipText = $Ip.IPAddressToString
$octets = $Ip.GetAddressBytes()
if ($octets.Length -ne 4) { throw 'Supply the private IPv4 address of the computer.' }
if ($octets[0] -eq 10) { $privatePrefix = 8 }
elseif ($octets[0] -eq 172 -and $octets[1] -ge 16 -and $octets[1] -le 31) { $privatePrefix = 12 }
elseif ($octets[0] -eq 192 -and $octets[1] -eq 168) { $privatePrefix = 16 }
else { throw 'Supply a private IPv4 address (RFC 1918).' }

$name = "Ukrytie-Android-WiFi-$ipText-$Port"
$group = 'Ukrytie Android Wi-Fi'
$existing = Get-NetFirewallRule -Name $name -PolicyStore PersistentStore -ErrorAction SilentlyContinue
if ($existing -and $existing.Group -ne $group) { throw 'That firewall rule name belongs to another group.' }
if ($Remove) {
    if ($existing) { Remove-NetFirewallRule -Name $name -PolicyStore PersistentStore -ErrorAction Stop }
    return
}
$interfaces = @(Get-NetIPAddress -IPAddress $ipText -AddressFamily IPv4 -ErrorAction Stop |
    Where-Object AddressState -eq 'Preferred')
if ($interfaces.Count -ne 1) { throw 'Choose the active IPv4 address of one LAN interface.' }
$iface = $interfaces[0]
$network = Get-NetConnectionProfile -InterfaceIndex $iface.InterfaceIndex
$firewallProfile = [string] $network.NetworkCategory
if ($firewallProfile -eq 'DomainAuthenticated') { $firewallProfile = 'Domain' }
if ($firewallProfile -notin @('Domain','Private','Public')) { throw 'Cannot determine the active firewall profile.' }
$prefix = [int] $iface.PrefixLength
if ($prefix -lt $privatePrefix -or $prefix -gt 30) { throw 'Select a private LAN subnet shared with the phone.' }
for ($i = 0; $i -lt 4; $i++) {
    $bits = [Math]::Max(0, [Math]::Min(8, $prefix - 8 * $i))
    $mask = (255 -shl (8 - $bits)) -band 255
    $octets[$i] = $octets[$i] -band $mask
}
$cidr = ($octets -join '.') + '/' + $prefix
$scope = @{
    Name = $name; PolicyStore = 'PersistentStore'; Enabled = 'True'; Direction = 'Inbound'
    Action = 'Allow'; Protocol = 'TCP'; LocalPort = $Port; LocalAddress = $ipText
    RemoteAddress = $cidr; InterfaceAlias = $iface.InterfaceAlias; Profile = $firewallProfile
    EdgeTraversalPolicy = 'Block'
}
if ($existing) { Set-NetFirewallRule @scope -ErrorAction Stop | Out-Null }
else { New-NetFirewallRule @scope -DisplayName "Ukrytie Android Wi-Fi ($ipText port $Port)" -Group $group -ErrorAction Stop | Out-Null }
$applied = Get-NetFirewallRule -Name $name -PolicyStore ActiveStore -ErrorAction Stop
if (-not $applied -or $applied.Enabled -ne 'True' -or $applied.Action -ne 'Allow') { throw 'Windows did not activate the rule.' }
Write-Output "Allowed TCP $ipText port $Port from $cidr on $($iface.InterfaceAlias) ($firewallProfile)."
