param(
    [string]$Python = "python",
    [int]$BackendPort = 8000,
    [int]$LlmPort = 8001,
    [int]$ConfidencePort = 8002,
    [int]$FrontendPort = 5173
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectRoot "backend"
$Processes = @()
$LogDirectory = Join-Path $env:TEMP "resume-interview-check"

function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

function Assert-Command([string]$CommandName) {
    if (-not (Get-Command $CommandName -ErrorAction SilentlyContinue)) {
        throw "Required command '$CommandName' was not found in PATH."
    }
}

function Wait-ForHealth([string]$Name, [string]$Url) {
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        try {
            $response = Invoke-RestMethod -Uri $Url -Method Get -TimeoutSec 2
            if ($response.status -eq "ok") {
                Write-Host "${Name}: OK ($($response.service))" -ForegroundColor Green
                return
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }
    throw "$Name did not become healthy at $Url."
}

function Stop-StartedProcesses {
    foreach ($process in $Processes) {
        if ($process -and -not $process.HasExited) {
            Stop-Process -Id $process.Id -Force
        }
    }
}

try {
    Assert-Command $Python
    Assert-Command "npm"

    Write-Step "Running Python resume-parser tests"
    Push-Location $ProjectRoot
    $env:PYTHONPATH = $PythonPath
    & $Python -m pytest tests\test_resume_parser.py -q
    if ($LASTEXITCODE -ne 0) {
        throw "Resume-parser tests failed."
    }
    Pop-Location

    Write-Step "Building the React frontend"
    Push-Location (Join-Path $ProjectRoot "frontend")
    if (-not (Test-Path "node_modules")) {
        Write-Host "frontend\node_modules is missing. Run 'npm install' in frontend first." -ForegroundColor Yellow
    }
    & npm run build
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend build failed."
    }
    Pop-Location

    Write-Step "Starting the three FastAPI services"
    New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null

    $services = @(
        @{ Name = "Backend"; AppDirectory = "backend"; Port = $BackendPort },
        @{ Name = "LLM service"; AppDirectory = "llm-service"; Port = $LlmPort },
        @{ Name = "Confidence service"; AppDirectory = "confidence-service"; Port = $ConfidencePort }
    )

    foreach ($service in $services) {
        $stdout = Join-Path $LogDirectory "$($service.Name -replace ' ', '-').out.log"
        $stderr = Join-Path $LogDirectory "$($service.Name -replace ' ', '-').err.log"
        $arguments = "-m uvicorn app.main:app --app-dir `"$($service.AppDirectory)`" --host 127.0.0.1 --port $($service.Port)"
        $process = Start-Process -FilePath $Python `
            -ArgumentList $arguments `
            -WorkingDirectory $ProjectRoot `
            -RedirectStandardOutput $stdout `
            -RedirectStandardError $stderr `
            -PassThru
        $Processes += $process
    }

    Wait-ForHealth "Backend" "http://127.0.0.1:$BackendPort/health"
    Wait-ForHealth "LLM service" "http://127.0.0.1:$LlmPort/health"
    Wait-ForHealth "Confidence service" "http://127.0.0.1:$ConfidencePort/health"

    Write-Host "`nProject check passed." -ForegroundColor Green
    Write-Host "Frontend build output: frontend\dist"
    Write-Host "Service logs: $LogDirectory"
}
finally {
    Pop-Location -ErrorAction SilentlyContinue
    Remove-Item Env:\PYTHONPATH -ErrorAction SilentlyContinue
    Stop-StartedProcesses
}
