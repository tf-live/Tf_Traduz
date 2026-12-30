# Medições

Tudo aqui foi medido, não estimado. Onde falta medir, está escrito.

## 27/12/2026 — clareza das vozes

Método: cada voz leu 3 frases de reunião; o Whisper turbo transcreveu de volta; conta-se a fração de
palavras erradas (0,000 = entendeu tudo). Máquina de teste: 2 núcleos ARM, sem placa de vídeo.

**Supertonic 3** (vozes usadas em português, inglês, espanhol e demais idiomas dele):

| Voz | Português | Inglês | Espanhol | Tom |
|---|---|---|---|---|
| F1 (padrão feminina) | 0,000 | 0,000 | 0,000 | 184–188 Hz |
| F2 | 0,000 | 0,000 | 0,000 | 195–232 Hz |
| F3 | 0,000 | 0,000 | 0,000 | 174–178 Hz |
| F4 (fala mais rápido) | 0,000 | 0,000 | 0,000 | 193–203 Hz |
| F5 | 0,000 | 0,000 | 0,000 | 160–167 Hz |
| M1 (padrão masculina) | 0,000 | 0,000 | 0,000 | 124–134 Hz |
| M2 | 0,000 | 0,000 | 0,000 | 86–89 Hz |
| M3 (fala mais rápido) | 0,000 | 0,000 | 0,000 | 98–107 Hz |
| M4 | 0,000 | 0,000 | 0,000 | 113–124 Hz |
| M5 | 0,000 | 0,000 | 0,000 | 87–89 Hz |

As dez vozes foram entendidas sem erro nos três idiomas. M1 e F1 ficaram como padrão por terem tom médio
e ritmo calmo (cerca de 14,5 caracteres por segundo em português).

**Kokoro, mandarim** (fração de caracteres errados):

| Voz | Erro | Tom | Situação |
|---|---|---|---|
| Xiaoxiao | 0,000 | 250 Hz | padrão feminina |
| Xiaobei | 0,026 | 242 Hz | disponível |
| Xiaoyi | 0,013 | 308 Hz | disponível |
| Xiaoni | 0,535 | 235 Hz | **fora da lista**: entendida só pela metade |
| Yunjian | 0,000 | 121 Hz | padrão masculina |
| Yunyang | 0,039 | 114 Hz | disponível |
| Yunxi | 0,013 | 173 Hz | disponível |
| Yunxia | 0,000 | 296 Hz | **fora da lista**: o tom não soa masculino |

O que esta medição **não** diz: se a voz é agradável e se o sotaque do português agrada. Isso é de ouvido.

## 27/12/2026 — o Whisper repetia frases

Com 3 s de silêncio depois da fala (`tail_paddings=300`), o Whisper às vezes não fechava a frase e repetia
o texto (“…no Nordeste. O faturamento da empresa cresceu…”). Com o padrão da biblioteca (10 s) não repetiu
em nenhuma das 60 frases da medição acima. O programa usa o padrão. Custo: cada reconhecimento fica um
pouco mais lento.

## 27/12/2026 — homem ou mulher

O tom da voz sozinho erra nas vozes intermediárias: a voz feminina F5 fica em 160–167 Hz, em cima da linha
de corte (165 Hz). O classificador de sons (CED) acertou essa voz como feminina. Por isso o programa junta
as duas medidas e, na dúvida, mantém a voz que já vinha usando para aquele palestrante.

Conferido só com vozes sintéticas. **Falta medir com vozes reais** de evento.

## 27/12/2026 — conversa de teste (lógica completa)

Entrada: homem em inglês, mulher em português, homem em inglês, mulher em espanhol. Canais: português e inglês.
Reconhecimento, detector de voz e fala de verdade; tradução por dicionário de teste. Resultado: os dois canais
receberam cada fala no idioma certo, na ordem certa, com a voz do gênero certo, sem sobreposição. O original
saiu com 2,5 s de atraso.

O mesmo teste com o tradutor de verdade roda no GitHub a cada build; o resultado fica nas notas do Release.

## 27/12/2026 — prova com cabos virtuais (dispositivos de verdade, no ritmo do relógio)

Máquina de teste (Linux, 2 núcleos ARM) com três cabos virtuais do PulseAudio, que funcionam como as
linhas do VAC: o que se toca num cabo aparece para quem grava dele. Os dispositivos estavam em 44,1 kHz
com 32 canais, então a conversão de taxa nos dois sentidos entrou na prova. A conversa de teste tocou no
cabo A; o programa escutou o cabo A e entregou Português no cabo B e Inglês no cabo C; a prova gravou B e C.

