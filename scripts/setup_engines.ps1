<#
.SYNOPSIS
    Cài đặt dependency và tải model cho các TTS engine của VoiceCraft.

.DESCRIPTION
    Script này là nơi duy nhất chịu trách nhiệm provision engine. Các engine
    trong AI_Backend/engines/ đều trỏ người dùng về đây khi thiếu dependency,
    nên tên tham số -Engine phải giữ nguyên: piper | vieneu | viettts | edge.

    Lý do tách khỏi requirements.txt: model .onnx nặng hàng chục MB và
    VieNeu-TTS có bộ dependency riêng dễ xung đột với FastAPI, không thể gộp
    chung vào một lần `pip install`.

.PARAMETER Engine
    Engine cần cài. Mặc định "all" — cài mọi engine chạy được trên máy này.

.PARAMETER Force
    Tải lại model kể cả khi file đã tồn tại.

.EXAMPLE
    .\scripts\setup_engines.ps1 -Engine piper
    .\scripts\setup_engines.ps1 -Engine vieneu
    .\scripts\setup_engines.ps1              # cài tất cả
#>

[CmdletBinding()]
param(
    [ValidateSet('all', 'base', 'piper', 'vieneu', 'viettts', 'edge')]
    [string]$Engine = 'all',

    [switch]$Force
)

$ErrorActionPreference = 'Stop'

# Đường dẫn suy ra từ vị trí script, không hardcode ổ đĩa
$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$BackendDir  = Join-Path $ProjectRoot 'AI_Backend'
$ModelsDir   = Join-Path $BackendDir 'models'
$ExternalDir = Join-Path $BackendDir 'external'
$VieNeuDir   = Join-Path $ProjectRoot 'VieNeu-TTS'

function Write-Step  { param([string]$m) Write-Host "`n=== $m ===" -ForegroundColor Cyan }
function Write-Ok    { param([string]$m) Write-Host "  [OK] $m" -ForegroundColor Green }
function Write-Warn2 { param([string]$m) Write-Host "  [!]  $m" -ForegroundColor Yellow }
function Write-Err2  { param([string]$m) Write-Host "  [X]  $m" -ForegroundColor Red }

function Get-PythonExe {
    <#
      Tìm Python khả dụng. Ưu tiên venv của repo để không rác hoá Python hệ
      thống; nếu chưa có venv thì dùng python trên PATH.
    #>
    $venvPy = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
    if (Test-Path $venvPy) { return $venvPy }

    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }

    $cmd = Get-Command py -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }

    throw "Không tìm thấy Python. Cài Python 3.10+ rồi chạy lại."
}

function Invoke-Download {
    <#
      Tải file với thanh tiến trình tắt — ProgressPreference mặc định làm
      Invoke-WebRequest chậm gấp nhiều lần khi tải file lớn.
    #>
    param([string]$Url, [string]$OutFile)

    if ((Test-Path $OutFile) -and -not $Force) {
        Write-Ok "Đã có sẵn: $(Split-Path -Leaf $OutFile)"
        return
    }

    $parent = Split-Path -Parent $OutFile
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }

    # Tải ra .part rồi đổi tên, tránh để lại file hỏng khi mạng đứt giữa chừng
    $tmp = "$OutFile.part"
    Write-Host "  Đang tải $(Split-Path -Leaf $OutFile) ..." -NoNewline
    $prev = $ProgressPreference
    $ProgressPreference = 'SilentlyContinue'
    try {
        Invoke-WebRequest -Uri $Url -OutFile $tmp -UseBasicParsing
        Move-Item -Path $tmp -Destination $OutFile -Force
        Write-Host " xong" -ForegroundColor Green
    }
    catch {
        Write-Host ""
        if (Test-Path $tmp) { Remove-Item $tmp -Force -ErrorAction SilentlyContinue }
        throw "Tải thất bại từ $Url : $($_.Exception.Message)"
    }
    finally {
        $ProgressPreference = $prev
    }
}

