# Prepara Python y crea el acceso directo en el escritorio. Se puede repetir sin problema.
$ErrorActionPreference = 'Stop'
$base = Join-Path $env:USERPROFILE 'AnalisisPeso'
$py = Join-Path $base 'venv\Scripts\python.exe'
New-Item -ItemType Directory -Force $base | Out-Null
if (-not (Test-Path $py)) {
    python -m venv (Join-Path $base 'venv')
    & $py -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
    & $py -m pip install -r (Join-Path $PSScriptRoot 'app\requirements.txt')
}
$nombre = 'An' + [char]0xE1 + 'lisis de lanzamiento.lnk'
$acceso = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $base 'acceso.lnk'))
$acceso.TargetPath = Join-Path $base 'venv\Scripts\pythonw.exe'
$acceso.Arguments = '"' + (Join-Path $PSScriptRoot 'app\ventana.pyw') + '"'
$acceso.WorkingDirectory = Join-Path $PSScriptRoot 'app'
$acceso.IconLocation = Join-Path $PSScriptRoot 'app\web\icono.ico'
$acceso.Save()
Move-Item -Force (Join-Path $base 'acceso.lnk') (Join-Path ([Environment]::GetFolderPath('Desktop')) $nombre)
Write-Output 'Listo: abre el acceso directo del escritorio.'
