<#
.SYNOPSIS
    Resolves the PUKEY GODDESS SHOT TRICK Steam installation directory.
    Order: explicit -GameRoot -> $env:TIPSY_GAME_ROOT -> Steam registry & libraryfolders.vdf -> default Steam path.
#>
function Resolve-TipsyGameRoot {
    param(
        [string]$GameRoot = ""
    )

    if (-not [string]::IsNullOrWhiteSpace($GameRoot)) {
        return $GameRoot
    }

    if (-not [string]::IsNullOrWhiteSpace($env:TIPSY_GAME_ROOT)) {
        return $env:TIPSY_GAME_ROOT
    }

    $gameFolder = "PUKEY_GODDESS_SHOT_TRICK"
    $exeRel = "PUKEY_GODDESS_SHOT_TRICK\Binaries\Win64\PUKEY_GODDESS_SHOT_TRICK-Win64-Shipping.exe"

    $steamRoots = New-Object System.Collections.Generic.List[string]
    foreach ($regSpec in @(
        @{ Path = "HKCU:\Software\Valve\Steam"; Name = "SteamPath" },
        @{ Path = "HKLM:\SOFTWARE\WOW6432Node\Valve\Steam"; Name = "InstallPath" },
        @{ Path = "HKLM:\SOFTWARE\Valve\Steam"; Name = "InstallPath" }
    )) {
        try {
            $props = Get-ItemProperty -Path $regSpec.Path -Name $regSpec.Name -ErrorAction Stop
            $val = $props.($regSpec.Name)
            if (-not [string]::IsNullOrWhiteSpace($val)) {
                $norm = ($val -replace '/', '\').TrimEnd('\')
                if (-not $steamRoots.Contains($norm)) {
                    $steamRoots.Add($norm)
                }
            }
        } catch {
        }
    }

    $libraries = New-Object System.Collections.Generic.List[string]
    foreach ($sr in $steamRoots) {
        if (-not $libraries.Contains($sr)) {
            $libraries.Add($sr)
        }
        $vdf = Join-Path $sr "steamapps\libraryfolders.vdf"
        if (Test-Path $vdf) {
            try {
                $content = Get-Content -Path $vdf -Raw -Encoding UTF8
                foreach ($m in [regex]::Matches($content, '"path"\s+"([^"]+)"')) {
                    $lib = ($m.Groups[1].Value -replace '\\\\', '\' -replace '/', '\').TrimEnd('\')
                    if (-not [string]::IsNullOrWhiteSpace($lib) -and (-not $libraries.Contains($lib))) {
                        $libraries.Add($lib)
                    }
                }
            } catch {
            }
        }
    }

    foreach ($lib in $libraries) {
        $candidate = Join-Path $lib "steamapps\common\$gameFolder"
        if (Test-Path (Join-Path $candidate $exeRel)) {
            return $candidate
        }
    }

    return "C:\Program Files (x86)\Steam\steamapps\common\$gameFolder"
}
