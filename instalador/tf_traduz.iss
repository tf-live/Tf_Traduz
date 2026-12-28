; Instalador completo do TF Traduz: programa, reconhecimento de fala, tradutor, vozes e motores de placa de vídeo.
; Depois de instalado, nada é baixado: funciona num computador sem internet.
;
; Montado pelo GitHub (.github/workflows/build.yml):
;   ISCC /DVersao=<versão> /DPrograma=<pasta do executável> /DModelos=<pasta dos modelos> /DSaida=<pasta> tf_traduz.iss
;
; O resultado são três arquivos (o .exe e dois .bin), porque o GitHub não aceita arquivo de 2 GB ou mais.
;
; Com /DArquivoUnico=1 sai o TF-Traduz-Completo.exe: os mesmos arquivos num .exe só, de 4 GB (o limite do Windows é 4,2 GB).
; Não cabe na página de Releases: quem monta e entrega é o .github/workflows/arquivo-unico.yml.
;
; Com /DAtualizacao=1 sai o TF-Traduz-Atualizacao.exe: um arquivo só, que troca o programa, acrescenta os modelos que a
; versão trouxe de novo e aproveita os do instalador completo. Sem ele instalado, avisa e não faz nada. Precisa de /DModelos.

#ifndef Versao
  #error Falta /DVersao
#endif
#ifndef Partes
  #define Partes 2
#endif
#ifndef Fatia
  ; 2 GB menos uma folga: o limite do GitHub é 2.147.483.648 bytes por arquivo
  #define Fatia "2147000000"
#endif
#define Nome "TF-Traduz-Instalador"
#ifdef ArquivoUnico
  #define Nome "TF-Traduz-Completo"
#endif
#ifdef Atualizacao
  #define Nome "TF-Traduz-Atualizacao"
#endif
#define Id "994919A7-CD21-4653-BA88-F1A171CE6C92"

