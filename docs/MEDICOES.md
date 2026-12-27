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

## Falta medir

- Tempo de ouvir, traduzir e falar no PC do evento (o rodapé do programa mostra esses três tempos).
- Atraso real de ponta a ponta com VAC e vMix.
- Uso de placa de vídeo e de processador com o vMix rodando junto.
