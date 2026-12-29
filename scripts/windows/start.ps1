# Starts Podman's Linux machine and the library, and waits until it answers.
param([switch]$MachineOnly)
. (Join-Path $PSScriptRoot 'common.ps1')
Update-Path

$machine = Get-Machine
if ($machine -eq 'none') {
    & podman machine init
    if ($LASTEXITCODE -ne 0) { throw 'Podman could not create its Linux machine. If WSL was just installed, restart the computer first.' }
}
if ($machine -ne 'running') {
    & podman machine start
    if ($LASTEXITCODE -ne 0) { throw 'Podman could not start its Linux machine.' }
}
if ($MachineOnly) { return }

if ((Get-Container) -eq 'none') { throw 'The library is not set up yet. Run setup.ps1 first.' }
& podman start $Name | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'The library could not be started, see the message above.' }
foreach ($try in 1..60) {
    if (Get-Answer) { Write-Host 'The library is running.'; return }
    Start-Sleep -Milliseconds 500
}
throw "The library started but does not answer. Look at: podman logs $Name"
