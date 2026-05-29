$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Write-Stage {
    param(
        [string]$Stage,
        [int]$Percent,
        [string]$Message
    )
    $width = 24
    $filled = [Math]::Floor($width * $Percent / 100)
    $bar = ("#" * $filled) + ("-" * ($width - $filled))
    Write-Host ("[{0}] {1,3}% {2,-10} {3}" -f $bar, $Percent, $Stage, $Message)
}

try {
    Write-Stage -Stage "INIT" -Percent 5 -Message "Checking Python environment"
    python --version | Out-Null

    Write-Stage -Stage "LOGIN" -Percent 10 -Message "Opening LMS login page"
    python -c "from lms_agent.lms_client import LMSClient; LMSClient().open_home_window()"
    Write-Host ""
    Write-Host "LMS login page opened in browser profile: runtime/browser-profile"
    Read-Host "Please complete login, then press Enter to continue"

    Write-Stage -Stage "RUN" -Percent 20 -Message "Running LMS pipeline"
    python -m lms_agent
    if ($LASTEXITCODE -ne 0) {
        throw "lms_agent exited with code $LASTEXITCODE"
    }

    $indexPath = Join-Path $PSScriptRoot "artifacts\latest\index.html"
    if (Test-Path $indexPath) {
        Write-Stage -Stage "DONE" -Percent 100 -Message "Opening result index"
        Start-Process $indexPath | Out-Null
        Write-Host "Result index: $indexPath"
    } else {
        Write-Stage -Stage "DONE" -Percent 100 -Message "Completed without index file"
    }
}
catch {
    Write-Host ""
    Write-Host "Pipeline failed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "If this is a login/session issue, reopen LMS in the same browser window and retry."
    exit 1
}
