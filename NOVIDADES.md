# Novidades

## 0.3.0

Feita a partir do teste com a palestra em inglês: a tradução para o português saía ruim e, em certos momentos, parava e voltava.

- **A tradução acompanha a frase.** Antes, cada pedaço de fala (2 a 5 segundos) era traduzido sozinho e dito na hora. Se a pessoa
  ainda não tinha terminado, o tradutor inventava um fim, e o pedaço seguinte começava outra frase. Agora, a cada pedaço, a frase
  inteira até ali é traduzida de novo, continuando do que o público já ouviu, e só é dito o que não vai mais mudar. O fim espera o
  próximo pedaço, ou 0,7 segundo de silêncio.
- **A frase é ouvida de novo inteira.** O reconhecimento erra mais nas pontas de cada pedaço, porque falta a ele o que veio antes.
  Quando o pedaço continua uma frase, ela é ouvida de novo do começo até ali, e a tradução sai desse texto. É também assim que o
  programa sabe se uma respirada era fim de frase ou não. Usa mais a placa de vídeo; se o computador não der conta, ele mesmo
  desliga isso.

  Medido com 80 gravações de gente de verdade por idioma, com nota de 0 a 100 contra tradução profissional:

  | Sentido | 0.2.2 | 0.3.0 | Ganho |
  |---|---|---|---|
  | Inglês → português | 83,3 | **86,0** | +2,7 |
  | Inglês → espanhol | 80,5 | **84,2** | +3,7 |
  | Português → inglês | 81,9 | **84,7** | +2,8 |
  | Português → espanhol | 79,3 | **83,5** | +4,2 |
  | Espanhol → inglês | 79,8 | **83,8** | +4,0 |
  | Espanhol → português | 80,8 | **84,7** | +3,9 |

  Exemplo de espanhol para inglês. Antes: “Aircraft accidents are the most common type of accident. They are frequently reported
  in Iran, where... the country has an aging fleet of aircraft. it doesn't receive proper maintenance”. Agora: “Plane crashes are
  common in Iran, which has an aging fleet that receives inadequate maintenance”.
- **A tradução não para mais no meio.** A voz podia correr até 1,35 vez; com tradução mais comprida que a fala (o português é
  mais comprido que o inglês) ela não alcançava quem fala sem parar, e frases eram puladas. Agora corre até 1,5 e encurta as
  pausas dela mesma. Uma espera escondida, de até 10 segundos, na medida de voz de homem ou de mulher, caiu para meio segundo.
- **Tradutor que falha 4 vezes seguidas é ligado de novo sozinho.**
- **Tela nova.** Cada voz é uma faixa de luz na mesma régua de tempo: o Original em cima e cada idioma embaixo, na sua cor.
  Dá para ver a fala entrar e, segundos depois, sair traduzida. No ao vivo ficam só os botões do ao vivo (Ouvir, Mudo, Forçar
  original); cabo, canais, volume e bafinho vão para a gaveta **Ajustar** de cada faixa, que já vem aberta quando falta escolher
  o cabo. A letra vai junto com o programa, e a tela fica igual em qualquer Windows. Com silêncio, ela não redesenha nada.
- **O registro conta o que houve.** Cada trecho fica anotado com o que foi ouvido e o que foi dito, e a cada minuto sai uma linha
  com os tempos, as frases puladas e como estava a memória da placa de vídeo. O botão “logs” fica no rodapé.
- Corrigido um erro da 0.2.2 na prova automática de conversa, que impediu aquela versão de sair como oficial.

**Ainda não foi medido numa placa de vídeo de verdade:** as notas acima saíram do processador, sem relógio. Num evento, o que
mostra se o computador acompanha são as “frases puladas” e o “atraso” de cada canal, e a linha de resumo do registro.

## 0.2.2

- **Corrigido:** quando alguém falava mais de 5 segundos sem respirar, o programa cortava a fala à força, às vezes no meio de uma
  palavra, e podia entender outra no lugar: “cinquenta mil **aces**sos” virou “50 mil **a 100**”. Agora ele ouve um pouco além do
  corte, tira a palavra partida e a entrega inteira no trecho seguinte. Em gravações de gente de verdade com esse corte, as
  palavras erradas caíram 44% em português, 53% em espanhol e 20% em inglês. Vale para quem ouve na placa de vídeo.
- Se houver uma pausa curtinha perto do limite, o corte é nela, e a frase não fica quebrada.

## 0.2.1

- **Corrigido:** a luz “Este idioma está sendo falado” podia acender por menos de um segundo no idioma errado, quando a mesma
  pessoa falava um idioma e voltava em outro. Agora ela só muda com o que o programa ouviu e não deixou dúvida. O som dos canais
  já saía certo.
- Traz tudo o que a 0.2.0 tem.

