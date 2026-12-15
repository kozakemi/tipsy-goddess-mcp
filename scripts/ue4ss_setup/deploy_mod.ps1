<#
.SYNOPSIS
    Idempotently deploys the TipsyGoddessMCP RE-UE4SS Lua Bridge mod into
    PUKEY GODDESS SHOT TRICK's ue4ss/Mods/TipsyGoddessMCP/ directory and enables it in mods.txt.

.DESCRIPTION
    - Refuses to modify files while PUKEY GODDESS SHOT TRICK is running.
    - Syncs ue4ss_mod/TipsyGoddessMCP/ (Scripts/*.lua + assets\ + enabled.txt) cleanly into
      <GameRoot>\PUKEY_GODDESS_SHOT_TRICK\Binaries\Win64\ue4ss\Mods\TipsyGoddessMCP\.
    - Mirrors the bridge and installs its isolated TipsyGoddessInput companion.
    - Idempotently ensures `TipsyGoddessMCP : 1` (or `0` with -Disable) in mods.txt without
      disturbing any unrelated mod entries or comments.
    - Creates the default shared IPC directory (%LOCALAPPDATA%\TipsyGoddessMCP\ipc) so the
      pure-Lua bridge never needs runtime mkdir.

.EXAMPLE
    .\scripts\ue4ss_setup\deploy_mod.ps1
    .\scripts\ue4ss_setup\deploy_mod.ps1 -Disable
    .\scripts\ue4ss_setup\deploy_mod.ps1 -GameRoot "C:\Program Files (x86)\Steam\steamapps\common\PUKEY_GODDESS_SHOT_TRICK"
#>
param(
    [string]$GameRoot = "",
    [string]$IpcDir = "",
    [switch]$Disable
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "resolve_game_root.ps1")
$GameRoot = Resolve-TipsyGameRoot -GameRoot $GameRoot

# 1. Refuse to modify while game is running
$running = Get-Process | Where-Object { $_.ProcessName -like "*PUKEY*" -or $_.ProcessName -like "*Bacchus*" }
if ($running) {
    throw "PUKEY GODDESS SHOT TRICK is currently running. Close the game cleanly before deploying TipsyGoddessMCP."
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$srcModDir = Join-Path $repoRoot "ue4ss_mod\TipsyGoddessMCP"
$srcScriptsDir = Join-Path $srcModDir "Scripts"

if (-not (Test-Path $srcScriptsDir)) {
    throw "Source mod Scripts directory not found: $srcScriptsDir"
}

$win64Dir = Join-Path $GameRoot "PUKEY_GODDESS_SHOT_TRICK\Binaries\Win64"
$ue4ssDir = Join-Path $win64Dir "ue4ss"
$modsDir  = Join-Path $ue4ssDir "Mods"
$modsTxt  = Join-Path $modsDir "mods.txt"

if (-not (Test-Path $modsDir)) {
    throw "RE-UE4SS Mods directory not found: $modsDir. Run install_ue4ss.ps1 first."
}

$modName = "TipsyGoddessMCP"
$dstModDir = Join-Path $modsDir $modName
$dstScriptsDir = Join-Path $dstModDir "Scripts"

# A release archive can be installed without Git. Never label an untracked build as HEAD.
$build = "unversioned"
if ((Test-Path (Join-Path $repoRoot ".git")) -and (Get-Command git -ErrorAction SilentlyContinue)) {
    $revision = git -C $repoRoot rev-parse --short=12 HEAD
    if ($LASTEXITCODE -ne 0) { throw "Cannot identify deployment revision." }
    $changes = git -C $repoRoot status --porcelain --untracked-files=all -- ue4ss_mod/TipsyGoddessMCP/Scripts ue4ss_mod/TipsyGoddessInput/Scripts
    if ($LASTEXITCODE -ne 0) { throw "Cannot check script changes." }
    $build = if ($changes) { "$revision-dirty" } else { $revision }
}

# Isolate key callbacks from the Lua state used for engine hooks.
$inputName = "TipsyGoddessInput"
$inputScripts = Join-Path $modsDir "$inputName\Scripts"
New-Item -ItemType Directory -Force -Path $inputScripts | Out-Null
Copy-Item -LiteralPath (Join-Path $repoRoot "ue4ss_mod\$inputName\Scripts\main.lua") -Destination $inputScripts -Force

# 2. Sync Scripts/*.lua cleanly (idempotent mirror inside TipsyGoddessMCP\Scripts only)
New-Item -ItemType Directory -Force -Path $dstScriptsDir | Out-Null

$srcLuaFiles = Get-ChildItem -Path $srcScriptsDir -Filter "*.lua" -File
$srcNames = @{}
foreach ($f in $srcLuaFiles) {
    $srcNames[$f.Name] = $true
    Copy-Item -Path $f.FullName -Destination (Join-Path $dstScriptsDir $f.Name) -Force
}

# Remove stale .lua files in destination Scripts/ that no longer exist in source
$dstLuaFiles = Get-ChildItem -Path $dstScriptsDir -Filter "*.lua" -File -ErrorAction SilentlyContinue
foreach ($df in $dstLuaFiles) {
    if (-not $srcNames.ContainsKey($df.Name)) {
        Remove-Item -Path $df.FullName -Force
    }
}

if ($build -eq "unversioned" -or $build.EndsWith("-dirty")) {
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss-fffffff"
    $snapshot = Join-Path $env:LOCALAPPDATA "TipsyGoddessMCP\diagnostics\$stamp-$build"
    New-Item -ItemType Directory -Path $snapshot -Force | Out-Null
    Copy-Item -LiteralPath $dstScriptsDir -Destination $snapshot -Recurse
    Copy-Item -LiteralPath $inputScripts -Destination (Join-Path $snapshot $inputName) -Recurse
    $build = "$stamp-$build"
}
Set-Content -LiteralPath (Join-Path $dstModDir "build.txt") -Value $build -Encoding ASCII
Write-Host "[Deploy] Lua build: $build"

# 2b. Mirror the runtime card art, choice backdrop, stamp and cinematic clips.
$srcAssetsDir = Join-Path $srcModDir "assets"
$dstAssetsDir = Join-Path $dstModDir "assets"
$assetCount = 0
if (Test-Path $srcAssetsDir) {
    $assetRelNames = @{}
    foreach ($f in (Get-ChildItem -Path $srcAssetsDir -Recurse -File)) {
        $rel = $f.FullName.Substring($srcAssetsDir.Length + 1)
        $assetRelNames[$rel] = $true
        $target = Join-Path $dstAssetsDir $rel
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
        Copy-Item -Path $f.FullName -Destination $target -Force
        $assetCount++
    }
    foreach ($df in (Get-ChildItem -Path $dstAssetsDir -Recurse -File -ErrorAction SilentlyContinue)) {
        $rel = $df.FullName.Substring($dstAssetsDir.Length + 1)
        if (-not $assetRelNames.ContainsKey($rel)) {
            Remove-Item -Path $df.FullName -Force
        }
    }
}

# 3. Manage enabled.txt marker
$dstEnabled = Join-Path $dstModDir "enabled.txt"
if ($Disable) {
    foreach ($marker in @($dstEnabled, (Join-Path $modsDir "$inputName\enabled.txt"))) {
        if (Test-Path -LiteralPath $marker -PathType Leaf) {
            Remove-Item -LiteralPath $marker -Force
        }
    }
} else {
    Set-Content -Path $dstEnabled -Value "" -NoNewline -Encoding UTF8
}

# 4. Idempotently update mods.txt without touching unrelated mods
$desiredValue = if ($Disable) { "0" } else { "1" }
$desiredLine = "${inputName} : $desiredValue`r`n${modName} : ${desiredValue}"

if (Test-Path $modsTxt) {
    $lines = Get-Content -Path $modsTxt -Encoding UTF8
    $newLines = New-Object System.Collections.Generic.List[string]
    $found = $false
    $inserted = $false

    foreach ($line in $lines) {
        if ($line -match "^\s*${inputName}\s*:\s*[01]\s*$") { continue }
        if ($line -match "^\s*${modName}\s*:\s*[01]\s*$") {
            if (-not $found) {
                $newLines.Add($desiredLine)
                $found = $true
            }
            # Deduplicate if an extra copy ever existed
            continue
        }
        # Insert right before built-in Keybinds section comment if not yet found
        if (-not $found -and -not $inserted -and $line -match "^\s*;\s*Built-in keybinds") {
            $newLines.Add($desiredLine)
            $newLines.Add("")
            $found = $true
            $inserted = $true
        }
        $newLines.Add($line)
    }

    if (-not $found) {
        $newLines.Add($desiredLine)
    }

    # Write cleanly with CRLF and UTF-8 (no BOM) so UE4SS parser reads cleanly
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($modsTxt, ($newLines -join "`r`n") + "`r`n", $utf8NoBom)
} else {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($modsTxt, $desiredLine + "`r`n", $utf8NoBom)
}

# 5. Ensure shared IPC directory exists (pure-Lua bridge does zero mkdir at runtime)
if ([string]::IsNullOrWhiteSpace($IpcDir)) {
    $IpcDir = Join-Path $env:LOCALAPPDATA "TipsyGoddessMCP\ipc"
}
New-Item -ItemType Directory -Force -Path $IpcDir | Out-Null

# 5b. Generate zero-console-flash VBScript helpers inside TipsyGoddessMCP\bin\
$dstBinDir = Join-Path $dstModDir "bin"
New-Item -ItemType Directory -Force -Path $dstBinDir | Out-Null

$pythonwExe = Join-Path $repoRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonwExe)) {
    $pythonwExe = Join-Path $repoRoot ".venv\Scripts\python.exe"
}
$configToml = Join-Path $repoRoot "config.toml"
$configArg = if (Test-Path $configToml) { " --config """"$configToml""""" } else { "" }
$pidFilePath = Join-Path $env:LOCALAPPDATA "TipsyGoddessMCP\server.pid"
$launchPyw = Join-Path $dstBinDir "launch_mcp.pyw"

$launchPywContent = @'
import os
import runpy
import sys


def main() -> None:
    log_dir = os.path.join(os.environ.get("LOCALAPPDATA", "."), "TipsyGoddessMCP")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "server.log")
    if sys.stdout is None or sys.stderr is None:
        log_fh = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_fh
        if sys.stderr is None:
            sys.stderr = log_fh
    sys.argv = [
        "mcp_server",
        "--auto-exit-with-game",
        "--host",
        "127.0.0.1",
        "--port",
        "47651",
    ] + sys.argv[1:]
    runpy.run_module("mcp_server", run_name="__main__")


if __name__ == "__main__":
    main()
'@

$startVbs = @"
Option Explicit
Dim sh, cmd
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "$repoRoot"
cmd = """$pythonwExe"" ""$launchPyw""$configArg"
sh.Run cmd, 0, False
"@

$stopVbs = @"
Option Explicit
On Error Resume Next
Dim http, fso, ts, pidText, pidVal, wmi, procs, proc
Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
http.setTimeouts 500, 500, 1000, 1500
http.Open "POST", "http://127.0.0.1:47651/shutdown", False
http.Send ""
If Err.Number = 0 And http.Status >= 200 And http.Status < 300 Then
    WScript.Quit 0
End If
Err.Clear
Set fso = CreateObject("Scripting.FileSystemObject")
If fso.FileExists("$pidFilePath") Then
    Set ts = fso.OpenTextFile("$pidFilePath", 1)
    pidText = Trim(ts.ReadLine)
    ts.Close
    If IsNumeric(pidText) Then
        pidVal = CLng(pidText)
        Set wmi = GetObject("winmgmts:\\.\root\cimv2")
        Set procs = wmi.ExecQuery("Select * from Win32_Process Where ProcessId = " & pidVal)
        For Each proc In procs
            proc.Terminate()
        Next
    End If
    fso.DeleteFile "$pidFilePath", True
End If
"@

$copyVbs = @"
Option Explicit
Dim seat, url, sh
seat = "goddess"
If WScript.Arguments.Count > 0 Then
    If LCase(WScript.Arguments(0)) = "player" Then
        seat = "player"
    End If
End If
url = "http://127.0.0.1:47651/mcp/" & seat
Set sh = CreateObject("WScript.Shell")
sh.Run "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -Command ""Set-Clipboard -Value '" & url & "'""", 0, False
"@

$asciiEnc = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($launchPyw, $launchPywContent.Replace("`r`n", "`n").Replace("`n", "`r`n"), $asciiEnc)
[System.IO.File]::WriteAllText((Join-Path $dstBinDir "start_mcp.vbs"), $startVbs.Replace("`r`n", "`n").Replace("`n", "`r`n"), $asciiEnc)
[System.IO.File]::WriteAllText((Join-Path $dstBinDir "stop_mcp.vbs"), $stopVbs.Replace("`r`n", "`n").Replace("`n", "`r`n"), $asciiEnc)
[System.IO.File]::WriteAllText((Join-Path $dstBinDir "copy_clipboard.vbs"), $copyVbs.Replace("`r`n", "`n").Replace("`n", "`r`n"), $asciiEnc)

# 6. Summary
Write-Host "[Deploy] Synced $($srcLuaFiles.Count) Lua module(s) -> $dstScriptsDir"
Write-Host "[Deploy] Synced $assetCount asset file(s)   -> $dstAssetsDir"
Write-Host "[Deploy] Generated 3 bin helper(s) -> $dstBinDir"
Write-Host "[Deploy] Mod status in mods.txt : $desiredLine"
Write-Host "[Deploy] enabled.txt present    : $(Test-Path $dstEnabled)"
Write-Host "[Deploy] Shared IPC directory   : $IpcDir"