function Install-Base {
    Write-Step 'Cài dependency chung (FastAPI, uvicorn, edge-tts, onnxruntime)'
    $py = Get-PythonExe
    Write-Host "  Python: $py"

    $req = Join-Path $BackendDir 'requirements.txt'
    if (-not (Test-Path $req)) { throw "Không thấy $req" }

    & $py -m pip install --upgrade pip --quiet
    & $py -m pip install -r $req
    if ($LASTEXITCODE -ne 0) { throw "pip install thất bại (exit $LASTEXITCODE)" }
    Write-Ok 'Dependency chung đã cài'
}

function Install-Piper {
    Write-Step 'Engine Piper — model VITS tiếng Việt (offline 100%)'

    $piperDir = Join-Path $ModelsDir 'piper'
    if (-not (Test-Path $piperDir)) { New-Item -ItemType Directory -Path $piperDir -Force | Out-Null }

    # Model fine-tune tiếng Việt của phatjkk (VITS, 22.05 kHz).
    # Cần cả .onnx lẫn .onnx.json — thiếu file json thì engine bỏ qua model.
    $base = 'https://huggingface.co/phatjkk/vits-tts-vietnamese/resolve/main'
    $pairs = @(
        @{ Name = 'pretrained_vi'; Onnx = "$base/pretrained_vi.onnx"; Json = "$base/pretrained_vi.onnx.json" }
    )

    foreach ($p in $pairs) {
        try {
            Invoke-Download -Url $p.Onnx -OutFile (Join-Path $piperDir "$($p.Name).onnx")
            Invoke-Download -Url $p.Json -OutFile (Join-Path $piperDir "$($p.Name).onnx.json")
            Write-Ok "Model $($p.Name) sẵn sàng"
        }
        catch {
            Write-Err2 "Không tải được $($p.Name): $($_.Exception.Message)"
            Write-Warn2 "Tải thủ công từ https://huggingface.co/phatjkk/vits-tts-vietnamese vào $piperDir"
        }
    }

    # piper-tts đóng gói sẵn espeak-ng-data nên phoneme hoá chuẩn trên Windows.
    # Thiếu nó Piper vẫn chạy nhưng lùi về ánh xạ ký tự, phát âm sai rất nhiều.
    $py = Get-PythonExe
    & $py -m pip install "piper-tts>=1.6.0"
    if ($LASTEXITCODE -eq 0) { Write-Ok 'piper-tts (eSpeak phonemizer) đã cài' }
    else { Write-Warn2 'Không cài được piper-tts — Piper sẽ phát âm kém chính xác' }
}

function Install-VieNeu {
    Write-Step 'Engine VieNeu-TTS — on-device + nhân bản giọng (48 kHz)'

    if (-not (Test-Path (Join-Path $VieNeuDir 'src\vieneu'))) {
        Write-Warn2 'Submodule VieNeu-TTS chưa được checkout. Đang lấy về...'
        Push-Location $ProjectRoot
        try {
            git submodule update --init --depth 1 VieNeu-TTS
            if ($LASTEXITCODE -ne 0) { throw "git submodule update thất bại (exit $LASTEXITCODE)" }
        }
        finally { Pop-Location }
    }
    Write-Ok "Submodule có tại $VieNeuDir"

    # uv dựng môi trường riêng từ pyproject.toml của VieNeu — cách sạch nhất,
    # vì VieNeu ghim phiên bản onnxruntime/tokenizers dễ đụng với FastAPI.
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        Write-Host '  Dùng uv để dựng môi trường VieNeu...'
        Push-Location $VieNeuDir
        try {
            & uv sync
            if ($LASTEXITCODE -ne 0) { Write-Warn2 'uv sync báo lỗi — thử `uv run` khi tổng hợp' }
            else { Write-Ok 'Môi trường VieNeu sẵn sàng (uv)' }
        }
        finally { Pop-Location }
    }
    else {
        Write-Warn2 'Không có uv. Cài dependency VieNeu vào Python hiện tại (có thể xung đột).'
        Write-Warn2 'Khuyến nghị: winget install --id=astral-sh.uv'
        $py = Get-PythonExe
        & $py -m pip install onnxruntime soundfile sea-g2p huggingface_hub tokenizers
        if ($LASTEXITCODE -ne 0) { Write-Err2 'Cài dependency VieNeu thất bại' }
        else { Write-Ok 'Dependency VieNeu đã cài' }
    }

    Write-Warn2 'Lần tổng hợp đầu tiên cần mạng để tải model từ Hugging Face (~vài phút).'
    Write-Warn2 'Sau khi model vào cache thì chạy offline hoàn toàn.'
}

