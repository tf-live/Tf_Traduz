# TF Traduz 0.3.0 — conversa de teste

- sistema: Linux-7.0.0-1024-azure-x86_64-with-glibc2.43 · Python 3.12.16
- canais: pt, en · idiomas extras na entrada: —
- relógio: virtual (processamento conta como instantâneo)

- tradutor: CPU (subiu em 7.4 s) · 1324 ms por frase curta · Tradução no processador (escolhido nos Ajustes).

## Português do Brasil — OK

- 8 de 8 frases com palavras do Brasil (assistindo, celular, ônibus, trem, arquivo, tela, equipe, trabalhando, café da manhã, banheiro, mouse, registr, usuário, sorvete, calçada, comendo, metrô, te lig); formas de Portugal: 0

- ✓ “I am watching the game on my cell phone.” → “Estou assistindo ao jogo no meu celular.”
- ✓ “The bus leaves from the train station at seven.” → “O ônibus sai da estação de trem às sete horas.”
- ✓ “Please save the file and turn off the screen.” → “Por favor, salve o arquivo e desligue a tela.”
- ✓ “Our team is working on this project right now.” → “Nossa equipe está trabalhando neste projeto no momento.”
- ✓ “We had breakfast and then went to the bathroom.” → “Tomamos o café da manhã e depois fomos ao banheiro.”
- ✓ “Use the mouse to register your user name.” → “Utilize o mouse para registrar seu nome de usuário.”
- ✓ “The kids are eating ice cream on the sidewalk.” → “As crianças estão comendo sorvete na calçada.”
- ✓ “I am going to take the subway and call you later.” → “Vou pegar o metrô e te ligo mais tarde.”

- Para comparar, as mesmas frases pedidas como português de Portugal (pt-PT), que o programa NÃO usa:
- · “I am watching the game on my cell phone.” → “Estou assistindo ao jogo no meu telemóvel.”
- · “The bus leaves from the train station at seven.” → “O autocarro sai da estação de comboios às sete da manhã.”
- · “Please save the file and turn off the screen.” → “Por favor, salve o arquivo e desligue a tela.”
- · “Our team is working on this project right now.” → “Nossa equipe está trabalhando neste projeto no momento.”
- · “We had breakfast and then went to the bathroom.” → “Tomámos o pequeno-almoço e depois fomos ao banheiro.”

## Entrada (Original)

-   1.0–  5.6 s · Inglês · voz M · “Good morning everyone. Today we will talk about the results of the third quarter.”
-   6.8– 11.1 s · Português · voz F · “Bom dia a todos. Eu vou apresentar os planos para o próximo ano.”
-  12.3– 14.5 s · Inglês · voz M · “Thank you. Let us start with the numbers.”
-  15.7– 20.2 s · Espanhol · voz F · “Muchas gracias por la invitación. Estoy muy contenta de estar aquí.”

## Canal Português — OK

- ✓ fala 1 (tradução, voz M): 2.5–9.1 s
- ✓ fala 2 (original, voz F): 9.8–13.7 s
- ✓ fala 3 (tradução, voz M): 15.1–17.2 s
- ✓ fala 4 (tradução, voz F): 18.1–19.8 s

| início | fim | idioma | voz | tom | o que saiu |
|---|---|---|---|---|---|
| 2.5 | 3.5 | pt | M | 103 Hz | Bom dia a todos! |
| 5.8 | 9.1 | pt | M | 112 Hz | Hoje, vamos discutir os resultados do terceiro trimestre. |
| 9.8 | 10.9 | pt | F | 186 Hz | Bom dia a todos! |
| 11.3 | 13.7 | pt | F | 222 Hz | Eu vou apresentar os planos para o próximo ano. |
| 15.1 | 17.2 | pt | M | 111 Hz | Obrigado! Vamos começar com os números. |
| 18.1 | 19.8 | pt | F | 157 Hz | Muito obrigada pelo convite. |
| 20.5 | 22.4 | pt | F | 172 Hz | Estou muito feliz por estar aqui. |

## Canal Inglês — OK

- ✓ fala 1 (original, voz M): 3.5–8.0 s
- ✓ fala 2 (tradução, voz F): 9.7–13.2 s
- ✓ fala 3 (original, voz M): 14.9–15.2 s
- ✓ fala 4 (tradução, voz F): 15.6–21.7 s

| início | fim | idioma | voz | tom | o que saiu |
|---|---|---|---|---|---|
| 3.5 | 4.5 | en | M | 94 Hz | Good morning everyone. |
| 4.9 | 8.0 | en | M | 88 Hz | Today we will talk about the results of the third quarter. |
| 9.7 | 10.7 | en | F | 215 Hz | Good morning everyone. |
| 11.2 | 13.2 | en | F | 198 Hz | I will be presenting the plans for next year. |
| 14.9 | 15.2 | en | M | 98 Hz | Thank you |
| 15.6 | 16.9 | en | M | 82 Hz | Let us start with the numbers. |
| 18.5 | 21.7 | en | F | 180 Hz | Thank you very much for the invitation. I'm very happy to be here. |

## Medidas

- áudio de entrada: 21.4 s · processado em 55.5 s
- último trecho: ouvir 1663 ms · traduzir 3086 ms · falar 616 ms
- trechos: 8 · traduções que falharam: 0 · frases descartadas: 0
- avisos: nenhum

**RESULTADO: PASSOU**