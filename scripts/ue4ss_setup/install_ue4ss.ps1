<#
.SYNOPSIS
    Downloads, installs, and configures RE-UE4SS (UE 5.8 compatible) for
    PUKEY GODDESS SHOT TRICK (Steam AppID 4150720, UE 5.8 CL-58902052).

.DESCRIPTION
    - Downloads RE-UE4SS (default: v4.0.0-37-ge88ee20e) directly, or via optional `-Proxy` / local `-ZipPath`.
    - Extracts dwmapi.dll and ue4ss/ into <GameRoot>\PUKEY_GODDESS_SHOT_TRICK\Binaries\Win64\.
    - Disables the three crash-prone ClientRestart example mods
      (CheatManagerEnablerMod, ConsoleCommandsMod, ConsoleEnablerMod) across mods.txt,
      mods.json (if present), and enabled.txt markers.
    - Disables external UE4SS debug console & GUI console windows by default (zero extra
      windows on game launch; UE4SS.log still writes to disk; pass -EnableDebugConsole
      to re-enable them), and configures hot-reload (Ctrl+R) and offset/size dumping in
      UE4SS-settings.ini.
    - Optionally installs the BacchusProbe diagnostic Lua mod (disabled by default unless
      -EnableProbe is passed).

.EXAMPLE
    .\install_ue4ss.ps1
    .\install_ue4ss.ps1 -GameRoot "D:\SteamLibrary\steamapps\common\PUKEY_GODDESS_SHOT_TRICK"
    .\install_ue4ss.ps1 -EnableProbe
    .\install_ue4ss.ps1 -Proxy "http://127.0.0.1:<port>"
    .\install_ue4ss.ps1 -ZipPath "C:\path\to\UE4SS_v4.0.0-37-ge88ee20e.zip"
#>
param(
    [string]$GameRoot = "",
    [string]$DownloadUrl = "https://github.com/UE4SS-RE/RE-UE4SS/releases/download/experimental2/UE4SS_v4.0.0-37-ge88ee20e.zip",
    [string]$Proxy = "",
    [string]$ZipPath = "",
    [switch]$EnableProbe,
    [switch]$EnableDebugConsole,
    [switch]$DisableGuiConsole
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "resolve_game_root.ps1")
$GameRoot = Resolve-TipsyGameRoot -GameRoot $GameRoot

# 1. Refuse to modify while game is running
$running = Get-Process | Where-Object { $_.ProcessName -like "*PUKEY*" -or $_.ProcessName -like "*Bacchus*" }
if ($running) {
    throw "PUKEY GODDESS SHOT TRICK is currently running. Close the game cleanly before installing/updating UE4SS."
}

$win64Dir = Join-Path $GameRoot "PUKEY_GODDESS_SHOT_TRICK\Binaries\Win64"
$exePath  = Join-Path $win64Dir "PUKEY_GODDESS_SHOT_TRICK-Win64-Shipping.exe"
if (-not (Test-Path $exePath)) {
    throw "Game executable not found at: $exePath"
}

# 2. Download or use local archive
$tempDir = Join-Path $env:TEMP "tipsy_goddess_ue4ss_setup"
New-Item -ItemType Directory -Force -Path $tempDir | Out-Null

if ([string]::IsNullOrWhiteSpace($ZipPath)) {
    $fileName = Split-Path $DownloadUrl -Leaf
    $ZipPath = Join-Path $tempDir $fileName
    if (-not (Test-Path $ZipPath)) {
        Write-Host "[UE4SS Setup] Downloading $DownloadUrl ..."
        $iwrParams = @{
            Uri             = $DownloadUrl
            OutFile         = $ZipPath
            UseBasicParsing = $true
        }
        if (-not [string]::IsNullOrWhiteSpace($Proxy)) {
            $iwrParams["Proxy"] = $Proxy
        }
        Invoke-WebRequest @iwrParams
    } else {
        Write-Host "[UE4SS Setup] Reusing cached archive: $ZipPath"
    }
}

if (-not (Test-Path $ZipPath)) {
    throw "Archive not found: $ZipPath"
}

# 3. Extract into Binaries\Win64\
Write-Host "[UE4SS Setup] Extracting to $win64Dir ..."
Expand-Archive -Path $ZipPath -DestinationPath $win64Dir -Force

$ue4ssDir    = Join-Path $win64Dir "ue4ss"
$settingsIni = Join-Path $ue4ssDir "UE4SS-settings.ini"
$modsDir     = Join-Path $ue4ssDir "Mods"
$modsTxt     = Join-Path $modsDir "mods.txt"
$modsJson    = Join-Path $modsDir "mods.json"

if (-not (Test-Path $settingsIni)) {
    throw "UE4SS-settings.ini not found after extraction: $settingsIni"
}

# 4. Disable crash-prone ClientRestart example mods (known PUKEY UE 5.8 crash pitfall)
$incompatibleMods = @(
    "CheatManagerEnablerMod",
    "ConsoleCommandsMod",
    "ConsoleEnablerMod"
)

