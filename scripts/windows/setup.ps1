# Sets up the research library on Windows, or updates it. Safe to run again, the library is kept.
#   powershell -ExecutionPolicy Bypass -File scripts\windows\setup.ps1
param(
    [string]$Library = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Research Library'),
    [switch]$NoAutostart
)
$ErrorActionPreference = 'Stop'
$image = 'localhost/research-link-mcp'
$name = 'research-link-mcp'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

function Invoke-Podman {
    & podman @args
    if ($LASTEXITCODE -ne 0) { throw "podman $($args[0]) failed, see the message above" }
}

if (-not (Get-Command podman -ErrorAction SilentlyContinue)) {
    Write-Host 'Podman is not installed. Run this, restart the computer, then run this script again:'
    Write-Host '    winget install -e --id RedHat.Podman'
    exit 1
}

Write-Host '1/4 Starting Podman ...'
& (Join-Path $PSScriptRoot 'start.ps1') -MachineOnly

Write-Host '2/4 Building the program, this takes a few minutes the first time ...'
Invoke-Podman build -t $image $project

Write-Host '3/4 Starting the library ...'
New-Item -ItemType Directory -Force -Path $Library | Out-Null
& podman container exists $name
if ($LASTEXITCODE -eq 0) { Invoke-Podman rm -f $name | Out-Null }
Invoke-Podman run -d --name $name --restart=always --cap-drop=all --security-opt=no-new-privileges --read-only --tmpfs /tmp `
    -p 127.0.0.1:8765:8765 -v research-link-data:/data -v "${Library}:/library" $image | Out-Null
& (Join-Path $PSScriptRoot 'start.ps1')

Write-Host '4/4 Starting it with Windows ...'
$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'Research Library.lnk'
if ($NoAutostart) {
    if (Test-Path $link) { Remove-Item $link }
} else {
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
    $shortcut.TargetPath = 'powershell.exe'
    $shortcut.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$(Join-Path $PSScriptRoot 'start.ps1')`""
    $shortcut.Save()
}

Write-Host ''
Write-Host "Done. Put PDFs into: $(Join-Path $Library 'inbox')"
Write-Host 'Connect Claude Code once with:'
Write-Host '    claude mcp add --transport http --scope user research-link http://localhost:8765/mcp'
