# RedTeam Plan - instalador (Windows): venv + dependencias + acceso directo en el escritorio
param(
    [string]$Root = (Split-Path -Parent $MyInvocation.MyCommand.Path),
    [switch]$NoPause
)
$ErrorActionPreference = 'Stop'
Set-Location $Root

function Finish([int]$Code) {
    if (-not $NoPause) { Read-Host 'Enter para cerrar' | Out-Null }
    exit $Code
}

Write-Host '=============================================='
Write-Host '  RedTeam Plan - Instalador (Windows)'
Write-Host '=============================================='

# 1) Comprobar Python 3.9+
$py = $null
foreach ($c in @('python', 'py')) {
    $cmd = Get-Command $c -ErrorAction SilentlyContinue
    if ($cmd) { $py = $c; break }
}
if (-not $py) {
    Write-Host '[!] Falta Python 3.9+ (python.org, marca "Add to PATH").'
    Finish 1
}
Write-Host "[*] Python: $(& $py --version 2>&1)"

# 2) Entorno virtual + dependencias (aislado: no toca tu Python)
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    Write-Host '[*] Creando entorno virtual .venv ...'
    & $py -m venv .venv
    if (-not (Test-Path '.venv\Scripts\python.exe')) {
        Write-Host '[!] No se pudo crear .venv'
        Finish 1
    }
}
Write-Host '[*] Instalando dependencias del backend (1-2 minutos) ...'
& '.venv\Scripts\python.exe' -m pip install -q --disable-pip-version-check -r backend\requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host '[!] Error instalando dependencias (revisa la conexion).'
    Finish 1
}
Write-Host '[OK] Dependencias del backend.'

# Motor RAPTOR (explotacion agentic, gadievron/raptor) - opcional, recomendado
if (Test-Path 'third_party\raptor\raptor.py') {
    Write-Host '[OK] Motor RAPTOR presente (third_party\raptor).'
} else {
    $gcmd = Get-Command git -ErrorAction SilentlyContinue
    if ($gcmd) {
        Write-Host '[*] Descargando motor RAPTOR (third_party\raptor) ...'
        & $gcmd.Source clone --depth 1 https://github.com/gadievron/raptor (Join-Path $Root 'third_party\raptor') 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) { Write-Host '[OK] RAPTOR: modo agentic listo (la explotacion completa necesita el CLI "claude" y clave).' }
        else { Write-Host '[i] No se pudo clonar RAPTOR: la prueba de explotacion indicara como activarlo.' }
    } else {
        Write-Host '[i] Sin git: RAPTOR se activara cuando clones third_party/raptor.'
    }
}

# 3) Interfaz: incluida ya compilada; solo se compila si falta (y hay Node)
if (-not (Test-Path 'frontend\build\index.html')) {
    $npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if ($npm) {
        Write-Host '[*] frontend\build no existe: compilando la interfaz (5-10 min) ...'
        Push-Location frontend
        & $npm.Source install --no-audit --no-fund
        & $npm.Source run build
        Pop-Location
        if (-not (Test-Path 'build\index.html')) {
            Write-Host '[!] Error compilando la interfaz.'
            Finish 1
        }
    } else {
        Write-Host '[!] Falta frontend\build y no hay Node: usa el release, que ya lo incluye.'
        Finish 1
    }
} else {
    Write-Host '[OK] Interfaz incluida (frontend\build).'
}

# 4) Acceso directo en el escritorio
$w = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
$lnkPath = Join-Path $desktop 'RedTeam Plan.lnk'
$lnk = $w.CreateShortcut($lnkPath)
$lnk.TargetPath = (Join-Path $Root 'run_desktop.bat')
$lnk.WorkingDirectory = $Root
$lnk.WindowStyle = 7
$lnk.IconLocation = (Join-Path $env:SystemRoot 'System32\imageres.dll,109')
$lnk.Save()
Write-Host "[OK] Acceso directo: $lnkPath"
Write-Host '[OK] Doble clic en "RedTeam Plan" y se abre http://127.0.0.1:8000 (todo 100% local).'
Finish 0
