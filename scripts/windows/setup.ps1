# Sets up the library, or updates it to the program in this folder. Safe to run again, the library is kept.
#   powershell -ExecutionPolicy Bypass -File scripts\windows\setup.ps1
# The options are remembered. -Lookups off uses only arXiv, see "What leaves the computer" in the README.
param(
    [string]$Library,
    [ValidateSet('on', 'off')][string]$Lookups,
    [ValidateSet('on', 'off')][string]$Autostart
)
. (Join-Path $PSScriptRoot 'common.ps1')
Update-Path
if (-not (Test-Command podman)) { throw 'Podman is not installed. Run install.ps1 first.' }

Write-Host '1/4 Starting Podman ...'
& (Join-Path $PSScriptRoot 'start.ps1') -MachineOnly
$container = Get-Container

$settings = Read-Settings
if ($Library) { $settings.Library = $Library }
if (-not $settings.Library -and $container -ne 'none') { $settings.Library = Get-MountedLibrary }
if (-not $settings.Library) { $settings.Library = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Research Library' }
if ($Lookups) { $settings.Lookups = $Lookups -eq 'on' }
if ($Autostart) { $settings.Autostart = $Autostart -eq 'on' }
$settings.RestartNeededSince = $null
New-Item -ItemType Directory -Force -Path $settings.Library | Out-Null
$settings.Library = (Resolve-Path $settings.Library).Path
Save-Settings $settings

Write-Host '2/4 Building the program, this takes a few minutes the first time ...'
& podman build -t $Image $Project
if ($LASTEXITCODE -ne 0) { throw 'The program could not be built, see the messages above. The library is unchanged.' }

Write-Host '3/4 Starting the library ...'
if ($container -ne 'none') {
    & podman rm -f $Name | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'The old version could not be stopped.' }
}
$mode = if ($settings.Lookups) { 'on' } else { 'off' }
$run = @(
    'run', '-d', '--name', $Name, '--restart=always', '--cap-drop=all', '--security-opt=no-new-privileges', '--read-only', '--tmpfs', '/tmp',
    '-e', "RESEARCH_LOOKUPS=$mode", '-p', '127.0.0.1:8765:8765', '-v', 'research-link-data:/data', '-v', "$($settings.Library):/library", $Image
)
& podman @run | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'The library could not be started, see the message above. Its data is safe in the volume research-link-data.' }
& (Join-Path $PSScriptRoot 'start.ps1')

Write-Host '4/4 Starting it with Windows ...'
$link = Get-AutostartLink
if ($link -and -not $settings.Autostart -and (Test-Path $link)) { Remove-Item $link }
if ($link -and $settings.Autostart) {
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
    $shortcut.TargetPath = 'powershell.exe'
    $shortcut.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$(Join-Path $PSScriptRoot 'start.ps1')`""
    $shortcut.Save()
}

Write-Host ''
Write-Host "Done. PDFs go into: $(Join-Path $settings.Library 'inbox')"
