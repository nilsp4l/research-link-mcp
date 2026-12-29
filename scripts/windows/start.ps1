# Starts Podman's Linux machine and the library, and waits until it answers.
param([switch]$MachineOnly)
$ErrorActionPreference = 'Stop'

$machines = @(& podman machine list --format json | Out-String | ConvertFrom-Json | ForEach-Object { $_ })
if ($machines.Count -eq 0) {
    & podman machine init
    if ($LASTEXITCODE -ne 0) { throw 'Podman could not create its Linux machine. WSL may be missing: run "wsl --install", restart, try again.' }
}
if (-not ($machines | Where-Object { $_.Running })) {
    & podman machine start
    if ($LASTEXITCODE -ne 0) { throw 'Podman could not start its Linux machine.' }
}
if ($MachineOnly) { return }

& podman start research-link-mcp | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'The library is not set up yet. Run setup.ps1 first.' }
foreach ($try in 1..60) {
    try {
        Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health' -TimeoutSec 2 | Out-Null
        Write-Host 'The library is running.'
        return
    } catch { Start-Sleep -Milliseconds 500 }
}
throw 'The library started but does not answer. Look at: podman logs research-link-mcp'
