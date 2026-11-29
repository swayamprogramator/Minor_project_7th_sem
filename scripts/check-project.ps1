param(
    [string]$Python = "",
    [int]$BackendPort = 8010,
    [int]$LlmPort = 8001,
    [int]$ConfidencePort = 8002,
    [int]$FrontendPort = 5173
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
if (-not $Python) {
    $ProjectPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    $Python = if (Test-Path $ProjectPython) { $ProjectPython } else { "python" }
}
$PythonPath = Join-Path $ProjectRoot "backend"
$Processes = @()
$LogDirectory = Join-Path $env:TEMP "resume-interview-check"
$OriginalEnvironment = @{
    PYTHONPATH = $env:PYTHONPATH
    DATABASE_URL = $env:DATABASE_URL
    MODEL_PATH = $env:MODEL_PATH
    MODEL_THREADS = $env:MODEL_THREADS
}

function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

function Assert-Command([string]$CommandName) {
    if (-not (Get-Command $CommandName -ErrorAction SilentlyContinue)) {
        throw "Required command '$CommandName' was not found in PATH."
    }
}

function Wait-ForHealth([string]$Name, [string]$Url) {
    for ($attempt = 1; $attempt -le 120; $attempt++) {
        try {
            $response = Invoke-RestMethod -Uri $Url -Method Get -TimeoutSec 2
            $modelReady = $Name -ne "LLM service" -or $response.model_loaded -eq $true
            if ($response.status -eq "ok" -and $modelReady) {
                Write-Host "${Name}: OK ($($response.service))" -ForegroundColor Green
                return
            }
        } catch {
        }
        Start-Sleep -Milliseconds 500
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

    Write-Step "Running Python project tests"
    Push-Location $ProjectRoot
    $env:PYTHONPATH = $PythonPath
    & $Python -m pytest -q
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
    $env:DATABASE_URL = "sqlite://"
    $env:MODEL_PATH = Join-Path $ProjectRoot "llm-service\models\qwen3-0.6b-v3-q4_k_m.gguf"
    if (-not $env:MODEL_THREADS) { $env:MODEL_THREADS = "2" }

    $services = @(
        @{ Name = "Backend"; AppDirectory = "backend"; Port = $BackendPort },
        @{ Name = "Confidence service"; AppDirectory = "confidence-service"; Port = $ConfidencePort }
    )
    & $Python -c "import llama_cpp" 2>$null
    $llmAvailable = $LASTEXITCODE -eq 0
    if ($llmAvailable) {
        $services += @{ Name = "LLM service"; AppDirectory = "llm-service"; Port = $LlmPort }
    } else {
        Write-Warning "LLM service health smoke skipped: llama-cpp-python is unavailable in this Python environment."
    }

    foreach ($service in $services) {
        $stdout = Join-Path $LogDirectory "$($service.Name -replace ' ', '-').out.log"
        $stderr = Join-Path $LogDirectory "$($service.Name -replace ' ', '-').err.log"
        $arguments = "-m uvicorn app.main:app --app-dir `"$($service.AppDirectory)`" --host 127.0.0.1 --port $($service.Port)"
        $process = Start-Process -FilePath $Python `
            -ArgumentList $arguments `
            -WorkingDirectory $ProjectRoot `
            -RedirectStandardOutput $stdout `
            -RedirectStandardError $stderr `
            -WindowStyle Hidden `
            -PassThru
        $Processes += $process
    }

    Wait-ForHealth "Backend" "http://127.0.0.1:$BackendPort/health"
    Wait-ForHealth "Confidence service" "http://127.0.0.1:$ConfidencePort/health"
    if ($llmAvailable) {
        Wait-ForHealth "LLM service" "http://127.0.0.1:$LlmPort/health"
    }

    Write-Host "`nAvailable project checks passed." -ForegroundColor Green
    if (-not $llmAvailable) { Write-Host "LLM inference health remains unverified." -ForegroundColor Yellow }
    Write-Host "Frontend build output: frontend\dist"
    Write-Host "Service logs: $LogDirectory"
}
finally {
    Pop-Location -ErrorAction SilentlyContinue
    foreach ($name in $OriginalEnvironment.Keys) {
        if ($null -eq $OriginalEnvironment[$name]) {
            Remove-Item "Env:\$name" -ErrorAction SilentlyContinue
        } else {
            Set-Item "Env:\$name" $OriginalEnvironment[$name]
        }
    }
    Stop-StartedProcesses
}
