# TF Traduz

Dublagem ao vivo, **offline**, para transmissões. O programa escuta o áudio **Original**, descobre sozinho
qual idioma está sendo falado e entrega um canal de áudio por idioma:

- o canal do idioma que está sendo falado recebe o **original**;
- os outros canais recebem a **tradução falada**, com voz masculina se quem fala é homem e feminina se é mulher;
- quando o palestrante troca de idioma, os canais trocam sozinhos.

| Quem fala | Canal Português | Canal Inglês | Canal Chinês |
|---|---|---|---|
| Inglês | tradução | **original** | tradução |
| Português | **original** | tradução | tradução |
| Chinês | tradução | tradução | **original** |

O Master da transmissão não passa pelo programa: continua sendo o áudio original do vMix.

## Instalar

O instalador já traz **tudo**: o programa, o reconhecimento, o tradutor, as vozes (com o chinês) e os motores de placa
de vídeo. Depois de instalado, nada é baixado e ele funciona sem internet.

1. Abra a página de [Releases](https://github.com/tf-live/Tf_Traduz/releases) (é pública: não precisa entrar no GitHub).
2. Na [versão 0.1.6](https://github.com/tf-live/Tf_Traduz/releases/tag/build-11), que é a do instalador completo, baixe os
   **três arquivos** para a mesma pasta: `TF-Traduz-Instalador.exe`, `TF-Traduz-Instalador-1.bin` e
   `TF-Traduz-Instalador-2.bin`. São uns 4 GB; vêm em três porque o GitHub não aceita arquivo de 2 GB ou mais.
3. Espere os três downloads terminarem e abra o `TF-Traduz-Instalador.exe`. Depois, passe a atualização (abaixo).
4. O Windows pode mostrar “O Windows protegeu o computador” (o programa não tem assinatura digital):
   clique em **Mais informações** e **Executar assim mesmo**.

Precisa de Windows 10 ou 11 de 64 bits e uns 6 GB livres no disco para o programa, fora os arquivos baixados, que podem
ser apagados depois. Não pede senha de administrador. Para outro computador, leve os três arquivos num pendrive.

De memória, ele usa uns 2 GB, mais uns 3 GB se a tradução ficar no processador. Na placa de vídeo, uns 4,5 GB. Se a memória do computador estiver
acabando, o rodapé avisa: feche outros programas, porque com ela cheia o som pode falhar.

### Um arquivo só

A página de Releases não aceita arquivo de 2 GB ou mais, por isso o completo (0.1.6) fica lá em três partes. Para tê-lo num
`.exe` só, de 4 GB: aba **Actions** → **Instalador em arquivo único** → **Run workflow**. Em uns 30 minutos o link aparece no
alto da página daquela execução e vale por 2 dias. Baixado uma vez, o arquivo serve para qualquer computador: guarde num HD
ou pendrive.

### Atualizar

Quem já tem a 0.1.5 ou mais nova instalada baixa **um arquivo só**, o `TF-Traduz-Atualizacao.exe`, e abre. A mais nova é a
[0.2.0](https://github.com/tf-live/Tf_Traduz/releases/tag/build-15). Ele traz o que a versão tem de novo, fecha o programa se estiver aberto e mantém os modelos e os seus ajustes
(entrada, saídas, vozes, volumes). Nada é baixado depois.

O instalador completo mais recente é o da [0.1.6](https://github.com/tf-live/Tf_Traduz/releases/tag/build-11). Num computador
novo, instale o completo e depois a atualização.

**Placa de vídeo.** Ouvir e traduzir são as partes pesadas e rodam na placa de vídeo quando dá. O programa tenta, nesta
ordem: placa NVIDIA (CUDA), qualquer placa de vídeo (Vulkan) e, por último, o processador. Cada tentativa só vale depois de
traduzir duas frases e de entender uma frase gravada; se uma falhar, ele passa para a próxima sozinho. O rodapé mostra onde
ficou (“Ouvir e traduzir: placa de vídeo”) e os tempos de ouvir, traduzir e falar.

Sem placa de vídeo o programa funciona, mas não acompanha uma conversa corrida: pula frases para não atrasar.

O tradutor e as vozes se preparam sozinhos quando o programa abre; o rodapé avisa quando está tudo pronto. Na série
RTX 50 a primeira vez pode levar alguns minutos em “Ligando o tradutor”: o driver da NVIDIA prepara o motor para a placa
e guarda o resultado. Nas vezes seguintes é rápido. Abra o programa uma vez antes do evento.

## A tela

Cada voz é uma faixa, uma embaixo da outra, na mesma régua de tempo: o Original em cima e um idioma em cada faixa de baixo.
No meio de cada faixa corre a **esteira**: os riscos são o som passando, o agora fica na direita e o que já passou anda para
a esquerda. Dá para ver a fala entrar no Original e, segundos depois, sair traduzida em cada idioma.

Cada idioma tem a sua cor, sempre a mesma. Quando a faixa está passando o original (é o idioma falado), os riscos ficam
claros, como os do Original. Vermelho é só no ar e **Mudo**; âmbar é aviso e **Forçar original**.

- **Original** (a faixa de cima): o programa **escuta desde que abre**, sem precisar do Iniciar, e a esteira já se mexe.
  Mostra o **idioma falado agora**, se a voz é masculina ou feminina e o que foi ouvido. Se nada estiver chegando, o aviso
  amarelo diz o que conferir.
- **Iniciar**: liga a tradução e as saídas dos idiomas. No ar, a luz vermelha acende e o botão vira **Parar**.
- **Uma faixa por idioma**: abre com Português e Inglês. Em cada uma:
  - o nome do idioma e o que o canal está tocando: **Original**, **Traduzindo**, **Preparando** ou **Em silêncio**;
  - o **atraso** do canal e, em amarelo, as **frases puladas** (se o número crescer, o computador não está dando conta);
  - **“Falado agora”** quando o original está sendo falado nesse idioma;
  - **“Recebendo o original”**: prova de que o sinal chega ao tradutor;
  - a esteira, com o medidor de nível na ponta, e o último texto falado;
  - **Ouvir**: escuta aquele canal só no PC, no fone ou na caixa escolhida no alto da tela (veja abaixo);
  - **Mudo** e **Forçar original**, o botão de pânico: passa o original direto até você soltar.
- **Ajustar**, em cada faixa: abre a gaveta com o que se acerta uma vez. No Original, a entrada e os canais dela, a
  **saída do original** com volume (veja abaixo) e o **Testar com arquivo…**. Num idioma, a **saída** (linha do VAC ou
  interface de áudio) e os canais dela, o volume e o **Bafinho** com o volume dele (veja abaixo). A gaveta já vem aberta
  quando falta escolher o cabo. Fechada, a faixa mostra o nome do cabo ao lado do botão.
- **Adicionar idioma**: abre o cadastro (idioma, saída, vozes). Em cada faixa, **Editar** muda e **Tirar** remove.
- **Ajustes** (no alto): atraso dos canais, pausa que fecha a frase, idiomas que podem ser falados, motor de tradução e
  começar a traduzir sozinho ao abrir.
- **Testar com arquivo…** (na gaveta do Original): toca uma gravação (MP4, MOV, MKV, WAV, MP3…) como se fosse a entrada,
  para ouvir o resultado sem evento. Usa no máximo os primeiros 20 minutos.

## Ligando com o Virtual Audio Cable (VAC) e o vMix

O programa enxerga qualquer dispositivo de áudio do Windows: as linhas do VAC e as interfaces de áudio.
Cada cabo do VAC é de mão única: o que um programa **toca** em “Line N” aparece para quem **grava** de “Line N”.

Exemplo com 3 cabos:

| Cabo | Quem toca nele | Quem grava dele |
|---|---|---|
| Line 1 | vMix (um bus com os microfones) ou o Zoom | TF Traduz, entrada do **Original** |
| Line 2 | TF Traduz, saída do canal **Português** | vMix, entrada de áudio ligada só no bus do português |
| Line 3 | TF Traduz, saída do canal **Inglês** | vMix, entrada de áudio ligada só no bus do inglês |

No vMix, o cabo do Original se escolhe em **Settings → Audio Outputs**, no bus que leva o som original; no Audio Mixer,
a letra desse bus precisa estar acesa nas entradas que têm fala. Cada linha de idioma volta para o vMix como uma entrada
de áudio: tire essa entrada do Master e deixe só no bus daquele idioma.

Cuidados tirados do manual do VAC:

- Deixe tudo em **48 kHz** (cabos, vMix e a entrada do Original). Com formatos iguais o cabo não converte nada;
  a conversão do próprio cabo é simples e pode tirar qualidade.
- Deixe o **controle de volume do cabo desligado** (é o padrão do VAC). Ajuste o volume no TF Traduz ou no vMix.
- Não some dois sinais altos no mesmo cabo: a mistura do VAC corta no pico em vez de limitar.
- Não é preciso mexer no ajuste de relógio do cabo (“Clock corr ratio”): o TF Traduz compensa a diferença
  de relógio entre a placa e o cabo sozinho.
- Por área de trabalho remota (RDP) os cabos podem não aparecer. Use o programa direto na máquina.
- O Windows pode calar qualquer programa que grava, inclusive de um cabo virtual, se este acesso estiver desligado:
  Configurações → Privacidade e segurança → Microfone → “Permitir que aplicativos da área de trabalho acessem o
  microfone”. O TF Traduz percebe e avisa na faixa do Original.

### Prova dos cabos no seu PC (1 minuto)

Com três linhas do VAC livres, o programa testa o caminho inteiro sozinho: toca uma conversa de teste na
linha do Original, escuta, traduz, entrega nas outras duas e confere o que chegou em cada uma. Na pasta do
programa (clique com o botão direito no ícone → **Abrir local do arquivo**):

```
tf-traduz-diag.exe --cabos --cabo-a "Line 1" --cabo-b "Line 2" --cabo-c "Line 3" --cabos-modo real
```

O resultado sai na tela e na pasta `tf-traduz-saida` (relatório e um MP3 do que saiu em cada linha). Sem
`--cabos-modo real` ele faz a mesma prova com tons no lugar da fala: confere só o caminho do áudio, em 30 s.

O TF Traduz abre os dispositivos em WASAPI compartilhado, o modo mais compatível: outros programas podem
usar o mesmo cabo ao mesmo tempo.

## Rotear o original e ouvir no PC

**Saída do Original.** Na faixa do Original, clique em **Ajustar** e escolha a saída: o som passa direto para ela, em estéreo e sem o atraso dos
idiomas. Funciona desde que o programa abre, com ou sem Iniciar, e ligar ou desligar a tradução não interrompe. O volume e
o Mudo dali valem só para essa saída: os idiomas continuam recebendo o original normalmente.

- Escolhendo a entrada como “Canais 1+2 somados”, os dois lados saem separados, em estéreo. Com “Só canal 3”, por exemplo,
  aquele canal sai igual nos dois lados.
- O programa não deixa sair pelo **mesmo cabo da entrada**: o som voltaria em círculo. Isso vale também para os idiomas.
- Fechar o programa corta essa saída. Se ela estiver em uso, ele pergunta antes.

**Ouvir.** O botão de cada faixa toca aquele canal só no PC, sem mudar nada no que sai para os cabos. É um canal por
vez: clicar em outro troca, clicar de novo desliga.

- Escolha o fone ou a caixa no alto da tela, com o volume ao lado. O começo é a saída padrão do Windows.
- Funciona com o canal no **Mudo** e até sem saída nenhuma escolhida: dá para conferir uma tradução antes de mandar para o ar.
- O Original pode ser ouvido a qualquer momento; os idiomas, depois do Iniciar.
- O programa não deixa ouvir por uma saída que já leva algum canal, nem pela saída padrão do Windows se ela for um cabo
  virtual (o VAC costuma virar a padrão quando é instalado): o público ouviria junto.

## O que esperar

- **Atraso do original**: o canal do idioma que está sendo falado toca o original inteiro, sempre 2,5 s atrás. É de propósito:
  o programa precisa ouvir de 1 a 2 s para saber o idioma, e assim a troca acontece antes de o som sair. Dá para mudar nos
  Ajustes.
- **Atraso da tradução**: de 4 a 7 s da primeira palavra falada à primeira palavra traduzida, num computador com placa de vídeo.
  A tradução só começa quando a pessoa respira, e quem fala sem parar é cortado a cada 5 s no máximo.
- **Voz de intérprete**: a boca não bate com o vídeo.
- **Erros**: a tradução automática erra nome próprio, sigla e termo técnico, e se perde quando duas pessoas
  falam juntas. Em evento crítico, intérprete humano continua sendo o plano principal.
- **Se uma tradução falhar ou atrasar demais**, a frase é pulada e o canal continua na tradução. O original só entra no lugar
  dela pelo botão **Forçar original**. A faixa conta as frases puladas: se o número crescer, o computador não está dando conta.
- **Idioma falado**: um palpite errado sozinho não troca os canais. Se a mesma pessoa mudar de idioma no meio da fala, a troca
  pode levar uma frase; quando quem muda é outra pessoa, é na hora.
- **Um canal só**: sem saber o que pode ser falado, o programa considera todos os idiomas da lista. Marque nos
  Ajustes os idiomas que podem aparecer no evento; quanto menos opções, mais certeira a detecção.

## Bafinho: o original por baixo da tradução

Quando o produtor pedir a voz original fazendo a base, aperte **Bafinho** na faixa do idioma. Cada idioma tem o seu
botão e o seu volume, e tudo pode ser mexido no ar, sem estalo e sem cortar o som.

- **Volume**: de −40 a 0 dB, medido em relação ao original em volume normal. Vem em −18 dB; para base debaixo de voz o
  costume é de 15 a 20 dB abaixo. Dá para acertar o volume antes de ligar, e desligar não perde o ajuste.
- **O que toca**: o original inteiro, com o mesmo atraso dos canais, inclusive o som da sala entre as falas (palmas,
  risos, música).
- **Quando ele se cala sozinho**: nas falas que este canal já toca em volume normal, por estarem no idioma dele. Assim
  a mesma frase nunca é ouvida duas vezes.
- O volume do canal e o Mudo valem para tudo, bafinho incluído. O **Forçar original** passa por cima dele.

## Português do Brasil

O canal Português é o do **Brasil**:

- a tradução é pedida como `pt-BR` (celular, ônibus, tela, equipe, “estou assistindo”), e cada montagem confere
  isso sozinha com oito frases em que Brasil e Portugal falam diferente;
- as vozes padrão são a **M4** e a **F3**, escolhidas por medição como as de sotaque mais brasileiro entre as dez
  do modelo ([docs/MEDICOES.md](docs/MEDICOES.md)). Em **Editar**, na faixa do idioma, dá para ouvir e trocar;
- números, dinheiro, horas, datas e porcentagens são escritos por extenso antes da voz (“R$ 250,00” vira
  “duzentos e cinquenta reais”); vale também para inglês e espanhol;
- voz feminina agradece com “obrigada” e masculina com “obrigado”.

Na entrada, o reconhecimento entende qualquer sotaque.

## Idiomas

Entrada (o que o palestrante fala) e saída (canais): Português, Inglês, Espanhol, Chinês (Mandarim), Francês,
Italiano, Alemão, Japonês, Coreano, Russo, Árabe, Hindi e Holandês.

As vozes de Português, Inglês, Espanhol e Chinês passaram pela conferência automática de clareza
([docs/MEDICOES.md](docs/MEDICOES.md)). As outras existem no modelo, mas ainda não foram conferidas: ouça antes
de usar em evento.

## O que já foi testado e o que falta

Testado a cada montagem, por programa: a lógica dos canais, o reconhecimento, a tradução para o português do Brasil, as
vozes e **a instalação num Windows limpo**: o completo, a atualização por cima, a internet cortada, e um robô que clica em todos os
botões enquanto um cabo de áudio virtual (VB-CABLE) grava o que sai: a saída do Original, os idiomas e o Ouvir. No fim é
desinstalado. A versão só ganha a etiqueta **Latest** se passar em tudo.

Cada montagem também passa uma conversa corrida, com respiradas curtas e um convidado que fala inglês, em quatro idiomas ao
mesmo tempo. Como o GitHub não tem placa de vídeo, ela roda em câmera lenta.

No notebook do Tiago (RTX 4070), em 28/12/2026: VAC, vMix junto e tradução na placa de vídeo funcionaram.

**Ainda não foi testado**:

- o reconhecimento na placa de vídeo (o GitHub não tem uma): o mesmo programa foi provado no processador;
- com a XR18 ou outra interface;
- em evento, com sala, ruído, música e gente falando junto;
- se as vozes agradam: isso só o ouvido decide.

Se algo der errado, o botão **logs** no rodapé abre a pasta com os arquivos para enviar.

## Conferências sem tela

Na pasta do programa há um segundo executável, `tf-traduz-diag.exe`, que mostra texto:

```
tf-traduz-diag.exe --dispositivos        lista entradas e saídas de áudio
tf-traduz-diag.exe --selftest            confere a instalação inteira e grava um relatório
tf-traduz-diag.exe --e2e                 conversa de teste em inglês, português e espanhol
tf-traduz-diag.exe --arquivo fala.wav    passa um áudio pelo programa e grava um WAV por idioma
tf-traduz-diag.exe --cabos --cabo-a "Line 1" --cabo-b "Line 2" --cabo-c "Line 3"
                                         prova com cabos virtuais (veja acima)
```

## Por dentro

1. **Detector de fala** (Silero) corta o original em trechos: quanto mais comprido o trecho, menor a pausa que o fecha.
2. **Whisper turbo** descobre o idioma e transcreve. Na placa de vídeo, pelo `tf-ouvido` (`nativo/ouvido`, feito com o
   whisper.cpp); sem placa, pelo sherpa-onnx no processador. Na placa, quando um trecho continua uma frase, ela é ouvida
   de novo inteira, do começo até ali: é desse texto que a tradução sai.
3. **Quem fala**: a assinatura da voz (CAM++) diz se é a mesma pessoa, e um classificador, se é homem ou mulher
   (`gender.py`). O idioma só troca com prova que pese mais do que a chance de nada ter mudado (`decisao.py`).
4. **TranslateGemma 4B** (modelo aberto do Google, rodando no llama.cpp) traduz a frase em construção: a cada trecho, a
   frase inteira até ali, obrigada a começar pelo que o público já ouviu. Só é dito o que não muda mais; o fim espera o
   próximo trecho, ou 0,7 s de silêncio. As medidas estão em [docs/MEDICOES.md](docs/MEDICOES.md).
5. **Supertonic 3** fala a tradução (Kokoro no mandarim). Cada idioma tem a sua fila de tradução e de voz.
6. Cada canal toca, na ordem em que foi dito, o original ou a tradução, nunca os dois e nunca um no lugar do outro (`channel.py`).

Tudo roda na própria máquina. Licenças de cada peça: [docs/LICENCAS.md](docs/LICENCAS.md).

## Para mexer no código

```
pip install -r requirements-build.txt
python -m pytest tests -q            # lógica, sem modelos
python -m tf_traduz                  # abre a tela
python -m tf_traduz --e2e            # conversa de teste com os modelos de verdade
python -m tf_traduz --conversa --idiomas pt,en,es,zh      # conversa corrida em quatro idiomas (--ritmo 0.1 = câmera lenta)
```

A cada envio para `main`, o GitHub Actions roda os testes, monta a atualização, publica como **Pre-release**, instala num
Windows limpo e, se o robô aprovar, marca como **Latest**. Leva uma hora.