Fala de mentira (um tom por idioma), para medir só o caminho do áudio:

| O que foi medido | Resultado |
|---|---|
| Original no canal do próprio idioma | 2,04 a 2,09 s depois do ao vivo (alvo configurado: 2,0 s) |
| Tradução | começou 0,39 a 0,48 s depois do fim da fala (é a pausa de 0,4 s que fecha a frase) |
| Duração do original entregue | 2,41 s para 2,40 s falados; 1,81 s para 1,80 s |
| Som picotado | nenhum buraco nas gravações |
| Luz do idioma falado | Inglês → Português → Inglês → Espanhol, na ordem certa |
| Erros de dispositivo | nenhum |

O mesmo passou com um cabo só (primeiro a entrada, depois a saída). É essa prova que roda no **Windows** do GitHub a
cada montagem, com o executável final e o cabo virtual VB-CABLE, em WASAPI: passou na 0.1.2 (original 2,10 s depois
do ao vivo para um alvo de 2,0 s; tradução 0,45 a 0,52 s depois do fim da fala; nenhum erro). O VB-CABLE é de outra
marca; com o VAC ainda falta testar.

**Na mesma máquina, com os modelos de verdade, não deu tempo real.** O reconhecimento levou 4,2 s por frase
(2 núcleos), a fila encheu e os canais caíram no plano B: tocar o original com atraso em vez da tradução.
Nenhum erro, nada travou, a ordem das falas foi mantida. Serve de aviso: o programa precisa de uma máquina
em que “ouvir” (rodapé) fique abaixo de mais ou menos 1 s.

## 27/12/2026 — quanto silêncio o Whisper precisa para acertar o idioma

A decisão de idioma usa os primeiros 1,6 s de fala. Medido com 12 trechos (português, inglês e espanhol,
voz masculina e feminina), mudando só o silêncio acrescentado no fim, na máquina de 2 núcleos:

| Silêncio no fim | Acertos | Tempo |
|---|---|---|
| 0,5 s | 5 de 12 | 0,43 s |
| 1 s | 8 de 12 | 0,51 s |
| 2 s | 11 de 12 | 0,68 s |
| 10 s (padrão, em uso) | 12 de 12 | 2,49 s |

Menos silêncio é mais rápido e erra o idioma. Ficou o padrão: errar o idioma manda o original para o canal
errado, que é o pior erro que o programa pode cometer.

## 27/12/2026 — primeira montagem no GitHub (build 1)

Máquinas do GitHub, sem placa de vídeo, com o tradutor de verdade (TranslateGemma no processador):

- Conversa de teste completa: passou. Exemplos: “Today we will talk about the results of the third quarter.”
  → “Hoje, vamos discutir os resultados do terceiro trimestre.”; “Eu vou apresentar os planos para o próximo
  ano.” → “I will be presenting the plans for next year.”
- Tempos por frase nessas máquinas: ouvir 3,3 s, traduzir 10,0 s, falar 1,2 s. Não servem de referência para
  o PC do evento (são máquinas fracas e a tradução rodou com 1 núcleo); servem para mostrar que sem placa de
  vídeo a tradução é o gargalo.
- Executável do Windows: autoteste passou (bibliotecas, download dos modelos, tradução, voz, reconhecimento,
  fluxo completo) e a tela abriu.

## 27/12/2026 — ajustes depois da revisão

- A voz da tradução só acelera quando o canal está de fato atrasado (fila na frente). Antes, toda frase longa
  saía até 30% mais rápida, mesmo sem atraso nenhum.
- Entre o fim de um original e a voz da tradução entra um respiro de 0,3 s.
- Depois de mais de 1 s de silêncio, a luz do idioma falado apaga até a nova decisão, em vez de mostrar por
  2 s o idioma de quem falou antes.
- Se o original de um trecho já tocou num canal e a tradução emendada falha, o canal não repete o original.

## 27/12/2026 — sotaque: Brasil ou Portugal?

O modelo de voz só diz “Portuguese”, sem dizer de onde. Então o sotaque foi medido no som, comparando cada voz
com ela mesma falando inglês (que tem os dois sons de referência):

- **“ti” e “te”** (tia, tipo, noite, leite): no Brasil viram “tch”; em Portugal são “t” seco. **As dez vozes fazem
  “tch”**: 45 a 67 ms de chiado antes da vogal, contra 10 a 27 ms do “t” seco do espanhol na mesma voz.
