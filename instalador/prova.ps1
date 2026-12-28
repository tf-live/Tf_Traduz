# Prova do instalador numa máquina de teste do GitHub, um passo por vez, na ordem em que a pessoa faria.
# Uso: prova.ps1 -Passo <sem-completo|instala|atualiza|sem-internet|robo|cabo|desinstala> -Saida <pasta> [-Pasta <arquivos baixados>]
param([string]$Pasta, [string]$Passo, [string]$Saida)
$ErrorActionPreference = "Stop"
$exe = if ($Pasta) { Join-Path (Resolve-Path $Pasta).Path "TF-Traduz-Instalador.exe" }
$app = Join-Path $env:LOCALAPPDATA "Programs\TF Traduz"
$Saida = (New-Item -ItemType Directory -Force $Saida).FullName
$cabo = "VB-Audio Virtual Cable"

function Diz([bool]$ok, [string]$texto) {
  $l = "- $(if ($ok) { [char]0x2713 } else { [char]0x2717 }) $texto"
  Write-Host $l
  Add-Content -Path (Join-Path $Saida "relatorio-instalador.md") -Value $l -Encoding utf8
  if (-not $ok) { throw $texto }
}
function Instala([string]$log, [string]$qual = $exe) {
  $t = Get-Date
  $p = Start-Process $qual -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=`"$(Join-Path $Saida $log)`"" -Wait -PassThru
  @{ codigo = $p.ExitCode; seg = [int]((Get-Date) - $t).TotalSeconds }
}

