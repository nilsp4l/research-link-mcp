# Looks at what is installed and running, changes nothing. Prints JSON, 'next' says what to do.
. (Join-Path $PSScriptRoot 'common.ps1')
Update-Path

$settings = Read-Settings
$podman = Test-Command podman
$machine = if ($podman) { Get-Machine } else { 'none' }
# A machine that exists proves that WSL works. Asking WSL can be slow.
$wsl = ($machine -ne 'none') -or ((Test-Command wsl) -and ($null -ne (Read-Native wsl @('--status'))))
$container = if ($machine -eq 'running') { Get-Container } else { 'unknown' }
$answer = Get-Answer
$here = (Select-String -Path (Join-Path $Project 'src/research_link/__init__.py') -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value

$virtualization = $true
$restart = $false
if (-not $wsl) {
    try {
        $computer = Get-CimInstance Win32_ComputerSystem
        $virtualization = $computer.HypervisorPresent -or [bool](Get-CimInstance Win32_Processor | Where-Object { $_.VirtualizationFirmwareEnabled })
    } catch { $virtualization = $null }
}
if ($settings.RestartNeededSince) {
    try {
        $restart = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime() -lt ([datetime]$settings.RestartNeededSince).ToUniversalTime()
    } catch { $restart = -not $wsl }
}

$next = if ($answer) { if ($answer.version -eq $here) { 'ready' } else { 'setup' } }
elseif ($restart) { 'restart' }
elseif ($virtualization -eq $false) { 'turn_on_virtualization' }
elseif (-not ($wsl -and $podman)) { 'install' }
elseif ($machine -eq 'none' -or $container -eq 'none') { 'setup' }
elseif ($machine -eq 'stopped' -or $container -eq 'stopped') { 'start' }
else { 'broken' }

$library = $settings.Library
if (-not $library -and $container -in 'running', 'stopped') { $library = Get-MountedLibrary }
$link = Get-AutostartLink
$chat = @(Get-ChatFolder)
$connected = @($chat | Where-Object {
        $file = Join-Path $_ 'claude_desktop_config.json'
        (Test-Path $file) -and (Select-String -Quiet -SimpleMatch -Path $file -Pattern '"research-link"')
    })
[ordered]@{
    next               = $next
    wsl                = $wsl
    virtualization     = $virtualization
    restart_needed     = $restart
    podman             = $podman
    podman_machine     = $machine
    container          = $container
    answers            = [bool]$answer
    running_version    = if ($answer) { $answer.version } else { $null }
    project_version    = $here
    library_folder     = $library
    starts_with_windows = [bool]($link -and (Test-Path $link))
    chat_tab           = if ($chat.Count -eq 0) { 'no Claude app' } elseif ($connected.Count) { 'connected' } else { 'not connected' }
    log                = if ($next -eq 'broken') { @((Read-Native podman @('logs', '--tail', '15', $Name)) -split "`n") } else { $null }
} | ConvertTo-Json