- **“s” no fim da palavra** (três, depois, amigos): no Brasil é “s” (como em *kiss*); em Portugal, e também no
  Rio, é “x” (como em *fish*). Aqui as vozes são bem diferentes entre si:

| Voz | “s” final do lado do “s” | “s” no meio (gosto, lista) | Situação em português |
|---|---|---|---|
| M4 | 100% | 61% | **padrão masculina** |
| M3 | 88% | 78% | boa opção, fala mais rápido |
| M5 | 75% | 83% | boa opção, voz mais grave |
| M1 | 25% | 72% | era o padrão até a 0.1.1 |
| F3 | 96% | 83% | **padrão feminina** |
| F1 | não repetido (na 1ª rodada, quase sempre “x”) | 39% | era o padrão até a 0.1.1 |

F5 e F4 também ficaram do lado do “s” na primeira rodada; F2 e M2, do lado do “x”. São 18 a 24 falas por célula,
medidas por programa. **Quem decide se o sotaque agrada é o ouvido.**

## 27/12/2026 — números na voz

A voz lê bem palavras e tropeça em algarismos. Antes e depois de escrever por extenso, ouvido pelo Whisper:

| Texto | Antes | Depois |
|---|---|---|
| R$ 250,00 e temos 1.500 lugares | “2,5 mil e 5 mil e temos 1 e 5 mil lugares” | “R$ 250 e temos 1.500 lugares” |
| 12,5% no 3º trimestre (voz F1) | “12 ossos a Sins of Sins Nutri do trimestre” | “12,5% no terceiro trimestre” |
| $1,500 in sales | “won $500 in sales” | “$1,500 in sales” |

## 27/12/2026 — bafinho (original por baixo da tradução)

Medido no som que sai do canal, com um tom por idioma:

| O que foi medido | Resultado |
|---|---|
| Volume pedido de −12, −18 e −30 dB | saiu −12,0, −18,0 e −30,0 dB |
| Fala no idioma do próprio canal | idêntica com e sem bafinho |
| Canal atrasado (tradução longa na frente) | a frase seguinte sai uma vez só; até a 0.1.3 ela era ouvida baixinho e depois de novo em volume normal |
| Ligar, desligar, mudar volume e MUDO no ar | sem degrau no som; o bafinho entra e sai em 0,15 s |

Com as vozes de verdade, homem falando inglês por baixo do português: o Whisper entendeu todas as palavras da
tradução sem bafinho, com −18 dB e com −12 dB. Não foi testado com som de sala de verdade (eco, palmas, música).

## 27/12/2026 — som sem picotar, saída do original e ouvir no PC

**Folga das saídas no Windows.** Um tom contínuo tocado pelo programa num cabo (VB-CABLE), gravado por outro processo, com o
computador livre e depois no limite (seis tarefas pesadas em quatro núcleos):

| Folga pedida | Folga real | Maior demora do programa | Buracos no som |
|---|---|---|---|
| padrão do Windows (usado até a 0.1.4) | 22 ms | 54 ms | 55 ms |
| 0,04 s | 50 ms | 41 ms | nenhum |
| 0,08 s | 90 ms | 46 ms | nenhum |
| 0,12 s | 130 ms | 35 ms | nenhum |

Desde a 0.1.5 os canais de idioma usam 0,25 s (eles já andam segundos atrás) e a saída do original e o fone, 0,08 s.

**O som na frente.** Só a folga não bastou com o computador no limite (três outros programas ocupando todos os núcleos). O
programa passou a pedir ao Windows um degrau a mais de prioridade para o som e a tela. O trabalho pesado fica atrás, para não
tomar o processador do vMix: os núcleos que reconhecem e geram voz no degrau comum, e a tradução, quando roda no
processador, um degrau abaixo.

| Com o computador no limite | Sem prioridade | Com prioridade |
|---|---|---|
| Saída do original, 8 s de tom | 295 ms de buracos | nenhum buraco |
| Ouvir no PC, 8 s de tom | 580 ms de buracos | nenhum buraco |
| Canal Português, conversa de teste | reprovado (frases fora da hora) | aprovado |

**Passagem do original de um cabo para outro.** As duas placas nunca andam no mesmo relógio; o programa ajusta a velocidade
em milésimos para o atraso não crescer. Simulado com relógios até 0,03% diferentes por 4 minutos: nenhum buraco, nenhum
estalo, resposta plana até 20 kHz, atraso parado em 60 ms (±3 ms), esquerda e direita separadas.

