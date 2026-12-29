# Installs what the library needs and is missing: WSL (part of Windows) and Podman. Windows asks for permission.
. (Join-Path $PSScriptRoot 'common.ps1')
Update-Path
$settings = Read-Settings

if ((Test-Command wsl) -and ($null -ne (Read-Native wsl @('--status')))) {
    Write-Host 'WSL is there already.'
} else {
    Write-Host 'Installing WSL. Windows asks for permission in its own window ...'
    try {
        $run = Start-Process -FilePath wsl -ArgumentList '--install', '--no-distribution' -Verb RunAs -Wait -PassThru
    } catch { throw 'WSL was not installed: permission was refused, or this account is not an administrator.' }
    if ($run.ExitCode -notin 0, 3010) { throw "WSL could not be installed (code $($run.ExitCode)). Run Windows Update, restart, and try again." }
    $settings.RestartNeededSince = (Get-Date).ToUniversalTime().ToString('o')
    Save-Settings $settings
}

if (Test-Command podman) {
    Write-Host 'Podman is there already.'
} else {
    if (-not (Test-Command winget)) { throw 'winget is missing. Install Podman from https://podman.io instead, then run this again.' }
    Write-Host 'Installing Podman. Windows may ask for permission ...'
    & winget install -e --id RedHat.Podman --accept-package-agreements --accept-source-agreements
    Update-Path
    if (-not (Test-Command podman)) { throw 'Podman could not be installed, see the messages above.' }
}

if ($settings.RestartNeededSince) { Write-Host 'Restart the computer now (Restart, not Shut down).' } else { Write-Host 'Everything is installed.' }
