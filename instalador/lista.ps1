# Lista cada arquivo instalado com o seu SHA-256, para provar que dois instaladores entregam exatamente a mesma coisa.
# Fica de fora só o desinstalador (unins*), que o próprio instalador cria com a data do dia.
# Uso: lista.ps1 -Pasta <programa instalado> -Saida <arquivo.csv>
param([string]$Pasta, [string]$Saida)
$ErrorActionPreference = "Stop"
$raiz = (Get-Item -LiteralPath $Pasta).FullName.Length + 1
Get-ChildItem -LiteralPath $Pasta -Recurse -File -Force |
  Where-Object { $_.Name -notlike "unins*" } |
  ForEach-Object { "$($_.FullName.Substring($raiz)),$((Get-FileHash -LiteralPath $_.FullName).Hash)" } |
  Sort-Object |
  Set-Content -Path $Saida -Encoding utf8
