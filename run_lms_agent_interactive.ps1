$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$reviewProcess = $null

function Write-Banner {
    $line = "=" * 72
    Write-Host $line -ForegroundColor DarkCyan
    Write-Host "  LMS AGENT :: INTERACTIVE CONSOLE  [NJU HOMEWORK PIPELINE]" -ForegroundColor Cyan
    Write-Host "  mode=todo+draft  output=index.html + centralized PDF outbox" -ForegroundColor DarkGray
    Write-Host $line -ForegroundColor DarkCyan
    Write-Host ""
}

function Write-Info {
    param(
        [string]$Message
    )
    Write-Host ("[>] {0}" -f $Message) -ForegroundColor DarkGray
}

function Write-Stage {
    param(
        [string]$Stage,
        [int]$Percent,
        [string]$Message
    )
    $width = 32
    $filled = [Math]::Floor($width * $Percent / 100)
    $head = if ($filled -gt 0) { ">" } else { "" }
    $bar = ("#" * [Math]::Max(0, $filled - 1)) + $head + ("-" * ($width - $filled))
    Write-Host ("[{0}] {1,3}% [{2,-10}] {3}" -f $bar, $Percent, $Stage, $Message) -ForegroundColor Cyan
}

function Start-TodoReviewServer {
    param([string]$LatestDir)
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = $listener.LocalEndpoint.Port
    $listener.Stop()
    $url = "http://127.0.0.1:$port"
    $process = Start-Process -FilePath "python" `
        -ArgumentList @("-m", "lms_agent.todo_review", "--root", $LatestDir, "--port", "$port") `
        -PassThru -WindowStyle Hidden
    for ($i = 0; $i -lt 30; $i++) {
        try {
            Invoke-WebRequest -Uri "$url/health" -UseBasicParsing -TimeoutSec 1 | Out-Null
            return @{ Process = $process; Url = $url }
        }
        catch {
            Start-Sleep -Milliseconds 250
        }
    }
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
    throw "Todo review server did not start."
}

function Stop-TodoReviewServer {
    param($Process)
    if ($null -ne $Process -and -not $Process.HasExited) {
        Stop-Process -Id $Process.Id -Force
    }
}

try {
    Write-Banner
    Write-Stage -Stage "INIT" -Percent 5 -Message "Checking Python environment"
    python --version | Out-Null

    Write-Stage -Stage "LOGIN" -Percent 10 -Message "Opening LMS login page"
    python -c "from lms_agent.lms_client import LMSClient; LMSClient().open_home_window()"
    Write-Host ""
    Write-Info "LMS login page opened in browser profile: runtime/browser-profile"
    Read-Host "Please complete login, then press Enter to continue"

    Write-Stage -Stage "TODO" -Percent 20 -Message "Generating todo list snapshot"
    python -m lms_agent --stage todo
    if ($LASTEXITCODE -ne 0) {
        throw "lms_agent exited with code $LASTEXITCODE"
    }

    $latestDir = Join-Path $PSScriptRoot "artifacts\latest"
    $reviewServer = Start-TodoReviewServer -LatestDir $latestDir
    $reviewProcess = $reviewServer.Process
    $reviewUrl = $reviewServer.Url
    Write-Info "Raw LMS todo review is available at: $reviewUrl"
    Start-Process $reviewUrl | Out-Null
    Write-Host "[+] Opened raw LMS todo review: $reviewUrl" -ForegroundColor Green
    Write-Host ""
    while ($true) {
        Read-Host "Todo Review opened. Save every task, then press Enter to continue"
        try {
            $readiness = Invoke-RestMethod -Uri "$reviewUrl/api/readiness" -TimeoutSec 3
        } catch {
            Write-Host "[!] Unable to check Todo Review readiness. Keep the review page open and try again." -ForegroundColor Yellow
            continue
        }
        if (-not $readiness.ready) {
            Write-Host "[!] Some tasks still need a route selection:" -ForegroundColor Yellow
            foreach ($item in $readiness.pending) {
                Write-Host ("    - {0}" -f $item.assignment_title) -ForegroundColor Yellow
            }
            Write-Host "    Open Todo Review, select a route for every task, and save changes." -ForegroundColor DarkGray
            continue
        }
        break
    }
    Stop-TodoReviewServer -Process $reviewProcess
    $reviewProcess = $null
    Write-Info "Todo review saved. Starting recognition and draft generation."

    Write-Stage -Stage "DRAFT" -Percent 55 -Message "Generating drafts from todo snapshot"
    python -m lms_agent --stage draft
    if ($LASTEXITCODE -ne 0) {
        throw "lms_agent exited with code $LASTEXITCODE"
    }

    $indexPath = Join-Path $PSScriptRoot "artifacts\latest\index.html"
    if (Test-Path $indexPath) {
        Write-Stage -Stage "DONE" -Percent 100 -Message "Opening result index"
        Start-Process $indexPath | Out-Null
        Write-Host ""
        Write-Host ("[OK] Result index: {0}" -f $indexPath) -ForegroundColor Green
        Write-Host ("[OK] PDF outbox: {0}" -f (Join-Path $PSScriptRoot "artifacts\pdf_outbox")) -ForegroundColor Green
    } else {
        Write-Stage -Stage "DONE" -Percent 100 -Message "Completed without index file"
    }
}
catch {
    Stop-TodoReviewServer -Process $reviewProcess
    Write-Host ""
    Write-Host ("[ERR] Pipeline failed: {0}" -f $_.Exception.Message) -ForegroundColor Red
    Write-Host "[HINT] If this is a login/session issue, reopen LMS in the same browser window and retry."
    exit 1
}
