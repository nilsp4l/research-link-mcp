# Shared by the other scripts here. Works in Windows PowerShell 5.1, which every Windows has.
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { Write-Verbose 'no console' }

$Repository = 'https://github.com/nilsp4l/research-link-mcp'
$Image = 'localhost/research-link-mcp'
$Name = 'research-link-mcp'
$Health = 'http://127.0.0.1:8765/health'
$Project = (Resolve-Path (Join-Path (Join-Path $PSScriptRoot '..') '..')).Path
$SettingsFile = Join-Path (Join-Path $env:LOCALAPPDATA 'research-link-mcp') 'settings.json'

function Update-Path {
    # A program that was installed just now is not on the PATH of windows that are open already.
    $all = @($env:Path -split [IO.Path]::PathSeparator)
    foreach ($scope in 'Machine', 'User') { $all += @([Environment]::GetEnvironmentVariable('Path', $scope) -split ';') }
    $env:Path = ($all | Where-Object { $_ } | Select-Object -Unique) -join [IO.Path]::PathSeparator
}

function Test-Command([string]$Command) { [bool](Get-Command $Command -ErrorAction SilentlyContinue) }

function Read-Native([string]$Command, [string[]]$Arguments) {
    # Output of a program, or nothing if it fails. In PowerShell 5.1 its warnings would otherwise count as errors.
    $ErrorActionPreference = 'SilentlyContinue'
    $out = & $Command @Arguments 2>$null
    if ($LASTEXITCODE -eq 0) { ($out | Out-String).Trim() }
}

function Read-Settings {
    $s = @{ Library = $null; Lookups = $true; Autostart = $true; RestartNeededSince = $null }
    if (Test-Path $SettingsFile) {
        $saved = Get-Content -Raw -Encoding UTF8 $SettingsFile | ConvertFrom-Json
        foreach ($key in @($s.Keys)) { if ($null -ne $saved.$key) { $s[$key] = $saved.$key } }
    }
    $s
}

function Save-Settings([hashtable]$Settings) {
    New-Item -ItemType Directory -Force -Path (Split-Path $SettingsFile) | Out-Null
    $Settings | ConvertTo-Json | Set-Content -Encoding UTF8 $SettingsFile
}

function Get-Machine {
    # none, stopped or running
    $list = Read-Native podman @('machine', 'list', '--format', 'json')
    $machines = @(if ($list) { $list | ConvertFrom-Json | ForEach-Object { $_ } })
    if ($machines.Count -eq 0) { 'none' } elseif ($machines | Where-Object { $_.Running }) { 'running' } else { 'stopped' }
}

function Get-Container {
    # none, stopped or running
    $state = Read-Native podman @('container', 'inspect', '--format', '{{.State.Status}}', $Name)
    if (-not $state) { 'none' } elseif ($state -eq 'running') { 'running' } else { 'stopped' }
}

function Get-MountedLibrary {
    # The folder that an existing installation uses, as a Windows path
    $format = '{{range .Mounts}}{{if eq .Destination "/library"}}{{.Source}}{{end}}{{end}}'
    $source = Read-Native podman @('container', 'inspect', '--format', $format, $Name)
    if ($source -match '^/mnt/([a-z])/(.+)$') { $Matches[1].ToUpper() + ':\' + ($Matches[2] -replace '/', '\') } else { $source }
}

function Get-Answer {
    # What the library says about itself, or nothing
    try { Invoke-RestMethod -Uri $Health -TimeoutSec 3 } catch { $null }
}

function Get-ChatFolder {
    # Where the Claude app keeps its config. The version from the Store has a folder of its own.
    $all = @(Join-Path $env:APPDATA 'Claude')
    $packages = Join-Path $env:LOCALAPPDATA 'Packages'
    if (Test-Path $packages) {
        $all += @(Get-ChildItem -Directory $packages -Filter 'Claude_*' | ForEach-Object { Join-Path $_.FullName 'LocalCache/Roaming/Claude' })
    }
    $all | Where-Object { Test-Path $_ }
}

function Get-AutostartLink {
    $folder = [Environment]::GetFolderPath('Startup')
    if ($folder) { Join-Path $folder 'Research Library.lnk' }
}
