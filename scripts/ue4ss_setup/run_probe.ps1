<#
.SYNOPSIS
    Sends a file-based command to the running BacchusProbe UE4SS Lua mod and prints output.

.EXAMPLE
    .\run_probe.ps1 -Command ping
    .\run_probe.ps1 -Command probe_all
    .\run_probe.ps1 -Command dump_sdk
#>
param(
    [ValidateSet("ping", "probe_all", "dump_sdk", "dump_jmap", "dump_objects", "lua")]
    [string]$Command = "probe_all",
    [string]$GameRoot = "",
    [int]$TimeoutSeconds = 60
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "resolve_game_root.ps1")
$GameRoot = Resolve-TipsyGameRoot -GameRoot $GameRoot

$ue4ssDir = Join-Path $GameRoot "PUKEY_GODDESS_SHOT_TRICK\Binaries\Win64\ue4ss"
$cmdFile  = Join-Path $ue4ssDir "probe_cmd.txt"
$outFile  = Join-Path $ue4ssDir "probe_out.txt"
$doneFile = Join-Path $ue4ssDir "probe_done.txt"

$proc = Get-Process | Where-Object { $_.ProcessName -eq "PUKEY_GODDESS_SHOT_TRICK-Win64-Shipping" }
if (-not $proc) {
    throw "Game is not running. Launch PUKEY GODDESS SHOT TRICK via Steam first."
}

if (Test-Path $doneFile) { Remove-Item $doneFile -Force }
Set-Content -Path $cmdFile -Value $Command -NoNewline -Encoding ASCII

$sw = [System.Diagnostics.Stopwatch]::StartNew()
while ($sw.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
    if (Test-Path $doneFile) { break }
    Start-Sleep -Milliseconds 500
}

if (-not (Test-Path $doneFile)) {
    throw "Timed out waiting for BacchusProbe to finish '$Command' after ${TimeoutSeconds}s."
}

Write-Host "=== Status: $(Get-Content $doneFile -Raw) ==="
Get-Content $outFile
