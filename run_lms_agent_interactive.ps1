$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Write-Banner {
    $line = "=" * 72
    Write-Host $line -ForegroundColor DarkCyan
    Write-Host "  LMS AGENT :: INTERACTIVE CONSOLE  [NJU HOMEWORK PIPELINE]" -ForegroundColor Cyan
    Write-Host "  mode=todo+draft  output=index.html + per-assignment result.pdf" -ForegroundColor DarkGray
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

function Ask-Choice {
    param(
        [string]$Prompt,
        [string[]]$Allowed
    )
    while ($true) {
        $v = (Read-Host "$Prompt [$($Allowed -join '/')]").Trim().ToLower()
        if ($Allowed -contains $v) { return $v }
        Write-Host ("[!] Invalid choice: {0}" -f $v) -ForegroundColor Yellow
    }
}

function Write-ManualInputs {
    param([string]$LatestDir)
    $taskFiles = Get-ChildItem -Path $LatestDir -Recurse -Filter "task.json" -File -ErrorAction SilentlyContinue
    foreach ($file in $taskFiles) {
        try {
            $task = Get-Content -LiteralPath $file.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
        }
        catch {
            Write-Host "[!] Skip invalid task.json: $($file.FullName)" -ForegroundColor Yellow
            Write-Host $_.Exception.Message -ForegroundColor Yellow
            continue
        }
        $hasRefs = @($task.classification.problem_refs).Count -gt 0
        $hasSources = @($task.source_files).Count -gt 0
        if (-not $hasRefs -or $hasSources) { continue }
        Write-Host ""
        Write-Host "[?] Need question statements: $($task.assignment_title)" -ForegroundColor Yellow
        Write-Host ("    Problem refs: {0}" -f (@($task.classification.problem_refs) -join ', ')) -ForegroundColor DarkYellow
        $choice = Ask-Choice -Prompt "Supplement now or skip" -Allowed @("supplement","skip")
        if ($choice -eq "skip") { continue }
        $map = @{}
        foreach ($qid in @($task.classification.problem_refs)) {
            $txt = Read-Host "Paste statement for question [$qid] (leave blank to skip)"
            if (-not [string]::IsNullOrWhiteSpace($txt)) {
                $map[$qid] = $txt
            }
        }
        if ($map.Count -gt 0) {
            $outPath = Join-Path $file.Directory.FullName "manual_question_inputs.json"
            ($map | ConvertTo-Json -Depth 5) | Set-Content -LiteralPath $outPath -Encoding UTF8
            Write-Host "[+] Saved: $outPath" -ForegroundColor Green
        }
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

    $indexPath = Join-Path $PSScriptRoot "artifacts\latest\index.html"
    Write-Host ""
    while ($true) {
        $next = Ask-Choice -Prompt "Todo list ready. open/close/continue" -Allowed @("open","close","continue")
        if ($next -eq "open") {
            if (Test-Path $indexPath) {
                Start-Process $indexPath | Out-Null
                Write-Host "[+] Opened: $indexPath" -ForegroundColor Green
            } else {
                Write-Host "[!] Index file not found yet: $indexPath" -ForegroundColor Yellow
            }
            continue
        }
        if ($next -eq "close") {
            Write-Host "[x] Stopped after todo generation." -ForegroundColor Yellow
            exit 0
        }
        break
    }

    Write-ManualInputs -LatestDir (Join-Path $PSScriptRoot "artifacts\latest")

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
        Write-Host ("[OK] PDF outputs: each assignment folder contains result.pdf") -ForegroundColor Green
    } else {
        Write-Stage -Stage "DONE" -Percent 100 -Message "Completed without index file"
    }
}
catch {
    Write-Host ""
    Write-Host ("[ERR] Pipeline failed: {0}" -f $_.Exception.Message) -ForegroundColor Red
    Write-Host "[HINT] If this is a login/session issue, reopen LMS in the same browser window and retry."
    exit 1
}