Com três dispositivos de áudio virtuais no Linux: 12 s de tom passaram inteiros do cabo A para o B, ligando e desligando a
tradução no meio, sem nenhum buraco e no mesmo volume. Do cabo A ao B: 95 a 137 ms.

**Falta medir** no Windows com VAC o atraso total da passagem do original, que deve ficar perto de 0,2 s.

## 28/12/2026 — memória do computador

O robô reprovou o programa no Windows limpo do GitHub: a saída do original tinha buracos de até 3 segundos durante a
conversa. Um segundo programa, que só olhava o relógio, parou junto, por até 5 segundos: não era o TF Traduz, era o
computador inteiro. A máquina tem 8 GB, sobravam 0,2 GB, e o Windows usava o disco no lugar da memória. O maior gastador era
o tradutor, por dois motivos:

- ele guardava na memória cada pedido já traduzido, até 8 GB, sem nenhum uso para nós;
- no processador, o modelo ficava na memória duas vezes.

| Tradutor no processador, frases diferentes | Antes | Agora |
|---|---|---|
| Ao ligar | 5,4 GB | 3,3 GB |
| Depois de 64 traduções | 5,8 GB, subindo 6 MB por tradução | 3,3 GB, parado |
| Tempo por frase | 4,0 s | 4,0 s |

O primeiro defeito valia também para a placa de vídeo. Um evento com três idiomas de saída faz umas 25 traduções por minuto:
seriam uns 8 GB em uma hora.

| Mesmo robô, mesma máquina de 8 GB e 2 núcleos | Antes | Agora |
|---|---|---|
| Menor sobra de memória | 0,2 GB | 0,8 a 1,1 GB |
| Pior parada do programa durante a conversa | 0,8 a 3,3 s | 0,16 s |
| Saída do original: trechos de 0,2 s intactos | 18 a 33 de 47 | 40 de 43 a 45 de 47 |

O resto do programa (reconhecimento, vozes e tela) usa uns 2 GB.

## 28/12/2026 — conversa sem pausa: por que os canais oscilavam

Teste do Tiago com a 0.1.6 no notebook dele (RTX 4070 Laptop, 24 linhas de processador, 64 GB), com vMix, VAC, um podcast e
quatro canais. Dos dois logs que ele mandou, 26 minutos e 470 traduções:

| Etapa | Onde rodava | Tempo por frase |
|---|---|---|
| Traduzir | placa de vídeo | mediana 0,56 s, 90% até 1,2 s, máximo 2,0 s |
| Ouvir | processador | 2,6 a 5,4 s |
| Falar | processador, um idioma por vez | 4,6 a 5,6 s, contando a espera |

Uma frase nova chegava a cada 3,4 s: ouvir e falar não davam conta, a fila crescia, a tradução passava de 12 s e o canal desistia
e tocava o original. Os testes de antes não pegaram porque tinham pausas grandes entre as frases e só dois idiomas.

**Ouvir na placa de vídeo.** O `tf-ouvido` (whisper.cpp 1.9.6, modelo turbo q5_0) contra o reconhecimento de antes (sherpa-onnx,
turbo int8), nas mesmas gravações reais do FLEURS, 8 por idioma:

| | Português | Espanhol | Mandarim |
|---|---|---|---|
| Antes, palavras erradas (mandarim: caracteres) | 7,7% | 4,8% | 18,6% |
| Agora | 8,2% | 4,2% | 4,7% |

No processador ele é bem mais lento que o de antes (14 s contra 4,5 s por frase na máquina do GitHub), por isso o de antes fica
para quem não tem placa. **O tempo dele na placa ainda não foi medido**: nenhuma máquina de teste tem uma.

**Idioma em trechos curtos** (24 a 48 gravações por idioma, pedaços sorteados, escolha entre português, inglês, espanhol e
mandarim):

| Tamanho do pedaço | Português | Inglês | Espanhol | Mandarim |
|---|---|---|---|---|
| 1,0 s | 21 de 24 | 48 de 48 | 45 de 48 | 46 de 48 |
| 1,5 s | 21 de 24 | 48 de 48 | 48 de 48 | 46 de 48 |
| 2,0 s | 24 de 24 | 48 de 48 | 48 de 48 | 47 de 48 |
| 3,0 s | 22 de 24 | 49 de 49 | 47 de 47 | 46 de 46 |