[Setup]
; O AppId nunca muda: é por ele que uma versão nova reconhece a antiga e instala por cima
AppId={{{#Id}}
AppName=TF Traduz
AppVersion={#Versao}
AppVerName=TF Traduz {#Versao}
AppPublisher=TF
VersionInfoVersion={#Versao}
DefaultDirName={autopf}\TF Traduz
DisableProgramGroupPage=yes
DisableReadyPage=yes
; instala só para quem está usando o computador: não pede senha de administrador
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#Saida}
OutputBaseFilename={#Nome}
SetupIconFile=..\packaging\icone.ico
UninstallDisplayIcon={app}\TF Traduz.exe
UninstallDisplayName=TF Traduz
WizardStyle=modern
ShowLanguageDialog=no
#ifdef Atualizacao
; troca o programa onde ele já está
DisableDirPage=yes
#else
#ifndef ArquivoUnico
DiskSpanning=yes
DiskSliceSize={#Fatia}
#endif
#endif
#ifdef ArquivoUnico
Compression=lzma2/normal
#else
Compression=lzma2/max
#endif
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
; programa aberto durante a atualização: fecha sozinho
CloseApplications=force
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Messages]
ptbr.ChangeDiskTitle=Falta uma parte do instalador
ptbr.SelectDiskLabel2=Não achei o arquivo {#Nome}-%1.bin.%n%nOs arquivos baixados precisam estar juntos na mesma pasta, com os nomes originais. Coloque-o na pasta abaixo e clique em OK.
#ifdef Atualizacao
ptbr.FinishedLabel=O TF Traduz foi atualizado para a versão {#Versao}.%n%nSeus ajustes continuam os mesmos.
#else
ptbr.FinishedLabel=O TF Traduz está instalado, com tudo dentro: não precisa baixar mais nada nem ter internet.%n%nO ícone está na área de trabalho e no menu Iniciar.
#endif

[InstallDelete]
; bibliotecas da versão anterior
Type: filesandordirs; Name: "{app}\_internal"
#ifndef Atualizacao
; marcas de "instalado": só voltam no fim, se a cópia dos modelos chegar até o fim
Type: files; Name: "{app}\modelos\.ok-*"
; modelos que a versão 0.1.4 e anteriores baixavam por fora (até 6 GB): agora vêm no instalador
Type: filesandordirs; Name: "{localappdata}\TF Traduz\modelos"
#endif

[Files]
Source: "{#Programa}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\docs\LICENCAS.md"; DestDir: "{app}"; DestName: "LICENCAS.txt"; Flags: ignoreversion
Source: "AVISO-GEMMA.txt"; DestDir: "{app}"; Flags: ignoreversion
; novidades da 0.2: o reconhecimento na placa de vídeo (não comprime, então vai como está) e o de quem fala
Source: "{#Modelos}\ouvido\*.bin"; DestDir: "{app}\modelos\ouvido"; Flags: ignoreversion nocompression
Source: "{#Modelos}\voz\*.onnx"; DestDir: "{app}\modelos\voz"; Flags: ignoreversion
#ifdef Atualizacao
Source: "{#Modelos}\.ok-ouvido"; DestDir: "{app}\modelos"; Flags: ignoreversion
Source: "{#Modelos}\.ok-quem"; DestDir: "{app}\modelos"; Flags: ignoreversion
#endif
#ifndef Atualizacao
; reconhecimento, voz masculina/feminina e vozes. Sem as subpastas: são só exemplos e peças que o programa não usa
Source: "{#Modelos}\silero_vad_v5.onnx"; DestDir: "{app}\modelos"; Flags: ignoreversion
Source: "{#Modelos}\sherpa-onnx-whisper-turbo\*"; DestDir: "{app}\modelos\sherpa-onnx-whisper-turbo"; Flags: ignoreversion
Source: "{#Modelos}\sherpa-onnx-ced-tiny-audio-tagging-2024-04-19\*"; Excludes: "model.onnx"; DestDir: "{app}\modelos\sherpa-onnx-ced-tiny-audio-tagging-2024-04-19"; Flags: ignoreversion
Source: "{#Modelos}\sherpa-onnx-supertonic-3-tts-int8-2026-05-11\*"; DestDir: "{app}\modelos\sherpa-onnx-supertonic-3-tts-int8-2026-05-11"; Flags: ignoreversion
Source: "{#Modelos}\kokoro-multi-lang-v1_0\*"; Excludes: "lexicon-gb-en.txt"; DestDir: "{app}\modelos\kokoro-multi-lang-v1_0"; Flags: ignoreversion
; motores de tradução: placa NVIDIA, outras placas (Vulkan) e processador
Source: "{#Modelos}\llama\win-cuda\llama-server.exe"; DestDir: "{app}\modelos\llama\win-cuda"; Flags: ignoreversion
Source: "{#Modelos}\llama\win-cuda\*.dll"; DestDir: "{app}\modelos\llama\win-cuda"; Flags: ignoreversion
Source: "{#Modelos}\llama\win-cuda\LICENSE*"; DestDir: "{app}\modelos\llama\win-cuda"; Flags: ignoreversion
Source: "{#Modelos}\llama\win-vulkan\llama-server.exe"; DestDir: "{app}\modelos\llama\win-vulkan"; Flags: ignoreversion
Source: "{#Modelos}\llama\win-vulkan\*.dll"; DestDir: "{app}\modelos\llama\win-vulkan"; Flags: ignoreversion
Source: "{#Modelos}\llama\win-vulkan\LICENSE*"; DestDir: "{app}\modelos\llama\win-vulkan"; Flags: ignoreversion
Source: "{#Modelos}\llama\win-cpu\llama-server.exe"; DestDir: "{app}\modelos\llama\win-cpu"; Flags: ignoreversion
Source: "{#Modelos}\llama\win-cpu\*.dll"; DestDir: "{app}\modelos\llama\win-cpu"; Flags: ignoreversion
Source: "{#Modelos}\llama\win-cpu\LICENSE*"; DestDir: "{app}\modelos\llama\win-cpu"; Flags: ignoreversion
; tradutor: 2,5 GB que não comprimem, então vão como estão (instala mais rápido)
Source: "{#Modelos}\tradutor\*.gguf"; DestDir: "{app}\modelos\tradutor"; Flags: ignoreversion nocompression
; por último, as marcas de "instalado"
Source: "{#Modelos}\.ok-*"; DestDir: "{app}\modelos"; Flags: ignoreversion
#endif

[Icons]
Name: "{autoprograms}\TF Traduz"; Filename: "{app}\TF Traduz.exe"
Name: "{autodesktop}\TF Traduz"; Filename: "{app}\TF Traduz.exe"

[Run]
Filename: "{app}\TF Traduz.exe"; Description: "Abrir o TF Traduz agora"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\modelos"

[Code]
#ifdef Atualizacao
{ A atualização não tem o tradutor nem as vozes. Sem o instalador completo, ela não faria nada: melhor avisar aqui }
function InitializeSetup(): Boolean;
var
  pasta: String;
begin
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#Id}}_is1', 'Inno Setup: App Path', pasta) then
    pasta := '';
  Result := (pasta <> '') and FileExists(pasta + '\modelos\.ok-mt') and FileExists(pasta + '\modelos\.ok-stt');
  if not Result then
    SuppressibleMsgBox('Esta é a atualização: ela aproveita o tradutor e as vozes que já estão no computador.' + #13#10#13#10 +
      'Aqui o TF Traduz completo ainda não está instalado. Instale primeiro o completo e depois abra este arquivo de novo.',
      mbError, MB_OK, IDOK);
end;
#else
#ifndef ArquivoUnico
{ O .exe baixa em segundos e as partes de 2 GB em minutos: quem abre o instalador antes da hora precisa saber disso }
function InitializeSetup(): Boolean;
var
  i: Integer;
  falta: String;
begin
  falta := '';
  for i := 1 to {#Partes} do
    if not FileExists(ExpandConstant('{src}\{#Nome}-') + IntToStr(i) + '.bin') then
      falta := falta + #13#10 + '    {#Nome}-' + IntToStr(i) + '.bin';
  Result := falta = '';
  if not Result then
    SuppressibleMsgBox('Ainda falta nesta pasta:' + #13#10 + falta + #13#10#13#10 +
      'Baixe os três arquivos do TF Traduz na mesma pasta, espere os downloads terminarem e abra o instalador de novo.',
      mbError, MB_OK, IDOK);
end;
#endif
#endif
