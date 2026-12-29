# Connects the Chat tab of the Claude app to the library. Keeps everything else in its config file, and a copy of the old one.
. (Join-Path $PSScriptRoot 'common.ps1')
Update-Path
if (-not (Test-Command podman)) { throw 'Podman is not installed. Set up the library first.' }

$folders = @(Get-ChatFolder)
if ($folders.Count -eq 0) { throw 'The Claude app was not found. Install it, open it once, and try again.' }
# The full path, because the app may have been started before Podman was installed
$server = [pscustomobject]@{ command = (Get-Command podman).Source; args = @('exec', '-i', $Name, 'research-link', 'stdio') }

foreach ($folder in $folders) {
    $file = Join-Path $folder 'claude_desktop_config.json'
    $config = [pscustomobject]@{}
    if ((Test-Path $file) -and (Get-Content -Raw -Encoding UTF8 $file)) {
        try { $config = Get-Content -Raw -Encoding UTF8 $file | ConvertFrom-Json } catch { throw "$file is not valid JSON, so it was not changed." }
        Copy-Item $file "$file.$(Get-Date -Format 'yyyyMMdd-HHmmss').bak"
    }
    if (-not $config.mcpServers) { $config | Add-Member -Force mcpServers ([pscustomobject]@{}) }
    $config.mcpServers | Add-Member -Force 'research-link' $server
    # Without the byte order mark that PowerShell 5.1 would write, JSON readers can stumble over it
    [IO.File]::WriteAllText($file, ($config | ConvertTo-Json -Depth 50), (New-Object Text.UTF8Encoding $false))
    Write-Host "Connected in $file"
}
Write-Host 'Quit the Claude app completely (also its icon next to the clock) and open it again.'