Os erros do português têm motivo: nomes em inglês no meio da frase (“...da Sporting Shooters Association of Australia” sai com
99% de “certeza” de inglês). Cada palpite passou a contar como uma prova, somada às anteriores, e pesa também se é a mesma pessoa
falando. Na dúvida, o trecho é escrito nos dois idiomas. Com as mesmas gravações: os cinco trechos de português com nomes em
inglês ficaram em português, e quando outra pessoa passou a falar outro idioma a troca foi na primeira frase em 7 de 7.

O programa também lembra em que idioma cada pessoa falou por último: sem isso, um “Thank you.” de 1 segundo, depois de uma
pergunta em português, era tomado por português. Em 600 conversas montadas com palpites e assinaturas de vozes reais, cheias de
respostas de 1 segundo:

| | Frases no idioma errado | Erro na primeira frase depois de trocar de idioma |
|---|---|---|
| Sem lembrar das pessoas | 6,2% | 30 a 34% |
| **Lembrando** | **1,4%** | **3 a 4%** (12% se o apresentador fala os dois idiomas) |

**Homem ou mulher.** Com 60 gravações de homens brasileiros, o detector da 0.1.6 tomou 21 por mulher: ele se guiava pelo tom, e
esses homens falam em 157 Hz de mediana, contra 110 a 135 Hz em inglês, espanhol, mandarim e coreano. O novo junta o classificador
de sons e a assinatura da voz (CAM++), com pesos aprendidos em 1.230 gravações de 13 idiomas e em 63 vozes geradas por computador. Deixando de fora do aprendizado o
idioma testado: 98% dos homens brasileiros certos, 96% na média dos idiomas. Quando o placar é forte (4 ou mais, que é o caso de
dois terços dos trechos) acerta 99%. Em 30 conversas montadas com vozes reais, 598 trechos: nenhuma voz errada e nenhuma troca no
meio da mesma pessoa. As vozes dessas conversas são das mesmas gravações do aprendizado: em evento pode ser um pouco pior.

**Tamanho das frases e atraso** (simulação com fala corrida, tempos de uma placa como a dele):

| Trecho fecha em | Trecho típico | Atraso da tradução, mediano e 90% |
|---|---|---|
| até 6 s | 4,0 s | 6,7 e 7,7 s |
| **até 5 s** | **3,7 s** | **5,7 e 6,7 s** |
| até 4,2 s | 2,8 s | 4,9 e 5,7 s |

Ficou o do meio: trechos menores atrasam menos, mas quebram mais as frases. A voz acelera até 35%; mudando aos poucos em vez de
de uma vez, o atraso é o mesmo e a variação entre uma frase e a seguinte cai de 0,19 para 0,04.

**A mesma conversa com os modelos de verdade** (montagem 15): podcast de 64 s sem pausa, com três pessoas e resposta de 1 segundo
em inglês, português, inglês, espanhol e chinês ao mesmo tempo. O relógio anda mais devagar, para uma máquina sem placa passar pelo
aperto de uma com placa (uns 2 s para conferir o idioma, ouvir, traduzir para todos e falar).

| Canal | Atraso mediano | Pior | Frases puladas | Original de outro idioma |
|---|---|---|---|---|
| Português | 3,6 s | 4,2 s | 0 | nada |
| Inglês | 3,9 s | 7,6 s | 0 | nada |
| Espanhol | 4,8 s | 6,6 s | 0 | nada |
| Chinês | 4,8 s | 6,3 s | 0 | nada |

**Tradução em pedaços.** Com o começo da frase à vista, o tradutor acerta mais o sujeito (“They couldn't hear”, e não “I couldn't
hear”, para “mas quem estava em casa / não ouvia nada”), mas às vezes engole o pedaço novo. Quando isso acontece, o pedaço é
traduzido sozinho.

## 30/12/2026 — a palavra partida pelo corte

Quem fala 5 segundos sem respirar é cortado à força, e o corte pode cair no meio de uma palavra. O reconhecimento não deixa palavra
pela metade: completa com outra. Apareceu na conversa de teste da montagem 16 (“passou de cinquenta mil aces|ssos” foi traduzido
como “entre 50 e 100 mil” nos três idiomas).

Medido com as 96 gravações reais do FLEURS (24 por idioma), só nas que tiveram corte à força, contra o texto oficial, com o Whisper
turbo no processador. “Agora” é a emenda: o trecho é ouvido também com até 0,9 s depois do corte, a palavra que muda sai do fim, e o
trecho seguinte é ouvido desde 0,6 s antes do corte.