switch ($Passo) {
  "sem-completo" {
    $r = Instala "atualiza-sem-ter.log" (Join-Path $Pasta "TF-Traduz-Atualizacao.exe")
    Diz ($r.codigo -ne 0 -and -not (Test-Path $app)) "a atualização, sem o completo instalado: avisa e não instala nada (código $($r.codigo))"
  }
  "instala" {
    $antes = Test-Path $app
    $r = Instala "instala$(if ($antes) { '-por-cima' }).log"
    $n = (Get-ChildItem $app -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum)
    Diz ($r.codigo -eq 0) "$(if ($antes) { 'instalou por cima' } else { 'instalou o completo' }) em $($r.seg) s: $($n.Count) arquivos, $([math]::Round($n.Sum / 1e9, 2)) GB"
    $faltam = @("TF Traduz.exe", "tf-traduz-diag.exe", "modelos\silero_vad_v5.onnx", "modelos\.ok-mt", "modelos\.ok-voz_zh",
                "modelos\llama\win-cuda\ggml-cuda.dll", "modelos\llama\win-cuda\cublasLt64_12.dll",
                "modelos\llama\win-vulkan\ggml-vulkan.dll", "modelos\llama\win-cpu\llama-server.exe",
                "LICENCAS.txt", "AVISO-GEMMA.txt") | Where-Object { -not (Test-Path -LiteralPath (Join-Path $app $_)) }
    Diz ($faltam.Count -eq 0) "programa, vozes e os três motores de tradução no lugar $faltam"
    $marcas = (Get-ChildItem -LiteralPath (Join-Path $app "modelos") -Filter ".ok-*" -Force).Count
    Diz ($marcas -eq 10) "$marcas de 10 pacotes marcados como instalados"
    $icones = @((Join-Path ([Environment]::GetFolderPath("Desktop")) "TF Traduz.lnk"),
                (Join-Path ([Environment]::GetFolderPath("Programs")) "TF Traduz.lnk")) | Where-Object { Test-Path $_ }
    Diz ($icones.Count -eq 2) "ícone na área de trabalho e no menu Iniciar"
  }
  "sem-internet" {
    # Regra de saída no firewall para cada executável do programa; a contraprova é um download que precisa falhar
    Set-NetFirewallProfile -Profile Domain, Public, Private -Enabled True
    $exes = @(Get-ChildItem $app -Recurse -Filter *.exe)
    $exes | ForEach-Object { New-NetFirewallRule -DisplayName "prova: $($_.Name)" -Direction Outbound -Program $_.FullName -Action Block | Out-Null }
    $vazia = Join-Path $env:RUNNER_TEMP "vazia"
    & (Join-Path $app "tf-traduz-diag.exe") --baixar --modelos $vazia *> (Join-Path $Saida "sem-internet.txt")
    $codigo = $LASTEXITCODE
    $global:LASTEXITCODE = 0               # a falha acima era a esperada: não pode reprovar o passo
    Get-Content (Join-Path $Saida "sem-internet.txt") -Tail 1 | Out-Host
    Diz ($codigo -ne 0) "internet cortada no firewall para os $($exes.Count) executáveis (um download de teste falhou, como devia)"
  }
  "robo" {
    $r = Join-Path $Saida "robo"
    $p = Start-Process (Join-Path $app "TF Traduz.exe") -PassThru `
      -ArgumentList "--robo", "`"$r`"", "--robo-completo", "--cabo-a", "`"$cabo`""
    $null = $p.Handle
    # com o programa aberto, abrir de novo só traz a mesma janela para a frente
    Start-Sleep 12
    $q = Start-Process (Join-Path $app "TF Traduz.exe") -PassThru
    $null = $q.Handle
    $saiu = $q.WaitForExit(20000)
    if (-not $saiu) { $q.Kill() }
    $segunda = $saiu -and $q.ExitCode -eq 0 -and -not $p.HasExited
    $terminou = $p.WaitForExit(20 * 60 * 1000)
    if (-not $terminou) { $p.Kill() }
    if (Test-Path "$r\relatorio-robo.md") { Get-Content "$r\relatorio-robo.md" -Encoding utf8 | Out-Host }
    Diz ($terminou -and $p.ExitCode -eq 0) "o robô abriu o programa instalado, sem internet, e clicou em tudo (código $($p.ExitCode))"
    Diz $segunda "abrir o programa duas vezes não abre dois"
  }
  "cabo" {
    $d = Join-Path $app "tf-traduz-diag.exe"
    & $d --dispositivos
    & $d --cabos --cabo-a $cabo --saida (Join-Path $Saida "cabo")
    Diz ($LASTEXITCODE -eq 0) "o programa instalado tocou e gravou num cabo de áudio do Windows"
  }
  "atualiza" {
    # como a pessoa faria: programa aberto, baixa o arquivo pequeno e abre
    $atual = Get-Item (Join-Path $Pasta "TF-Traduz-Atualizacao.exe")
    $modelos = Join-Path $app "modelos"
    $antes = Get-ChildItem $modelos -Recurse -File -Force | Measure-Object Length -Sum
    $sobra = Join-Path $app "_internal\sobra-da-versao-velha.txt"
    Set-Content $sobra "x"
    $p = Start-Process (Join-Path $app "TF Traduz.exe") -PassThru
    $null = $p.Handle
    Start-Sleep 10
    $aberto = -not $p.HasExited
    $r = Instala "atualiza.log" $atual.FullName
    Diz ($r.codigo -eq 0 -and $aberto -and $p.HasExited) "atualizou com o programa aberto em $($r.seg) s, com um arquivo de $([math]::Round($atual.Length / 1e6)) MB"
    $novos = @("ouvido\ggml-large-v3-turbo-q5_0.bin", "voz\3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx", ".ok-ouvido", ".ok-quem")
    $faltam = $novos | Where-Object { -not (Test-Path -LiteralPath (Join-Path $modelos $_)) }
    Diz ($faltam.Count -eq 0 -and (Test-Path (Join-Path $app "_internal\nativo\tf-ouvido.exe"))) "trouxe o reconhecimento na placa de vídeo e o de quem fala $faltam"
    $velhos = Get-ChildItem $modelos -Recurse -File -Force | Where-Object { $novos -notcontains $_.FullName.Substring($modelos.Length + 1) } | Measure-Object Length -Sum
    Diz (-not (Test-Path $sobra) -and $antes.Count -eq $velhos.Count -and $antes.Sum -eq $velhos.Sum) "trocou o programa e não mexeu nos modelos que já estavam lá ($($velhos.Count) arquivos)"
    $png = Join-Path $Saida "tela-depois-de-atualizar.png"
    $p = Start-Process (Join-Path $app "TF Traduz.exe") -ArgumentList "--tela-teste", "`"$png`"" -Wait -PassThru
    Diz ($p.ExitCode -eq 0 -and (Test-Path $png)) "o programa atualizado abre"
  }
  "desinstala" {
    $p = Start-Process (Join-Path $app "unins000.exe") -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait -PassThru
    for ($i = 0; $i -lt 60 -and (Test-Path $app); $i++) { Start-Sleep 1 }
    Diz (-not (Test-Path $app)) "desinstalou e não deixou nada na pasta do programa (código $($p.ExitCode))"
  }
}
