# Removes TeleFlix from this PC. Settings > Apps > TeleFlix > Uninstall runs this script;
# install.ps1 registers it there. Pass -Quiet to skip the questions.
#
# It removes only what belongs to the TeleFlix folder this script is in: the shortcuts that
# open it, its Settings > Apps entry and the folder itself. A Git checkout is never deleted,
# since it may hold someone's work. Python, which setup may have installed, stays installed.
param([switch]$Quiet)

$ErrorActionPreference = "Stop"
$InstallDir = Split-Path -Parent $PSScriptRoot
$IsGitCheckout = Test-Path -LiteralPath (Join-Path $InstallDir ".git")
Set-Location -LiteralPath $env:TEMP  # don't keep the TeleFlix folder busy

function Show-Message([string]$Text, [int]$Style) {
    # Style adds up: 0 = OK, 4 = Yes/No; 16 = error, 32 = question, 48 = warning,
    # 64 = information; 4096 keeps the message above other windows. Returns 6 for Yes.
    $shell = New-Object -ComObject WScript.Shell
    return $shell.Popup($Text, 0, "Uninstall TeleFlix", $Style + 4096)
}

if (-not $Quiet) {
    if ($IsGitCheckout) {
        $question = "Remove TeleFlix's shortcuts and its entry in Settings > Apps?`n`n" +
            "Your TeleFlix folder is a Git checkout, so it stays where it is:`n$InstallDir"
    } else {
        $question = "Remove TeleFlix from this PC?`n`n" +
            "This deletes TeleFlix, your TeleFlix library and watch history, and TeleFlix's " +
            "Telegram sign-in on this PC.`n`nYour Telegram account and the videos in your " +
            "Telegram chats aren't affected."
    }
    if ((Show-Message $question (4 + 32)) -ne 6) { return }
}

$leftover = $false
try {
    # 1. Stop TeleFlix if it's running from this folder
    $launcher = (Join-Path $InstallDir "windows\launcher.py").ToLowerInvariant()
    $running = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains($launcher) })
    foreach ($process in $running) {
        Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
    }
    if ($running.Count -gt 0) { Start-Sleep -Seconds 1 }

    # 2. Start menu and desktop shortcuts that open this TeleFlix
    $shell = New-Object -ComObject WScript.Shell
    foreach ($folder in @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop"))) {
        $path = Join-Path $folder "TeleFlix.lnk"
        if (Test-Path -LiteralPath $path) {
            $shortcut = $shell.CreateShortcut($path)
            $opens = "$($shortcut.TargetPath) $($shortcut.Arguments)".ToLowerInvariant()
            if ($opens.Contains($InstallDir.ToLowerInvariant() + "\")) {
                Remove-Item -LiteralPath $path -Force
            }
        }
    }

    # 3. The Settings > Apps entry, if it points at this folder
    $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\TeleFlix"
    if (Test-Path -Path $key) {
        $location = (Get-ItemProperty -Path $key -ErrorAction SilentlyContinue).InstallLocation
        if ($location -and ($location.TrimEnd("\") -ieq $InstallDir.TrimEnd("\"))) {
            Remove-Item -Path $key -Recurse -Force
        }
    }

    # 4. The TeleFlix folder
    if (-not $IsGitCheckout) {
        Remove-Item -LiteralPath $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
        $leftover = Test-Path -LiteralPath $InstallDir
    }
} catch {
    if (-not $Quiet) {
        $null = Show-Message ("TeleFlix couldn't be removed completely:`n`n$($_.Exception.Message)`n`n" +
            "Restart your PC, then uninstall TeleFlix again from Settings > Apps.") 16
    }
    exit 1
}

if (-not $Quiet) {
    $devices = "Telegram may still list TeleFlix under Settings > Devices. You can end that session there."
    if ($leftover) {
        $null = Show-Message ("TeleFlix was removed, but some of its files were in use. Restart your PC, " +
            "then delete this folder:`n$InstallDir`n`n$devices") 48
    } elseif ($IsGitCheckout) {
        $null = Show-Message "TeleFlix's shortcuts and its Settings > Apps entry were removed." 64
    } else {
        $null = Show-Message "TeleFlix was removed.`n`n$devices" 64
    }
}
if ($leftover) { exit 1 }