| | Cortes à força | Palavras erradas antes | Agora |
|---|---|---|---|
| Português | 9 | 16 de 210 (7,6%) | 9 (4,3%) |
| Espanhol | 18 | 36 de 403 (8,9%) | 17 (4,2%) |
| Inglês | 12 | 20 de 233 (8,6%) | 16 (6,9%) |
| Mandarim (caracteres) | 7 | 53 de 268 (19,8%) | 51 (19,0%) |

Em 17 dos 46 cortes o texto mudou. Exemplos: “através do **mecanismo**” → “do método científico”; “secuestró **a la ciudad**” →
“secuestró un autobús”; “su función no **está en la estructura**” → “su función no estaba relacionada con el vuelo”. Fechar numa
micro pausa (0,10 a 0,20 s, com o trecho já comprido) quase não parte palavra: ouvir de novo ali mudou 1 em 17.

Custa uma escuta a mais só nesses trechos (na placa, uma fração de segundo). No processador, em que uma escuta leva segundos, a emenda
fica desligada: atrasaria tudo.

**A luz do idioma falado** piscava no palpite (o idioma que a pessoa falava antes) por 0,7 s. A prova com cabos do Linux tinha acusado
na montagem 14, mas estava como “continue mesmo com erro”. Agora ela reprova a montagem.

**O ritmo da câmera lenta** era medido com a máquina parada. Com tudo rodando junto, a tradução no processador fica até 4 vezes mais
lenta, e a prova apertava mais do que um computador de evento apertaria (1 a 3 frases puladas na montagem 16). A 0.2.2 passou a medir
com tudo rodando junto, e isso foi erro: no servidor de montagem, com dois núcleos, a medida deu 93 s por tradução, o ritmo caiu para
0,013 e a prova não terminou em 45 minutos (montagem 17). A 0.3.0 voltou a medir uma coisa de cada vez, com margem de 2,5 vezes.

## 30/12/2026 — fidelidade em fala corrida: português, inglês e espanhol nos seis sentidos

Teste do Tiago com uma palestra em inglês: a tradução para o português saiu ruim, e em certos momentos parava e voltava. Sem o
registro desse teste, as duas coisas foram reproduzidas aqui.

### A tradução parava e voltava

Palestra simulada de 5 minutos, sem pausa, com os tempos do notebook dele tirados do registro de 28/12 (tradução: mediana 0,56 s,
pior caso 2,0 s). A tradução falada em português é mais comprida que a fala em inglês; quanto mais comprida, mais a voz precisa
correr, e quando o atraso passa de 9 s a frase é pulada: é o buraco que se ouve.

| Tradução falada, em relação à fala | Frases puladas (de 66) | Velocidade média da voz |
|---|---|---|
| igual | 0 | 1,12 |
| 25% mais comprida | 0 | 1,28 |
| 45% mais comprida | 7 | 1,34 (o teto era 1,35) |

Achado junto: a medida da voz de quem fala (homem ou mulher) podia segurar o reconhecimento por até 10 s quando demorava. Agora
espera 0,5 s e, sem resposta, fica com a voz de quem já falava.

Até onde a voz pode correr, medido com as vozes de português (homem e mulher), 12 frases, o Whisper contando as palavras erradas:

| Velocidade pedida | 1,0 | 1,2 | 1,35 | 1,45 | 1,55 | 1,7 |
|---|---|---|---|---|---|---|
| Palavras erradas | 6,3% | 5,9% | 6,8% | 8,1% | 8,1% | 7,2% |
| Letras por segundo | 14,6 | 17,6 | 19,4 | 20,4 | 21,2 | 21,2 |

A voz não passa de 1,45 de verdade, e segue inteligível: o teto subiu de 1,35 para 1,5, e as pausas dentro da fala apressada são
encurtadas para 0,09 s.

### A tradução saía ruim

80 gravações do FLEURS por idioma de origem (gente lendo notícias, 8 a 45 palavras), passadas pelo detector de fala e pelo
reconhecimento do programa, e traduzidas com o tradutor do programa (TranslateGemma 4B) no processador. A nota é o COMET-22 contra a
tradução profissional do próprio FLEURS (0 a 100; 1 ponto já se percebe). Em 8 de cada 10 gravações a fala chega ao tradutor em mais
de um pedaço. Repetindo a mesma medição, a média muda até 0,2 ponto: diferença menor que isso não quer dizer nada.

