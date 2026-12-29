# Gets the newest version of the program and sets it up. Makes a backup of the library first.
. (Join-Path $PSScriptRoot 'common.ps1')
Update-Path

if (-not (Get-Answer)) { throw 'The library is not running, so it cannot be backed up. Run start.ps1 first.' }
$backup = Read-Native podman @('exec', $Name, 'research-link', 'backup')
if (-not $backup) { throw 'The backup failed, so nothing was updated.' }
Write-Host "Backup: $backup"

if ((Test-Path (Join-Path $Project '.git')) -and (Test-Command git)) {
    & git -C $Project pull --ff-only
    if ($LASTEXITCODE -ne 0) { throw 'git could not get the new version, see the message above. Nothing was changed.' }
} else {
    $work = Join-Path ([IO.Path]::GetTempPath()) ('research-link-' + [guid]::NewGuid())
    New-Item -ItemType Directory $work | Out-Null
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $ProgressPreference = 'SilentlyContinue'  # the progress bar makes downloads very slow in PowerShell 5.1
        $zip = Join-Path $work 'new.zip'
        Invoke-WebRequest -UseBasicParsing -Uri "$Repository/archive/refs/heads/main.zip" -OutFile $zip
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $work)
        $new = @(Get-ChildItem -Directory $work)[0].FullName
        if (-not (Test-Path (Join-Path $new 'scripts/windows/setup.ps1'))) { throw 'The download is not complete. Nothing was changed.' }
        Get-ChildItem -LiteralPath $new -Force | Copy-Item -Destination $Project -Recurse -Force
    } finally { Remove-Item -Recurse -Force $work }
}

# The new setup.ps1, in a process of its own because this one still has the old functions
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'setup.ps1')
if ($LASTEXITCODE -ne 0) { throw "The new version could not be set up. Your library is safe, the backup is $backup." }
