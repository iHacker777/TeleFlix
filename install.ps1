$ErrorActionPreference = "Stop"

$RepoUrl = if ($env:TELEFLIX_REPO_URL) { $env:TELEFLIX_REPO_URL } else { "https://github.com/runnerjack007/TeleFlix.git" }
$DefaultDir = if ($env:TELEFLIX_DIR) { $env:TELEFLIX_DIR } else { Join-Path $HOME "TeleFlix" }

Write-Host "========================================" -ForegroundColor Red
Write-Host "  TeleFlix One-Click Installer (Windows)" -ForegroundColor Red
Write-Host "========================================" -ForegroundColor Red

function Refresh-Path {
    $machine = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [System.Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
}

function Ensure-WingetPackage($Id, $CommandName, $Label) {
    if (Get-Command $CommandName -ErrorAction SilentlyContinue) {
        Write-Host "$Label ready." -ForegroundColor Green
        return
    }
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "$Label is missing and winget was not found. Please install $Label manually and re-run."
    }
    Write-Host "Installing $Label via winget..." -ForegroundColor Yellow
    winget install --id $Id --exact --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install $Label via winget."
    }
    Refresh-Path
}

# 1. Determine project directory
if ((Test-Path ".\pyproject.toml") -and (Test-Path ".\app")) {
    $ProjectDir = (Get-Location).Path
    Write-Host "[1/5] Using existing repository: $ProjectDir"
} else {
    Ensure-WingetPackage "Git.Git" "git" "Git"
    $ProjectDir = $DefaultDir
    if (Test-Path (Join-Path $ProjectDir ".git")) {
        Write-Host "[1/5] Updating existing TeleFlix checkout in $ProjectDir..."
        git -C $ProjectDir pull --ff-only
    } else {
        Write-Host "[1/5] Cloning TeleFlix into $ProjectDir..."
        git clone $RepoUrl $ProjectDir
        if ($LASTEXITCODE -ne 0) { throw "git clone failed." }
    }
    Set-Location $ProjectDir
}

# 2. Ensure Python 3.12+
function Find-Python312Plus {
    foreach ($cmd in @("python3.13", "python3.12", "python", "python3")) {
        if (Get-Command $cmd -ErrorAction SilentlyContinue) {
            try {
                $ok = & $cmd -c "import sys; print(1 if sys.version_info >= (3,12) else 0)" 2>$null
                if ($LASTEXITCODE -eq 0 -and "$ok".Trim() -eq "1") {
                    return [PSCustomObject]@{ Exe = $cmd; VerArg = $null }
                }
            } catch {}
        }
    }
    if (Get-Command "py" -ErrorAction SilentlyContinue) {
        foreach ($ver in @("-3.13", "-3.12", "-3")) {
            try {
                $ok = & py $ver -c "import sys; print(1 if sys.version_info >= (3,12) else 0)" 2>$null
                if ($LASTEXITCODE -eq 0 -and "$ok".Trim() -eq "1") {
                    return [PSCustomObject]@{ Exe = "py"; VerArg = $ver }
                }
            } catch {}
        }
    }
    return $null
}

$PyInfo = Find-Python312Plus
if (-not $PyInfo) {
    Ensure-WingetPackage "Python.Python.3.13" "python3.13" "Python 3.13"
    $PyInfo = Find-Python312Plus
}
if (-not $PyInfo) {
    throw "Python 3.12+ could not be located. Restart PowerShell after installing Python 3.13 and re-run."
}
$PyDesc = if ($PyInfo.VerArg) { "$($PyInfo.Exe) $($PyInfo.VerArg)" } else { $PyInfo.Exe }
Write-Host "[2/5] Python ready: $PyDesc"

# 3. Ensure FFmpeg
Ensure-WingetPackage "Gyan.FFmpeg" "ffmpeg" "FFmpeg"

# 4. Create venv, install TeleFlix, and prepare .env
Write-Host "[3/5] Setting up virtual environment and installing packages..."
$VenvDir = Join-Path $ProjectDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    if ($PyInfo.VerArg) {
        & $PyInfo.Exe $PyInfo.VerArg -m venv $VenvDir
    } else {
        & $PyInfo.Exe -m venv $VenvDir
    }
    if ($LASTEXITCODE -ne 0) { throw "Failed to create virtual environment." }
}
& $VenvPython -m pip install --upgrade pip | Out-Null
& $VenvPython -m pip install -e $ProjectDir
if ($LASTEXITCODE -ne 0) { throw "Failed to install TeleFlix Python dependencies." }

# Best-effort C-accelerated Telegram decryption (uses prebuilt wheel when available).
# Windows Smart App Control blocks cryptg's unsigned binary and shows a "Part of this
# app has been blocked" notice every time TeleFlix starts, so skip it there. TeleFlix
# then decrypts with the OpenSSL bundled with Python (app/services/crypto_accel.py).
function Get-SmartAppControlState {
    # 0 = Off, 1 = On, 2 = Evaluation (Windows may turn it On later); $null if unknown
    try {
        $policy = Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy" -Name "VerifiedAndReputablePolicyState" -ErrorAction Stop
        return [int]$policy.VerifiedAndReputablePolicyState
    } catch {
        return $null
    }
}

$SacState = Get-SmartAppControlState
if ($SacState -eq 1 -or $SacState -eq 2) {
    Write-Host "Smart App Control is active: skipping cryptg (Windows would block it). TeleFlix will use Python's built-in OpenSSL instead." -ForegroundColor Yellow
} else {
    $PrevErrPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $VenvPython -m pip install --only-binary :all: cryptg 2>$null | Out-Null
    $ErrorActionPreference = $PrevErrPref
    $global:LASTEXITCODE = 0
}

$EnvFile = Join-Path $ProjectDir ".env"
$EnvExample = Join-Path $ProjectDir ".env.example"
if ((-not (Test-Path $EnvFile)) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "[4/5] Created .env from .env.example."
} else {
    Write-Host "[4/5] .env ready."
}

# 5. Start server and open browser
Write-Host "[5/5] Starting TeleFlix at http://127.0.0.1:8000..."
$DataDir = Join-Path $ProjectDir "data"
if (-not (Test-Path $DataDir)) { New-Item -ItemType Directory -Path $DataDir | Out-Null }
$UvicornExe = Join-Path $VenvDir "Scripts\uvicorn.exe"
Start-Process -FilePath $UvicornExe -ArgumentList "app.main:app", "--host", "0.0.0.0", "--port", "8000" -WorkingDirectory $ProjectDir -WindowStyle Minimized
Start-Sleep -Seconds 2
Start-Process "http://127.0.0.1:8000"

Write-Host ""
Write-Host "TeleFlix is running at http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "Next time, double-click 'Start TeleFlix.bat' in $ProjectDir"
