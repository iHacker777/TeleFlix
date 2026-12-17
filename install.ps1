# TeleFlix setup for Windows
#
# To install or update TeleFlix, paste this into PowerShell or Command Prompt and press Enter:
#   powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/iHacker777/TeleFlix/main/install.ps1 | iex"
# Or run .\install.ps1 in a TeleFlix folder to set up that folder (Start TeleFlix.bat does this).
#
# Setup needs no admin rights, Git or winget. It installs:
#   - Python 3.13 for this user from python.org, unless 64-bit Python 3.12, 3.13 or 3.14 is
#     installed. The installer's Python Software Foundation signature is checked before it runs.
#   - TeleFlix into %USERPROFILE%\TeleFlix, downloaded from GitHub.
#   - FFmpeg 7.1 into TeleFlix's tools folder, unless FFmpeg is installed. Its SHA-256 is checked.
#   - TeleFlix's Python packages into its own .venv folder.
#   - Start menu and desktop shortcuts, and an entry in Settings > Apps to uninstall TeleFlix.
# Running it again updates TeleFlix and keeps your settings, library and Telegram sign-in.
# A TeleFlix folder that is a Git checkout is set up as it is; update it with git pull.
#
# Optional environment variables:
#   TELEFLIX_REPO           GitHub repository to download (default: iHacker777/TeleFlix)
#   TELEFLIX_BRANCH         Branch to download (default: main)
#   TELEFLIX_DIR            Folder to install into (default: %USERPROFILE%\TeleFlix)
#   TELEFLIX_BUNDLE_FFMPEG  Set to 1 to use TeleFlix's own FFmpeg even if FFmpeg is installed
#   TELEFLIX_NO_SHORTCUTS   Set to 1 to skip the shortcuts and the Settings > Apps entry
#   TELEFLIX_NO_LAUNCH      Set to 1 to skip opening TeleFlix when setup finishes
#
# Everything runs inside this script block, so running it with "irm | iex" leaves no variables
# or functions behind in your PowerShell window.
$TeleFlixSetupResult = & {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"

    $Repo = if ($env:TELEFLIX_REPO) { $env:TELEFLIX_REPO } else { "iHacker777/TeleFlix" }
    $Branch = if ($env:TELEFLIX_BRANCH) { $env:TELEFLIX_BRANCH } else { "main" }
    # Newest Python 3.13 release with a Windows installer when this was written
    $PythonVersion = "3.13.17"
    $SupportedPython = @("3.13", "3.12", "3.14")  # in order of preference
    # The same FFmpeg build that Smart App Control is known to allow
    $FfmpegUrl = "https://github.com/GyanD/codexffmpeg/releases/download/7.1/ffmpeg-7.1-essentials_build.zip"
    $FfmpegSha256 = "FA7D4D7E795DB0E2503F49F105F46ED5852386F0CFDD819899BE3B65EBDE24FC"
    $TotalSteps = 6
    $LogFile = Join-Path $env:TEMP "TeleFlix-install.log"
    $WorkDir = Join-Path $env:TEMP ("TeleFlix-setup-" + [Guid]::NewGuid().ToString("N").Substring(0, 8))
    $OriginalPath = $env:Path
    $SetupWorked = $false
    $Launched = $false

    # ---------------------------------------------------------------- output and logging

    function Write-Log([string]$Text) {
        $line = "{0:yyyy-MM-dd HH:mm:ss}  {1}" -f (Get-Date), $Text
        Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue
    }

    function Write-Step([int]$Number, [string]$Text) {
        Write-Host ""
        Write-Host ("  [{0}/{1}] {2}" -f $Number, $TotalSteps, $Text) -ForegroundColor Cyan
        Write-Log "STEP $Number/$TotalSteps $Text"
    }

    function Write-Detail([string]$Text) {
        Write-Host "        $Text"
        Write-Log $Text
    }

    function Write-Done([string]$Text) {
        Write-Host "        $Text" -ForegroundColor Green
        Write-Log $Text
    }

    function Write-Caution([string]$Text) {
        Write-Host "        $Text" -ForegroundColor Yellow
        Write-Log "WARNING: $Text"
    }

    # An error with a plain-language "what to do" hint for the person installing TeleFlix
    function New-SetupError([string]$Message, [string]$Hint) {
        $exception = New-Object System.Exception $Message
        $exception.Data["Hint"] = $Hint
        return $exception
    }

    function Show-Failure($ErrorRecord) {
        Write-Log ("FAILED: " + ($ErrorRecord | Out-String))
        $hint = $ErrorRecord.Exception.Data["Hint"]
        if (-not $hint) {
            $hint = "Run the install command again. If it fails again, ask for help and share the log file below."
        }
        Write-Host ""
        Write-Host "  TeleFlix setup didn't finish." -ForegroundColor Red
        Write-Host ""
        Write-Host "  What happened: $($ErrorRecord.Exception.Message)"
        Write-Host "  What to do:    $hint"
        Write-Host ""
        Write-Host "  Details are in this log file: $LogFile"
        Write-Host ""
    }

    function Format-Elapsed([TimeSpan]$Span) {
        return "{0}:{1:00}" -f [int][math]::Floor($Span.TotalMinutes), $Span.Seconds
    }

    # True when PowerShell was started just to run setup ("powershell -c ..." from the Run box),
    # so its window closes as soon as setup ends.
    function Test-WindowClosesWhenDone {
        if ($PSCommandPath) { return $false }  # run as a file: whoever ran it decides
        $arguments = @([Environment]::GetCommandLineArgs() | Select-Object -Skip 1)
        if (@($arguments | Where-Object { $_ -match '^[-/]noe' }).Count -gt 0) { return $false }  # -NoExit
        return (@($arguments | Where-Object { $_ -match '^[-/](c|co|com|comm|comma|comman|command|e|ec|encodedcommand)$' }).Count -gt 0)
    }

    function Test-HasRust([string]$Folder) {
        try { return (Test-Path -LiteralPath (Join-Path $Folder "rustc.exe")) } catch { return $false }
    }

    function Test-Administrator {
        $principal = New-Object Security.Principal.WindowsPrincipal ([Security.Principal.WindowsIdentity]::GetCurrent())
        return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    }

    # ---------------------------------------------------------------- running programs and downloads

    # Quotes arguments the way Windows programs read them back: backslashes before a quote,
    # and before the closing quote, are doubled.
    function ConvertTo-ArgumentString([string[]]$Arguments) {
        $quoted = foreach ($argument in $Arguments) {
            if ($argument -and $argument -notmatch '[\s"]') {
                $argument
            } else {
                '"' + (($argument -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"'
            }
        }
        return ($quoted -join " ")
    }

    # Runs a program with no input, saves its output in the log, and shows how long it has
    # been working.
    function Invoke-Logged([string]$FilePath, [string[]]$Arguments, [string]$Activity) {
        $argumentString = ConvertTo-ArgumentString $Arguments
        Write-Log "RUN $FilePath $argumentString"
        $stdin = Join-Path $WorkDir "no-input.txt"
        if (-not (Test-Path -LiteralPath $stdin)) { New-Item -ItemType File -Path $stdin | Out-Null }
        $stdout = Join-Path $WorkDir ([Guid]::NewGuid().ToString("N") + ".out")
        $stderr = Join-Path $WorkDir ([Guid]::NewGuid().ToString("N") + ".err")
        $process = Start-Process -FilePath $FilePath -ArgumentList $argumentString -NoNewWindow -PassThru `
            -RedirectStandardInput $stdin -RedirectStandardOutput $stdout -RedirectStandardError $stderr
        $null = $process.Handle  # without this, Windows PowerShell can lose the exit code
        $clock = [Diagnostics.Stopwatch]::StartNew()
        while (-not $process.WaitForExit(1000)) {
            if ($Activity) { Write-Host -NoNewline ("`r        {0}... {1}" -f $Activity, (Format-Elapsed $clock.Elapsed)) }
        }
        $process.WaitForExit()
        if ($Activity) { Write-Host ("`r        {0}... done ({1})" -f $Activity, (Format-Elapsed $clock.Elapsed)) }
        foreach ($file in @($stdout, $stderr)) {
            if (Test-Path -LiteralPath $file) {
                Get-Content -LiteralPath $file | Add-Content -LiteralPath $LogFile -Encoding UTF8 -ErrorAction SilentlyContinue
                Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
            }
        }
        Write-Log "EXIT CODE $($process.ExitCode)"
        return $process.ExitCode
    }

    function Save-Download([string]$Url, [string]$Destination, [string]$Label) {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        for ($attempt = 1; $attempt -le 3; $attempt++) {
            try {
                Write-Log "DOWNLOAD $Url"
                $request = [Net.HttpWebRequest]::Create($Url)
                $request.UserAgent = "TeleFlix-Setup"
                $request.Timeout = 30000
                $request.ReadWriteTimeout = 60000
                if ($request.Proxy) { $request.Proxy.Credentials = [Net.CredentialCache]::DefaultNetworkCredentials }
                $response = $request.GetResponse()
                $done = 0L
                try {
                    $total = $response.ContentLength
                    $source = $response.GetResponseStream()
                    $target = [IO.File]::Create($Destination)
                    try {
                        $buffer = New-Object byte[] 1048576
                        $shown = -1
                        while (($read = $source.Read($buffer, 0, $buffer.Length)) -gt 0) {
                            $target.Write($buffer, 0, $read)
                            $done += $read
                            if ($total -gt 0) {
                                $progress = [int][math]::Floor(100 * $done / $total)
                                $text = "{0}: {1}% of {2} MB" -f $Label, $progress, [math]::Ceiling($total / 1MB)
                            } else {
                                $progress = [int][math]::Floor($done / 1MB)
                                $text = "{0}: {1} MB" -f $Label, $progress
                            }
                            if ($progress -ne $shown) {
                                Write-Host -NoNewline ("`r        " + $text)
                                $shown = $progress
                            }
                        }
                    } finally {
                        $target.Dispose()
                        $source.Dispose()
                    }
                } finally {
                    $response.Dispose()
                }
                Write-Host ("`r        {0}: downloaded ({1} MB)          " -f $Label, [math]::Max(1, [math]::Round($done / 1MB)))
                Write-Log "DOWNLOADED $done bytes"
                return
            } catch {
                Write-Host ""
                Write-Log "Download attempt $attempt failed: $($_.Exception.Message)"
                if ($attempt -eq 3) {
                    throw (New-SetupError "TeleFlix couldn't download $Label." "Check your internet connection, then run the install command again.")
                }
                Write-Caution "The download was interrupted. Trying again..."
                Start-Sleep -Seconds (3 * $attempt)
            }
        }
    }

    function Add-ZipSupport {
        try { Add-Type -AssemblyName System.IO.Compression.FileSystem } catch { }  # built into PowerShell 7
    }

    # robocopy is part of Windows. Exit codes below 8 mean success.
    function Copy-Folder([string]$Source, [string]$Destination, [string[]]$Options) {
        $code = Invoke-Logged "robocopy.exe" (@($Source, $Destination) + $Options + @("/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:2", "/W:1")) ""
        if ($code -ge 8) {
            throw (New-SetupError "TeleFlix couldn't copy its files into $Destination." "Close TeleFlix if it's open, then run the install command again.")
        }
    }

    # ---------------------------------------------------------------- checks

    function Get-WindowsArch {
        $arch = $env:PROCESSOR_ARCHITEW6432
        if (-not $arch) { $arch = $env:PROCESSOR_ARCHITECTURE }
        switch ($arch) {
            "AMD64" { return "amd64" }
            "ARM64" { return "arm64" }
            default { return $null }
        }
    }

    # Returns "ok", "missing" (GitHub answered, but has no such repository) or "offline"
    function Test-GitHub {
        try {
            $request = [Net.HttpWebRequest]::Create("https://github.com/$Repo")
            $request.Method = "HEAD"
            $request.Timeout = 20000
            $request.UserAgent = "TeleFlix-Setup"
            $request.GetResponse().Dispose()
            return "ok"
        } catch {
            Write-Log "GitHub check failed: $($_.Exception.Message)"
            $webError = $_.Exception
            while ($webError -and -not ($webError -is [Net.WebException])) { $webError = $webError.InnerException }
            if ($webError -and $webError.Response -and [int]$webError.Response.StatusCode -eq 404) { return "missing" }
            return "offline"
        }
    }

    function Test-LooksLikeTeleFlix([string]$Folder) {
        foreach ($marker in @("app\main.py", ".venv", ".env", "data")) {
            if (Test-Path -LiteralPath (Join-Path $Folder $marker)) { return $true }
        }
        return $false
    }

    # ---------------------------------------------------------------- Python

    # Returns the version, bitness and path of the Python at $Exe, or $null if it doesn't run.
    # Its input is closed, so a program that asks a question can't stop setup.
    function Get-PythonInfo([string]$Exe) {
        $previous = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $code = "import sys; print('%d.%d|%d|%s' % (sys.version_info[0], sys.version_info[1], sys.maxsize > 2**32, sys.executable))"
            $output = @() | & $Exe -I -c $code 2>$null
            if ($LASTEXITCODE -eq 0 -and $output) {
                $version, $is64Bit, $path = ([string](@($output)[-1])).Trim() -split "\|", 3
                return [PSCustomObject]@{ Version = $version; Is64Bit = ($is64Bit -eq "1"); Path = $path }
            }
        } catch {
            Write-Log "Python check of $Exe failed: $($_.Exception.Message)"
        } finally {
            $ErrorActionPreference = $previous
        }
        return $null
    }

    # Pythons to try, best first. This never runs "py" or the python.exe shortcuts in
    # WindowsApps: with Python's install manager, those install Python when it's missing.
    function Get-PythonCandidates {
        $paths = New-Object System.Collections.Generic.List[string]
        foreach ($version in $SupportedPython) {
            # Where python.org's installer put this version, even in a custom folder (PEP 514)
            foreach ($root in @("HKCU:\Software\Python\PythonCore", "HKLM:\Software\Python\PythonCore")) {
                $key = Get-ItemProperty -LiteralPath "$root\$version\InstallPath" -ErrorAction SilentlyContinue
                if ($key -and $key.ExecutablePath) {
                    $paths.Add($key.ExecutablePath)
                } elseif ($key -and $key."(default)") {
                    $paths.Add((Join-Path $key."(default)" "python.exe"))
                }
            }
            $short = $version.Replace(".", "")
            $paths.Add((Join-Path $env:LOCALAPPDATA "Programs\Python\Python$short\python.exe"))
            if ($env:ProgramFiles) { $paths.Add((Join-Path $env:ProgramFiles "Python$short\python.exe")) }
            # Python from the Microsoft Store
            $paths.Add((Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\PythonSoftwareFoundation.Python.${version}_qbz5n2kfra8p0\python.exe"))
            # Python from Python's install manager ("py install")
            $paths.Add((Join-Path $env:LOCALAPPDATA "Python\pythoncore-$version-64\python.exe"))
            $paths.Add((Join-Path $env:LOCALAPPDATA "Python\pythoncore-$version-arm64\python.exe"))
        }
        # Any other Python on PATH, such as Anaconda's
        $shortcutFolders = @((Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps"), (Join-Path $env:LOCALAPPDATA "Python\bin"))
        foreach ($command in @(Get-Command python.exe, python3.exe -CommandType Application -All -ErrorAction SilentlyContinue)) {
            if ($shortcutFolders -notcontains (Split-Path -Parent $command.Source)) { $paths.Add($command.Source) }
        }
        $seen = @{}
        foreach ($path in $paths) {
            if (-not $path) { continue }
            $id = $path.ToLowerInvariant()
            if (-not $seen.ContainsKey($id) -and (Test-Path -LiteralPath $path -PathType Leaf)) {
                $seen[$id] = $true
                $path
            }
        }
    }

    function Find-Python {
        $found = @{}
        foreach ($exe in @(Get-PythonCandidates)) {
            $info = Get-PythonInfo $exe
            if (-not $info) { continue }
            Write-Log "Found Python $($info.Version) (64-bit: $($info.Is64Bit)) at $($info.Path)"
            if ($info.Is64Bit -and ($SupportedPython -contains $info.Version) -and -not $found.ContainsKey($info.Version)) {
                $found[$info.Version] = $info
                if ($info.Version -eq $SupportedPython[0]) { break }
            }
        }
        foreach ($version in $SupportedPython) {
            if ($found.ContainsKey($version)) { return $found[$version] }
        }
        return $null
    }

    function Install-Python([string]$Arch) {
        $installer = Join-Path $WorkDir "python-$PythonVersion-$Arch.exe"
        Save-Download "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-$Arch.exe" $installer "Python $PythonVersion"
        $signature = Get-AuthenticodeSignature -LiteralPath $installer
        Write-Log "Python installer signature: $($signature.Status) $($signature.SignerCertificate.Subject)"
        if ($signature.Status -ne "Valid" -or $signature.SignerCertificate.Subject -notmatch "Python Software Foundation") {
            throw (New-SetupError "The downloaded Python installer isn't signed by the Python Software Foundation, so setup didn't run it." "Run the install command again. If this keeps happening, something on your network is changing downloads.")
        }
        # Installs for this user only, without the py launcher, so Windows doesn't ask for admin rights
        $options = @("/quiet", "InstallAllUsers=0", "Include_launcher=0", "InstallLauncherAllUsers=0", "PrependPath=0",
            "Shortcuts=0", "AssociateFiles=0", "Include_doc=0", "Include_test=0", "Include_tcltk=0", "Include_debug=0",
            "Include_symbols=0")
        $code = Invoke-Logged $installer $options "Installing Python"
        if ($code -eq 1618) {
            throw (New-SetupError "Windows was busy installing something else, so Python couldn't be installed." "Wait a few minutes for Windows Update to finish, then run the install command again.")
        }
        if ($code -ne 0 -and $code -ne 3010) {  # 3010: installed, restart needed later
            throw (New-SetupError "Python's installer stopped with error code $code." "Restart your PC, then run the install command again.")
        }
    }

    # ---------------------------------------------------------------- TeleFlix files

    # Stops a TeleFlix server started from this folder, so its files can be replaced.
    function Stop-TeleFlixServer {
        $launcher = (Join-Path $InstallDir "windows\launcher.py").ToLowerInvariant()
        $running = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains($launcher) -and $_.CommandLine.Contains("--serve")
        })
        foreach ($process in $running) {
            Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
        }
        if ($running.Count -gt 0) {
            Write-Detail "Closed the running TeleFlix so it can be updated."
            Start-Sleep -Seconds 1
        }
    }

    function Update-FromGitHub {
        $zip = Join-Path $WorkDir "teleflix.zip"
        Save-Download "https://github.com/$Repo/archive/refs/heads/$Branch.zip" $zip "TeleFlix"
        $unpacked = Join-Path $WorkDir "teleflix"
        Add-ZipSupport
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $unpacked)
        $source = Get-ChildItem -LiteralPath $unpacked -Directory | Select-Object -First 1
        if (-not $source -or -not (Test-Path -LiteralPath (Join-Path $source.FullName "app\main.py"))) {
            throw (New-SetupError "The download from GitHub didn't contain TeleFlix." "Run the install command again in a few minutes.")
        }
        # Replace TeleFlix's code folders completely, so files removed from TeleFlix don't linger.
        # Your settings (.env), library and Telegram sign-in (data), .venv and tools are kept.
        foreach ($folder in @("app", "windows")) {
            Copy-Folder (Join-Path $source.FullName $folder) (Join-Path $InstallDir $folder) @("/MIR")
        }
        Copy-Folder $source.FullName $InstallDir @("/E", "/XD", (Join-Path $source.FullName "app"), (Join-Path $source.FullName "windows"))
    }

    function Install-FFmpeg {
        $bin = Join-Path $InstallDir "tools\ffmpeg\bin"
        if ((Test-Path -LiteralPath (Join-Path $bin "ffmpeg.exe")) -and (Test-Path -LiteralPath (Join-Path $bin "ffprobe.exe"))) {
            Write-Done "FFmpeg is ready."
            return
        }
        if ($env:TELEFLIX_BUNDLE_FFMPEG -ne "1" -and (Get-Command ffmpeg -ErrorAction SilentlyContinue) -and (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
            Write-Done "Using the FFmpeg already on this PC."
            return
        }
        $zip = Join-Path $WorkDir "ffmpeg.zip"
        Save-Download $FfmpegUrl $zip "FFmpeg 7.1"
        $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
        if ($hash -ne $FfmpegSha256) {
            throw "The FFmpeg download doesn't match the expected file (SHA-256 $hash)."
        }
        New-Item -ItemType Directory -Force -Path $bin | Out-Null
        Add-ZipSupport
        $archive = [IO.Compression.ZipFile]::OpenRead($zip)
        try {
            foreach ($entry in $archive.Entries) {
                if ($entry.FullName -match "/bin/(ffmpeg|ffprobe)\.exe$") {
                    [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $bin $entry.Name), $true)
                }
            }
        } finally {
            $archive.Dispose()
        }
        Write-Done "FFmpeg is ready."
    }

    function Install-Packages($Python) {
        $venv = Join-Path $InstallDir ".venv"
        $venvPython = Join-Path $venv "Scripts\python.exe"
        if (Test-Path -LiteralPath $venvPython) {
            $current = Get-PythonInfo $venvPython
            if (-not $current -or -not $current.Is64Bit -or ($SupportedPython -notcontains $current.Version)) {
                Write-Detail "Rebuilding TeleFlix's Python environment..."
                Remove-Item -LiteralPath $venv -Recurse -Force
            }
        }
        if (-not (Test-Path -LiteralPath $venvPython)) {
            $code = Invoke-Logged $Python.Path @("-m", "venv", $venv) "Creating TeleFlix's Python environment"
            if ($code -ne 0) {
                throw (New-SetupError "Python couldn't create TeleFlix's environment (error code $code)." "Restart your PC, then run the install command again.")
            }
        }
        $pipOptions = @("--disable-pip-version-check", "--no-input", "--progress-bar", "off")
        [void](Invoke-Logged $venvPython (@("-m", "pip", "install", "--upgrade", "pip") + $pipOptions) "Updating Python's package installer")
        $requirements = Join-Path $InstallDir "requirements.txt"
        $code = Invoke-Logged $venvPython (@("-m", "pip", "install", "--prefer-binary", "-r", $requirements) + $pipOptions) "Downloading and installing (the longest part)"
        if ($code -ne 0) {
            throw (New-SetupError "TeleFlix's components didn't install." "Check your internet connection, then run the install command again.")
        }
        # TeleFlix decrypts Telegram videos with the OpenSSL that comes with Python (see
        # app/services/crypto_accel.py), so the optional cryptg package isn't installed on Windows:
        # Smart App Control would block its unsigned binary.
        $envFile = Join-Path $InstallDir ".env"
        $envExample = Join-Path $InstallDir ".env.example"
        if (-not (Test-Path -LiteralPath $envFile) -and (Test-Path -LiteralPath $envExample)) {
            Copy-Item -LiteralPath $envExample -Destination $envFile
        }
        New-Item -ItemType Directory -Force -Path (Join-Path $InstallDir "data") | Out-Null
    }

    # ---------------------------------------------------------------- Start menu, desktop, Settings > Apps

    function New-TeleFlixShortcut([string]$Path) {
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($Path)
        $shortcut.TargetPath = Join-Path $InstallDir ".venv\Scripts\pythonw.exe"
        $shortcut.Arguments = '"' + (Join-Path $InstallDir "windows\launcher.py") + '"'
        $shortcut.WorkingDirectory = $InstallDir
        $shortcut.IconLocation = (Join-Path $InstallDir "windows\teleflix.ico") + ",0"
        $shortcut.Description = "Open TeleFlix"
        $shortcut.Save()
    }

    function Get-TeleFlixVersion {
        $pyproject = Join-Path $InstallDir "pyproject.toml"
        if (Test-Path -LiteralPath $pyproject) {
            $match = Select-String -LiteralPath $pyproject -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -First 1
            if ($match) { return $match.Matches[0].Groups[1].Value }
        }
        return "0.0.0"
    }

    # Lists TeleFlix in Settings > Apps, where Uninstall runs windows\uninstall.ps1
    function Register-Uninstaller {
        $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\TeleFlix"
        $powershell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
        $command = '"{0}" -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{1}"' -f $powershell, (Join-Path $InstallDir "windows\uninstall.ps1")
        $sizeKb = [math]::Ceiling(((Get-ChildItem -LiteralPath $InstallDir -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum) / 1KB)
        New-Item -Path $key -Force | Out-Null
        $text = [ordered]@{
            DisplayName = "TeleFlix"
            DisplayVersion = Get-TeleFlixVersion
            DisplayIcon = Join-Path $InstallDir "windows\teleflix.ico"
            Publisher = "TeleFlix"
            InstallLocation = $InstallDir
            InstallDate = (Get-Date -Format "yyyyMMdd")
            URLInfoAbout = "https://github.com/$Repo"
            UninstallString = $command
            QuietUninstallString = "$command -Quiet"
        }
        foreach ($name in $text.Keys) {
            New-ItemProperty -Path $key -Name $name -Value $text[$name] -PropertyType String -Force | Out-Null
        }
        foreach ($name in @("NoModify", "NoRepair")) {
            New-ItemProperty -Path $key -Name $name -Value 1 -PropertyType DWord -Force | Out-Null
        }
        New-ItemProperty -Path $key -Name "EstimatedSize" -Value ([int]$sizeKb) -PropertyType DWord -Force | Out-Null
    }

    # ---------------------------------------------------------------- setup

    try {
        Set-Content -LiteralPath $LogFile -Value "TeleFlix setup log" -Encoding UTF8 -ErrorAction SilentlyContinue
        Write-Log ("PowerShell {0}, Windows {1}, repository {2} ({3})" -f $PSVersionTable.PSVersion, [Environment]::OSVersion.Version, $Repo, $Branch)
        New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
        # pip, including the copy that sets up a new Python environment, asks the Rust compiler for
        # its version whenever Rust is on PATH, and Smart App Control blocks the unsigned compiler
        # with a "Part of this app has been blocked" notice. TeleFlix's packages come prebuilt, so
        # setup never needs Rust. PATH is restored when setup ends.
        $env:Path = (($env:Path -split ";") | Where-Object { $_ -and -not (Test-HasRust $_) }) -join ";"

        Write-Host ""
        Write-Host "  TeleFlix setup" -ForegroundColor White
        Write-Host "  --------------" -ForegroundColor White
        Write-Host "  This takes a few minutes. You can keep using your PC while it works."

        # Where TeleFlix goes: TELEFLIX_DIR, the TeleFlix folder you're in, or %USERPROFILE%\TeleFlix
        $here = (Get-Location).ProviderPath
        $useFolderAsIs = $false
        if ($env:TELEFLIX_DIR) {
            $InstallDir = [IO.Path]::GetFullPath($env:TELEFLIX_DIR)
            if ($InstallDir.Length -gt 3) { $InstallDir = $InstallDir.TrimEnd("\") }
        } elseif ($here -and (Test-Path -LiteralPath (Join-Path $here "pyproject.toml")) -and (Test-Path -LiteralPath (Join-Path $here "app\main.py"))) {
            $InstallDir = $here
            $useFolderAsIs = $true
        } else {
            $InstallDir = Join-Path $HOME "TeleFlix"
        }
        Write-Log "Install folder: $InstallDir (use as is: $useFolderAsIs)"

        Write-Step 1 "Checking your PC"
        $arch = Get-WindowsArch
        if (-not $arch) {
            throw (New-SetupError "TeleFlix needs 64-bit Windows, and this PC runs 32-bit Windows." "TeleFlix can't run on this PC.")
        }
        $github = Test-GitHub
        if ($github -eq "missing") {
            throw (New-SetupError "GitHub has no TeleFlix at github.com/$Repo." "Check the install command, then run it again.")
        }
        if ($github -ne "ok") {
            throw (New-SetupError "TeleFlix can't reach GitHub, where it downloads from." "Check that you're connected to the internet, then run the install command again.")
        }
        $driveRoot = [IO.Path]::GetPathRoot($InstallDir)
        $freeBytes = (New-Object IO.DriveInfo $driveRoot).AvailableFreeSpace
        if ($freeBytes -lt 1GB) {
            throw (New-SetupError ("TeleFlix needs about 1 GB of free space on drive {0}, and only {1:N1} GB is free." -f $driveRoot, ($freeBytes / 1GB)) "Free up some space, for example by emptying the Recycle Bin, then run the install command again.")
        }
        if (-not $useFolderAsIs -and (Test-Path -LiteralPath $InstallDir) -and (Get-ChildItem -LiteralPath $InstallDir -Force | Select-Object -First 1) -and -not (Test-LooksLikeTeleFlix $InstallDir)) {
            throw (New-SetupError "There's already a folder at $InstallDir that isn't TeleFlix, so setup left it alone." "Rename or move that folder, then run the install command again.")
        }
        Write-Done "Your PC is ready."

        Write-Step 2 "Getting Python (TeleFlix runs on it)"
        $python = Find-Python
        if ($python) {
            Write-Done "Using Python $($python.Version), which is already on this PC."
        } else {
            Install-Python $arch
            $python = Find-Python
            if (-not $python) {
                throw (New-SetupError "Python was installed, but setup can't find it." "Restart your PC, then run the install command again.")
            }
            Write-Done "Python $($python.Version) is installed."
        }

        Write-Step 3 "Getting TeleFlix"
        Stop-TeleFlixServer
        if ($useFolderAsIs) {
            Write-Done "Using the TeleFlix folder you're in: $InstallDir"
        } elseif (Test-Path -LiteralPath (Join-Path $InstallDir ".git")) {
            Write-Done "Using your Git copy of TeleFlix in $InstallDir (update it with git pull)."
        } else {
            New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
            Update-FromGitHub
            Write-Done "TeleFlix is in $InstallDir"
        }

        Write-Step 4 "Getting FFmpeg (plays MKV videos and makes previews)"
        try {
            Install-FFmpeg
        } catch {
            Write-Log ("FFmpeg setup failed: " + ($_ | Out-String))
            Write-Caution "FFmpeg couldn't be set up, so MKV videos and some previews won't work yet."
            Write-Caution "Run the install command again later to add it."
        }

        Write-Step 5 "Installing TeleFlix's components"
        Install-Packages $python
        Write-Done "TeleFlix's components are installed."

        $pythonw = Join-Path $InstallDir ".venv\Scripts\pythonw.exe"
        $launcher = Join-Path $InstallDir "windows\launcher.py"
        Write-Step 6 "Adding TeleFlix to the Start menu and desktop"
        if ($env:TELEFLIX_NO_SHORTCUTS -eq "1") {
            Write-Detail "Skipped (TELEFLIX_NO_SHORTCUTS=1)."
        } else {
            New-TeleFlixShortcut (Join-Path ([Environment]::GetFolderPath("Programs")) "TeleFlix.lnk")
            try {
                New-TeleFlixShortcut (Join-Path ([Environment]::GetFolderPath("Desktop")) "TeleFlix.lnk")
            } catch {
                Write-Log "Desktop shortcut failed: $($_.Exception.Message)"
            }
            Register-Uninstaller
            Write-Done "Done."
        }

        Write-Host ""
        Write-Host "  TeleFlix is installed!" -ForegroundColor Green
        Write-Host ""
        Write-Host "  Good to know:"
        if ($env:TELEFLIX_NO_SHORTCUTS -eq "1") {
            Write-Host "  - To open TeleFlix, run: `"$pythonw`" `"$launcher`""
        } else {
            Write-Host "  - To open TeleFlix, click TeleFlix in the Start menu or on your desktop."
        }
        Write-Host "  - While TeleFlix runs, a 'TeleFlix server' window sits in the taskbar."
        Write-Host "    Leave it open while you watch. Closing it stops TeleFlix."
        Write-Host "  - If Windows Security asks about Python, click 'Allow access' so you can also"
        Write-Host "    watch on your phone or TV. Click 'Cancel' to use TeleFlix on this PC only."
        if ($env:TELEFLIX_NO_SHORTCUTS -ne "1") {
            Write-Host "  - To remove TeleFlix, open Settings > Apps, find TeleFlix and choose Uninstall."
        }
        Write-Host ""
        if ($env:TELEFLIX_NO_LAUNCH -eq "1") {
            Write-Log "Not opening TeleFlix (TELEFLIX_NO_LAUNCH=1)."
        } elseif (Test-Administrator) {
            # Don't run TeleFlix and its browser window with admin rights
            Write-Host "  Setup ran as administrator, so it didn't open TeleFlix. Open it from the Start menu." -ForegroundColor Yellow
        } else {
            Write-Host "  Opening TeleFlix now. It will help you connect your Telegram account." -ForegroundColor Green
            Start-Process -FilePath $pythonw -ArgumentList ('"' + $launcher + '"') -WorkingDirectory $InstallDir
            $Launched = $true
            Write-Host "  You can close this window."
        }
        Write-Host ""
        Write-Log "Setup finished."
        $SetupWorked = $true
    } catch {
        Show-Failure $_
    } finally {
        $env:Path = $OriginalPath
        Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (-not $Launched -and (Test-WindowClosesWhenDone)) {
        try { $null = Read-Host "  Press Enter to close this window" } catch { }
    }
    $SetupWorked
}
# When this runs as a file (.\install.ps1 or powershell -File), tell the caller whether it worked.
if (@($TeleFlixSetupResult)[-1] -ne $true -and $PSCommandPath) { exit 1 }
Remove-Variable -Name TeleFlixSetupResult -ErrorAction SilentlyContinue
