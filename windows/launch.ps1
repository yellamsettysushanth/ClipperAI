# Sets up and starts Clipper.ai on Windows. No administrator rights are needed.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$app = Split-Path -Parent $PSScriptRoot
$address = 'http://127.0.0.1:8642'
Set-Location -LiteralPath $app

function Test-Running {
    try { return (Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "$address/_stcore/health").StatusCode -eq 200 } catch { return $false }
}

# Runs a program without treating its progress messages as PowerShell errors.
function Invoke-Tool([string]$File, [string[]]$Arguments) {
    $ErrorActionPreference = 'Continue'
    & $File @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$(Split-Path -Leaf $File) stopped with code $LASTEXITCODE." }
}

function Find-Python {
    $check = 'import sys; print(sys.executable if (3,10)<=sys.version_info[:2]<=(3,13) and sys.maxsize>2**32 else str())'
    $tries = @()
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        foreach ($v in '3.12', '3.11', '3.13', '3.10') { $tries += , @('py.exe', "-$v") }
    }
    foreach ($v in '312', '311', '313', '310') {
        foreach ($base in "$env:LOCALAPPDATA\Programs\Python\Python$v", "$env:ProgramFiles\Python$v") {
            if (Test-Path -LiteralPath "$base\python.exe") { $tries += , @("$base\python.exe") }
        }
    }
    if (Get-Command python.exe -ErrorAction SilentlyContinue) { $tries += , @('python.exe') }
    foreach ($try in $tries) {
        $ErrorActionPreference = 'Continue'
        $extra = @($try | Select-Object -Skip 1)
        # Collect everything first: stopping the program early would lose its exit code.
        $found = @(& $try[0] @extra -c $check 2>$null)
        if ($LASTEXITCODE -eq 0 -and $found.Count -and "$($found[0])".Trim()) { return "$($found[0])".Trim() }
    }
    return $null
}

try {
    if (Test-Running) {
        Write-Host 'Clipper.ai is already running. Opening it in your browser.'
        Start-Process $address
        exit 0
    }

    $venv = Join-Path $app '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venv)) {
        $python = Find-Python
        if (-not $python) {
            if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
                throw 'Python is needed. Install Python 3.12 (64-bit) from https://www.python.org/downloads/windows/ and run Start-Windows.bat again.'
            }
            Write-Host 'Installing Python 3.12...'
            Invoke-Tool 'winget.exe' @('install', '--id', 'Python.Python.3.12', '--exact', '--source', 'winget', '--scope', 'user', '--silent', '--disable-interactivity', '--accept-package-agreements', '--accept-source-agreements')
            $python = Find-Python
            if (-not $python) { throw 'Python was installed but could not be found. Close this window and run Start-Windows.bat again.' }
        }
        Write-Host "Using $python"
        Invoke-Tool $python @('-m', 'venv', '.venv')
    }

    $done = '.venv\installed-requirements'
    $wanted = [IO.File]::ReadAllText((Join-Path $app 'requirements.txt'))
    if (-not (Test-Path -LiteralPath $done) -or [IO.File]::ReadAllText((Join-Path $app $done)) -ne $wanted) {
        Write-Host 'Installing app packages. The first time takes a few minutes...'
        Invoke-Tool $venv @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', 'requirements.txt')
        Copy-Item -LiteralPath 'requirements.txt' -Destination $done -Force
    }

    $media = Join-Path $app 'windows\ffmpeg'
    if (-not (Test-Path -LiteralPath "$media\ffmpeg.exe") -or -not (Test-Path -LiteralPath "$media\ffprobe.exe")) {
        Write-Host 'Downloading FFmpeg (video tools). This can take a few minutes...'
        # The first address is unavailable for a short time while its publisher updates it, so there is a second one.
        $sources = 'https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip',
                   'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip'
        $ready = $false
        foreach ($try in 1..3) {
            foreach ($source in $sources) {
                $temp = Join-Path ([IO.Path]::GetTempPath()) ('clipper-' + [guid]::NewGuid().ToString('N'))
                New-Item -ItemType Directory -Path $temp | Out-Null
                try {
                    Invoke-WebRequest -UseBasicParsing $source -OutFile "$temp\ffmpeg.zip"
                    Expand-Archive -LiteralPath "$temp\ffmpeg.zip" -DestinationPath "$temp\files"
                    $found = @{}
                    foreach ($name in 'ffprobe.exe', 'ffmpeg.exe') {
                        $found[$name] = Get-ChildItem -LiteralPath "$temp\files" -Recurse -Filter $name | Select-Object -First 1
                        if (-not $found[$name]) { throw "The download did not contain $name." }
                    }
                    # Subtitles need the ass filter, so make sure this copy has it and runs on this computer.
                    $filters = & $found['ffmpeg.exe'].FullName -hide_banner -loglevel error -filters | Out-String
                    if ($LASTEXITCODE -ne 0 -or $filters -notmatch '\sass\s') { throw 'The download cannot draw subtitles.' }
                    New-Item -ItemType Directory -Path $media -Force | Out-Null
                    foreach ($name in 'ffprobe.exe', 'ffmpeg.exe') { Copy-Item -LiteralPath $found[$name].FullName -Destination $media -Force }
                    $ready = $true
                } catch {
                    Write-Host "  $(([Uri]$source).Host) did not work: $($_.Exception.Message)"
                } finally {
                    Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
                }
                if ($ready) { break }
            }
            if ($ready) { break }
            if ($try -lt 3) { Write-Host '  Trying again in 20 seconds...'; Start-Sleep -Seconds 20 }
        }
        if (-not $ready) { throw 'The video tools could not be downloaded. Check your internet connection and run Start-Windows.bat again.' }
    }

    $env:PATH = "$media;$env:PATH"
    $env:PYTHONUTF8 = '1'
    $env:STREAMLIT_BROWSER_GATHER_USAGE_STATS = 'false'
    Write-Host "Studio address: $address - keep this window open."
    $server = Start-Process -FilePath $venv -NoNewWindow -PassThru -ArgumentList '-m streamlit run app.py --server.address 127.0.0.1 --server.port 8642 --server.headless true'
    $null = $server.Handle
    for ($i = 0; $i -lt 90 -and -not $server.HasExited; $i++) {
        if (Test-Running) { Start-Process $address; break }
        Start-Sleep -Seconds 1
    }
    $server.WaitForExit()
    exit $server.ExitCode
} catch {
    Write-Host ''
    Write-Host "Could not start Clipper.ai: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
