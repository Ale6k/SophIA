# Cria o atalho "SophIA" na area de trabalho. Rode de novo se mover a pasta do projeto.
$pasta = $PSScriptRoot
$pythonw = Join-Path $pasta ".venv\Scripts\pythonw.exe"
$desktop = [Environment]::GetFolderPath("Desktop")
$atalho = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop "SophIA.lnk"))
$atalho.TargetPath = $pythonw
$atalho.Arguments = '"' + (Join-Path $pasta "app.py") + '"'
$atalho.WorkingDirectory = $pasta
$atalho.IconLocation = (Join-Path $pasta "static\sophia.ico") + ",0"
$atalho.Description = "SophIA - ouvir e estudar artigos"
$atalho.Save()
Write-Output "Atalho criado em $desktop"