if (Test-Path $modsTxt) {
    $txtContent = Get-Content -Path $modsTxt -Raw
    foreach ($modName in $incompatibleMods) {
        $txtContent = [regex]::Replace($txtContent, "(?m)^(\s*${modName}\s*:\s*)1\b", '${1}0')
    }
    Set-Content -Path $modsTxt -Value $txtContent -NoNewline -Encoding UTF8
    Write-Host "[UE4SS Setup] Disabled incompatible example mods in mods.txt."
}

foreach ($modName in $incompatibleMods) {
    $marker = Join-Path (Join-Path $modsDir $modName) "enabled.txt"
    if (Test-Path $marker) {
        Remove-Item $marker -Force
    }
}

if (Test-Path $modsJson) {
    $jsonObj = Get-Content -Path $modsJson -Raw | ConvertFrom-Json
    foreach ($entry in $jsonObj) {
        if ($incompatibleMods -contains $entry.mod_name) {
            $entry.mod_enabled = $false
        }
    }
    $jsonObj | ConvertTo-Json -Depth 4 | Set-Content -Path $modsJson -Encoding UTF8
    Write-Host "[UE4SS Setup] Disabled incompatible example mods in mods.json."
}

# 5. Configure UE4SS-settings.ini (hide both UE4SS console & GUI windows by default; UE4SS.log still logs to disk)
$ini = Get-Content -Path $settingsIni -Raw
$ini = [regex]::Replace($ini, "(?m)^EnableHotReloadSystem\s*=\s*\d+", "EnableHotReloadSystem = 1")
$ini = [regex]::Replace($ini, "(?m)^DumpOffsetsAndSizes\s*=\s*\d+", "DumpOffsetsAndSizes = 1")

if ($EnableDebugConsole -and (-not $DisableGuiConsole)) {
    $ini = [regex]::Replace($ini, "(?m)^ConsoleEnabled\s*=\s*\d+", "ConsoleEnabled = 1")
    $ini = [regex]::Replace($ini, "(?m)^GuiConsoleEnabled\s*=\s*\d+", "GuiConsoleEnabled = 1")
    $ini = [regex]::Replace($ini, "(?m)^GuiConsoleVisible\s*=\s*\d+", "GuiConsoleVisible = 1")
} elseif ($EnableDebugConsole) {
    $ini = [regex]::Replace($ini, "(?m)^ConsoleEnabled\s*=\s*\d+", "ConsoleEnabled = 1")
    $ini = [regex]::Replace($ini, "(?m)^GuiConsoleEnabled\s*=\s*\d+", "GuiConsoleEnabled = 0")
    $ini = [regex]::Replace($ini, "(?m)^GuiConsoleVisible\s*=\s*\d+", "GuiConsoleVisible = 0")
} else {
    $ini = [regex]::Replace($ini, "(?m)^ConsoleEnabled\s*=\s*\d+", "ConsoleEnabled = 0")
    $ini = [regex]::Replace($ini, "(?m)^GuiConsoleEnabled\s*=\s*\d+", "GuiConsoleEnabled = 0")
    $ini = [regex]::Replace($ini, "(?m)^GuiConsoleVisible\s*=\s*\d+", "GuiConsoleVisible = 0")
}

Set-Content -Path $settingsIni -Value $ini -NoNewline -Encoding UTF8
Write-Host "[UE4SS Setup] Updated UE4SS-settings.ini (HotReload=1, DebugConsole=$([int][bool]$EnableDebugConsole), DumpOffsetsAndSizes=1)."

# 6. Deploy BacchusProbe Lua mod from repo if present
$probeSrc = Join-Path $PSScriptRoot "BacchusProbe"
$probeDst = Join-Path $modsDir "BacchusProbe"
if (Test-Path $probeSrc) {
    New-Item -ItemType Directory -Force -Path (Join-Path $probeDst "Scripts") | Out-Null
    Copy-Item (Join-Path $probeSrc "Scripts\main.lua") (Join-Path $probeDst "Scripts\main.lua") -Force
    $probeMarker = Join-Path $probeDst "enabled.txt"
    if ($EnableProbe) {
        Set-Content -Path $probeMarker -Value "" -NoNewline
        Write-Host "[UE4SS Setup] Installed and ENABLED BacchusProbe mod."
    } else {
        if (Test-Path $probeMarker) { Remove-Item $probeMarker -Force }
        Write-Host "[UE4SS Setup] Installed BacchusProbe mod (disabled; pass -EnableProbe to enable)."
    }
}

# 7. Verify installation layout
Write-Host ""
Write-Host "=== Verification ==="
Write-Host "Proxy DLL : $(Test-Path (Join-Path $win64Dir 'dwmapi.dll')) ($win64Dir\dwmapi.dll)"
Write-Host "UE4SS DLL : $(Test-Path (Join-Path $ue4ssDir 'UE4SS.dll')) ($ue4ssDir\UE4SS.dll)"
Write-Host "Settings  : $(Test-Path $settingsIni)"
Write-Host "mods.txt  : $(Test-Path $modsTxt)"
Write-Host "Launch tip: Start-Process 'steam://rungameid/4150720' (use --disable-ue4ss to bypass loader)."
