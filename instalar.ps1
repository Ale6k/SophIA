# Instala a SophIA: cria o ambiente Python, instala as dependências e o atalho na área de trabalho.
# Uso: clique com o botão direito → Executar com PowerShell.
$ErrorActionPreference = "Stop"
$pasta = $PSScriptRoot
Set-Location $pasta

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "Python não encontrado. Instale o Python 3.12 em python.org (marque 'Add python.exe to PATH')."
    Read-Host "Enter para sair"; exit 1
}

if (-not (Test-Path ".venv")) {
    Write-Host "Criando o ambiente..."
    python -m venv .venv
}
Write-Host "Instalando as dependências (alguns minutos na primeira vez)..."
& ".venv\Scripts\python.exe" -m pip install --upgrade pip | Out-Null
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt

& (Join-Path $pasta "criar_atalho.ps1")
Write-Host ""
Write-Host "Pronto. Abra a SophIA pelo atalho na área de trabalho."
Read-Host "Enter para sair"