function Install-VietTts {
    Write-Step 'Engine VietTTS — server riêng, license CC BY-NC (phi thương mại)'

    Write-Warn2 'LƯU Ý LICENSE: model VietTTS theo CC BY-NC — CHỈ dùng phi thương mại.'

    if (-not (Test-Path $ExternalDir)) { New-Item -ItemType Directory -Path $ExternalDir -Force | Out-Null }
    $repoDir = Join-Path $ExternalDir 'viet-tts'

    if (Test-Path (Join-Path $repoDir '.git')) {
        Write-Ok "Repo đã có tại $repoDir"
    }
    else {
        Write-Host '  Đang clone dangvansam/viet-tts ...'
        git clone --depth 1 https://github.com/dangvansam/viet-tts.git $repoDir
        if ($LASTEXITCODE -ne 0) {
            Write-Err2 'Clone thất bại. Kiểm tra mạng hoặc clone thủ công.'
            return
        }
        Write-Ok "Đã clone vào $repoDir"
    }

    # VietTTS chạy như một HTTP server rời ở port 8298; engine chỉ là HTTP client.
    # Docker là đường chạy được khuyến nghị vì repo ghim rất nhiều dependency nặng.
    $docker = Get-Command docker -ErrorAction SilentlyContinue
    if ($docker) {
        Write-Ok 'Có Docker. Khởi động server bằng:'
        Write-Host "    cd `"$repoDir`"; docker compose up -d" -ForegroundColor White
    }
    else {
        Write-Warn2 'Không có Docker. Cài thủ công theo README của repo rồi chạy:'
        Write-Host '    viettts server --host 127.0.0.1 --port 8298' -ForegroundColor White
    }
}

function Install-Edge {
    Write-Step 'Engine Edge Neural (online)'
    $py = Get-PythonExe
    & $py -m pip install "edge-tts>=6.1.9"
    if ($LASTEXITCODE -ne 0) { throw "Cài edge-tts thất bại (exit $LASTEXITCODE)" }
    Write-Ok 'edge-tts đã cài (cần internet khi dùng)'
}

function Show-Status {
    Write-Step 'Kiểm tra trạng thái engine'
    $py = Get-PythonExe
    Push-Location $ProjectRoot
    try {
        # Gọi thẳng registry để báo cáo khớp với những gì backend thật sự thấy
        $code = @'
import sys
sys.path.insert(0, ".")
from AI_Backend.engines import describe_engines
for e in describe_engines():
    mark = "[OK]" if e["available"] else "[--]"
    print(f'{mark} {e["name"]:<8} {e["display_name"]}')
    if not e["available"]:
        print(f'        {e["unavailable_reason"]}')
'@
        & $py -c $code
    }
    catch {
        Write-Warn2 "Không kiểm tra được trạng thái: $($_.Exception.Message)"
    }
    finally { Pop-Location }
}

# ---- Điều phối ----

Write-Host "VoiceCraft — Setup Engines" -ForegroundColor Magenta
Write-Host "Project: $ProjectRoot"

if (-not (Test-Path $ModelsDir))   { New-Item -ItemType Directory -Path $ModelsDir -Force | Out-Null }
if (-not (Test-Path $ExternalDir)) { New-Item -ItemType Directory -Path $ExternalDir -Force | Out-Null }

switch ($Engine) {
    'base'    { Install-Base }
    'piper'   { Install-Base; Install-Piper }
    'vieneu'  { Install-Base; Install-VieNeu }
    'viettts' { Install-Base; Install-VietTts }
    'edge'    { Install-Base; Install-Edge }
    'all' {
        Install-Base
        # Mỗi engine độc lập: một engine hỏng không được chặn các engine còn lại
        foreach ($fn in 'Install-Piper', 'Install-VieNeu', 'Install-VietTts') {
            try { & $fn }
            catch { Write-Err2 "$fn lỗi: $($_.Exception.Message)" }
        }
    }
}

Show-Status
Write-Host "`nHoàn tất. Khởi động backend: python -m AI_Backend.main" -ForegroundColor Magenta
