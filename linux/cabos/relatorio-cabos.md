# TF Traduz 0.3.0 — prova com cabos virtuais

- sistema: Linux-7.0.0-1024-azure-x86_64-with-glibc2.43 · executável: não
- modo: lógica (fala de mentira, um tom por idioma)

- saídas que o programa enxerga: pulse [ALSA]; default [ALSA]; Default Sink [PulseAudio]; CaboOriginal [PulseAudio]; CaboPT [PulseAudio]; CaboEN [PulseAudio]
- entradas que o programa enxerga: pulse [ALSA]; default [ALSA]; Default Source [PulseAudio]; CaboOriginal.monitor [PulseAudio]; CaboPT.monitor [PulseAudio]; CaboEN.monitor [PulseAudio]

- cabo A: toca em “CaboOriginal [PulseAudio]” (2 canais, 48000 Hz) · grava de “CaboOriginal.monitor [PulseAudio]” (2 canais, 48000 Hz)
- cabo B: toca em “CaboPT [PulseAudio]” (2 canais, 48000 Hz) · grava de “CaboPT.monitor [PulseAudio]” (2 canais, 48000 Hz)
- cabo C: toca em “CaboEN [PulseAudio]” (2 canais, 44100 Hz) · grava de “CaboEN.monitor [PulseAudio]” (2 canais, 44100 Hz)

## Três cabos: a conversa entra pelo cabo A; Português sai no B e Inglês no C

- ✓ o programa recebeu o Original pelo cabo (pico 0.30)
- ✓ a luz do idioma falado acompanhou a conversa: Inglês → Português → Inglês → Espanhol
- ✓ cada canal recebeu o que devia — Português: 1 originais e 3 traduções · Inglês: 2 originais e 2 traduções
- ✓ nenhum dispositivo deu erro
- ✓ nenhuma falha dentro do áudio (entrada: 0 blocos perdidos · saídas: pt 0 faltas, en 0 faltas · gravador da prova: 0 perdas)
- ✓ a conversa chegou inteira ao cabo A (4 falas, tons [500, 300, 500, 700])
- ✓ gravação do cabo B (canal Português) confere
    - ✓ fala 1: tradução com a voz certa, começou 0.22 s depois do fim da fala
    - ✓ fala 2: original, 2.19 s depois do ao vivo (alvo 2.0 s), duração 2.41 s (falada 2.40 s)
    - ✓ fala 3: tradução com a voz certa, começou 0.38 s depois do fim da fala
    - ✓ fala 4: tradução com a voz certa, começou 0.30 s depois do fim da fala
- ✓ gravação do cabo C (canal Inglês) confere
    - ✓ fala 1: original, 2.18 s depois do ao vivo (alvo 2.0 s), duração 2.41 s (falada 2.40 s)
    - ✓ fala 2: tradução com a voz certa, começou 0.33 s depois do fim da fala
    - ✓ fala 3: original, 2.11 s depois do ao vivo (alvo 2.0 s), duração 1.81 s (falada 1.80 s)
    - ✓ fala 4: tradução com a voz certa, começou 0.31 s depois do fim da fala

## Saída do ORIGINAL

- ✓ a saída abriu
- ✓ lado esquerdo chegou inteiro, sem INICIAR e sem piscar ao ligar e desligar a tradução: 12.0 s de som em 1 pedaço(s), 0 ms de buracos, 439 Hz, nível +0.0 dB
- ✓ lado direito separado do esquerdo: 12.0 s de som em 1 pedaço(s), 0 ms de buracos, 659 Hz, nível +0.0 dB
- ✓ atraso do cabo A até o cabo B: 189 ms (a ponte entre os relógios segura 136 ms; faltas de som: 4)

## OUVIR no PC

- ✓ o fone abriu
- ✓ canal no MUDO, ouvido só no PC: 8.0 s de som em 1 pedaço(s), 0 ms de buracos, 439 Hz, nível +0.0 dB · faltas de som: 0
- ✓ clicar de novo em OUVIR solta o fone

**RESULTADO: PASSOU**