## 0.2.0

Feita a partir do teste com vMix, VAC e um podcast de 26 minutos em quatro idiomas, em que os canais voltavam sozinhos para o
original e o atraso passava de 20 segundos.

- **Canal que traduz não volta mais para o original sozinho.** Só o botão FORÇAR ORIGINAL faz isso. Se uma tradução falhar ou
  atrasar demais, aquela frase é pulada e o canal segue na tradução. O cartão conta as frases puladas.
- **Ouvir a fala agora também é na placa de vídeo**, junto com a tradução. Era a parte mais lenta: no processador levava de 2 a 5
  segundos por frase.
- **Cada idioma tem a sua fila.** Tradução e voz de um não esperam mais pelas dos outros, e as vozes falam ao mesmo tempo.
- **Frases mais curtas.** Quem fala sem parar é traduzido a cada 2 a 5 segundos, em vez de até 12. O tradutor recebe o começo da
  frase junto, para continuar de onde parou.
- **O idioma não troca por engano.** Um palpite errado, ou uma frase em português cheia de nomes em inglês, não derruba mais os
  canais. Quando outra pessoa fala outro idioma, a troca continua na hora. Ele lembra em que idioma cada pessoa fala, então uma
  resposta curta como “Thank you” também vai para o canal certo.
- **Voz de homem e de mulher.** O programa agora reconhece quem está falando, e a voz da tradução não muda no meio da fala da
  mesma pessoa. O detector antigo tomava 1 em cada 3 homens brasileiros por mulher.
- **O canal de quem está falando é o original inteiro**, com as pausas, as risadas e a música. Antes ele ficava mudo entre uma
  frase e outra.
- **A voz da tradução acelera aos poucos**, e só o necessário para alcançar quem fala.
- **O atraso do cartão** é o que o público ouve: da primeira palavra falada à primeira palavra traduzida.
- Se o tradutor ou o reconhecimento cair no meio do evento, o programa liga de novo sozinho.
- O rodapé mostra onde o programa ouve e traduz: placa de vídeo ou processador.

## 0.1.6

- **Atualização pequena.** Quem já tem a 0.1.5 instalada baixa só o `TF-Traduz-Atualizacao.exe`, em vez dos 4 GB. Ela troca o programa e mantém os modelos e os seus ajustes.
- **Corrigido:** o ▶ Ouvir da janela do lápis, que toca uma amostra da voz, agora sai só no fone do PC. Antes ele ia para a saída do canal, que pode estar no ar.
- **Corrigido:** uma saída escolhida enquanto as vozes ainda carregavam ficava com a prioridade errada e podia picotar com o computador cheio.
- **Windows 11:** o programa não perde velocidade quando a janela fica atrás do vMix ou minimizada.

## 0.1.5

- **Instalador completo.** Reconhecimento, tradutor, vozes (com o chinês) e o motor da placa NVIDIA já vêm dentro. Nada é baixado depois e funciona sem internet.
- **O Original chega sem clicar em INICIAR.** O programa escuta a entrada escolhida desde que abre: o medidor do ORIGINAL e o "Recebendo o Original" de cada idioma já se mexem. O INICIAR só liga a tradução.
- **Saída no ORIGINAL.** O original pode ser roteado para outro cabo ou interface, com volume e MUDO. Passa direto, em estéreo, desde que o programa abre: ligar e desligar a tradução não interrompe.
- **🎧 OUVIR no PC.** Um botão em cada cartão para escutar aquele canal só no fone ou na caixa do PC. Não muda nada no que sai para os cabos e funciona até com o canal no MUDO.
- **Se o cabo estiver calado**, o cartão do ORIGINAL diz o que conferir no vMix. E se uma saída for o mesmo cabo da entrada, o programa não deixa: o som voltaria em círculo.
- **INICIAR entra no ar na hora.** O tradutor e as vozes se preparam sozinhos enquanto você escolhe os cabos.
- **Corrigido:** a janela de download dava erro e travava o programa.
- **Corrigido:** o tradutor ia enchendo a memória do computador a cada frase, até 8 GB. Num evento longo isso podia travar tudo. Agora o consumo fica parado do começo ao fim, e o rodapé avisa se a memória do computador estiver acabando.
- **Corrigido:** com o computador muito ocupado, o som das saídas podia picotar. Agora há folga, e o som passa na frente do trabalho pesado.
- **Testar com arquivo** agora aceita vídeo (MP4, MOV, MKV), como as gravações do vMix.
- Ajustes: opção de começar a traduzir sozinho ao abrir o programa.
- Abrir o programa duas vezes não abre dois, e fechar no ar pergunta antes.

## 0.1.4

- Bafinho: o original baixinho por baixo da tradução, com liga/desliga e volume em cada idioma.