| Sentido | 0.2.2: cada pedaço sozinho | Frase em construção | E ouvida de novo inteira (0.3.0) | Esperando a frase acabar | Fala ouvida toda de uma vez | Texto perfeito |
|---|---|---|---|---|---|---|
| Inglês → português | 83,26 | 85,31 | **86,04** | 85,38 | 88,83 | 89,67 |
| Inglês → espanhol | 80,47 | 83,06 | **84,18** | 83,01 | 86,96 | 87,81 |
| Português → inglês | 81,91 | 83,97 | **84,69** | 83,72 | 87,72 | 89,53 |
| Português → espanhol | 79,27 | 82,32 | **83,48** | 81,80 | 86,87 | 88,08 |
| Espanhol → inglês | 79,81 | 82,99 | **83,82** | 83,55 | 86,30 | 87,16 |
| Espanhol → português | 80,81 | 83,43 | **84,67** | 83,51 | 87,39 | 88,19 |

Na média dos seis sentidos: 80,9 na 0.2.2, 83,5 com a frase em construção e 84,5 ouvindo de novo; 87,3 é o teto de quem não
traduz ao vivo.

O que é cada coluna:

- **0.2.2**: cada pedaço (2 a 5 s) traduzido sozinho e dito na hora.
- **Frase em construção**: o método dos sistemas mais bem colocados na prova de tradução simultânea do IWSLT 2026. A cada pedaço a
  frase inteira até ali é traduzida de novo, obrigada a começar pelo que o público já ouviu, e só é dito o que não muda quando as
  duas últimas palavras ouvidas são tiradas. O fim espera o próximo pedaço, ou 0,7 s de silêncio (acontece em cerca de 4 de cada 10
  pedaços). Tirar três palavras em vez de duas deu 0,2 ponto: ficou em duas.
- **E ouvida de novo inteira**: além disso, a cada pedaço o reconhecimento ouve de novo a frase desde o começo, e a tradução sai
  desse texto. É a 0.3.0.
- **Esperando a frase acabar**: o que se teria sem ouvir de novo, esperando cada pedaço que termina em ponto. Atrasa mais.
- **Fala ouvida toda de uma vez**: a gravação inteira ouvida e traduzida de uma vez só. É o teto de quem não traduz ao vivo.
- **Texto perfeito**: o texto oficial da gravação, traduzido inteiro. O que sobra daí até 100 é do tradutor.

Ouvir de novo passou por quatro medições antes de valer a pena. Na primeira deu empate com a frase em construção (+0,2 na média,
pior em três sentidos), e os exemplos mostraram por quê. Com os quatro consertos abaixo ficou melhor nos seis sentidos, de 0,7 a
1,2 ponto:

1. O reconhecimento põe ponto final em quase todo pedaço que termina numa pausa. O programa tomava isso por fim de frase, e o
   resto era traduzido solto (“antes de o show começar.” → “before the show began.”). Agora, numa pausa de 0,25 a 0,7 s depois de
   um ponto, os dois pedaços são ouvidos juntos: se o ponto some, é uma frase só. Passou a valer em 9 de cada 10 pedaços de
   continuação (eram 7 a 8).
2. Com um ponto final já dito, o tradutor, obrigado a continuar depois dele, dava a frase por encerrada. Agora ele segue do que
   foi dito sem o ponto, e põe o ponto de volta se a frase tinha acabado mesmo.
3. Um pedaço que sozinho parecia fechar a oração era dito inteiro, mesmo quando a frase ouvida junta terminava pela metade (“…
   patient in understanding the”). O fim inventado pelo tradutor escapava. Agora os dois textos têm de fechar a oração.
4. Depois de um primeiro pedaço curto demais para medir, o seguinte saía inteiro, sem ser medido. Agora é medido também.

Exemplos da medição final (espanhol e inglês de verdade, como o reconhecimento entregou):

| Pedaços ouvidos | 0.2.2 | 0.3.0 |
|---|---|---|
| Los accidentes de avión son los accidentes · Son habituales en Irán que... · tienen una flota antigua que · no recibe buen mantenimiento · ya sea para operaciones civiles o militares. | Aircraft accidents are the most common type of accident. They are frequently reported in Iran, where... the country has an aging fleet of aircraft. it doesn't receive proper maintenance whether for civilian or military operations. | Plane crashes are common in Iran, which has an aging fleet that receives inadequate maintenance, whether for civilian or military operations. |
| Many common formats EPS family of formats for example · are equal to or closely approximate this · aspect ratio. | Vários formatos comuns, como os arquivos EPS da família EPS, por exemplo. são equivalentes ou muito próximos a este. proporção da imagem. | Muitos formatos comuns, como a família de formatos EPS, são equivalentes ou muito próximos a essa proporção. |
| Major can cuisine like that of similar zones in Mediterranean is · based on bread, vegetables, and meat, specifically pork, and uses olive oil throughout. | A culinária local, semelhante à de outras regiões do Mediterrâneo, inclui pratos como... Baseado em pão, vegetais e carne, especificamente porco, e utiliza azeite de oliva em todas as etapas. | A culinária típica, como a de regiões semelhantes no Mediterrâneo, é baseada em pão, vegetais e carne, especialmente porco, e utiliza azeite de oliva em todas as preparações. |

O que continua errado, e não tem conserto sem esperar mais: quando o primeiro pedaço é mal ouvido e já foi dito (“Since students
are often the most critical audience.” dito como frase fechada; “Javanese” ouvido como “Japanese”), a continuação sai certa, mas o
começo já foi. É a diferença que sobra até a coluna “fala ouvida toda de uma vez”.

**Custo.** Uma escuta a mais por pedaço que continua uma frase, na placa de vídeo. Só é feita quando a escuta do pedaço levou
menos de 0,7 s e não há outra na fila; se uma escuta inteira passar de 1 s, as 20 seguintes ficam sem. No processador fica
desligada. **Não foi medido numa placa de vídeo de verdade**: o registro do programa anota quantas vezes ouviu de novo e quanto
levou, a cada minuto.

**Atraso.** Na conversa de teste sem pausa, em câmera lenta, com tudo de verdade (montagem de ensaio de 30/12): nenhuma frase
pulada nos quatro canais, atraso mediano de 3,6 a 5,2 s e máximo de 6,6 s. Antes de ouvir de novo: 3,8 a 4,2 s, máximo de 6,8 s.

### O tradutor

O mesmo texto perfeito, frase inteira, em quatro tradutores (COMET-22; 80 frases por origem, 30 no de 12B):

| Sentido | TranslateGemma 4B (o do programa, 2,5 GB) | Hy-MT2 7B (4,6 GB) | Hy-MT2 1.8B (1,1 GB) | TranslateGemma 12B (7,3 GB) |
|---|---|---|---|---|
| Inglês → português | 90,49 | 91,01 | 90,57 | 89,12 |
| Inglês → espanhol | 87,97 | 88,43 | 87,91 | 87,26 |
| Português → inglês | 89,29 | 90,21 | 89,71 | 89,10 |
| Português → espanhol | 87,69 | 88,41 | 87,60 | 87,63 |
| Espanhol → inglês | 87,18 | 88,01 | 87,38 | 87,06 |
| Espanhol → português | 88,38 | 89,42 | 89,21 | 88,86 |

O Hy-MT2 7B (Tencent, maio de 2026) ganha de 0,5 a 1,0 ponto nos seis sentidos e ocupa quase o dobro da placa de vídeo. O de
12B, medido em só 30 dessas frases, ficou na mesma faixa: não há salto que pague o triplo de memória. O tradutor fica: o ponto
fraco não era ele.

## 30/12/2026 — a tela nova (a esteira) e o que ela gasta

Cada faixa desenha a fala passando: um risco a cada 50 ms, guardados numa imagem; entre um risco e outro a imagem só desliza
(30 vezes por segundo). Medido no computador de desenvolvimento, que é lento (ARM, 2 núcleos), com a esteira cheia e 900 px de
largura: 0,9 ms para desenhar um risco novo e 0,08 ms para deslizar. Com o Original e três idiomas falando sem parar, dá perto
de 7% de um núcleo ali. Com silêncio na janela inteira, nada é desenhado (o teste `test_esteira.py` conta os pedidos de
desenho). **Não foi medido no Windows**: o esperado, num processador de notebook atual, é ficar em torno de 2% de um núcleo.

## Falta medir

- O reconhecimento na placa de vídeo: tempo por frase e memória da placa junto com o tradutor. O log do programa agora anota os
  tempos de cada trecho.
- O atraso da passagem do original no Windows com VAC.
- Vozes reais de evento, com sala e microfone de verdade, na escolha do idioma e de homem ou mulher.
