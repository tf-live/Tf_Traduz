# TF Traduz 0.3.0 — prova com cabos virtuais

- sistema: Windows-2025Server-10.0.26100-SP0 · executável: sim
- modo: lógica (fala de mentira, um tom por idioma)

- saídas que o programa enxerga: CABLE In 16 Ch (VB-Audio Virtual Cable); Speakers (VB-Audio Virtual Cable)
- entradas que o programa enxerga: CABLE Output (VB-Audio Virtual Cable)

- cabo A: toca em “CABLE In 16 Ch (VB-Audio Virtual Cable)” (2 canais, 48000 Hz) · grava de “CABLE Output (VB-Audio Virtual Cable)” (2 canais, 48000 Hz)

## Um cabo, 1ª parte: a conversa toca no cabo e o programa escuta

- ✓ o programa recebeu o Original pelo cabo (pico 0.30)
- ✓ a luz do idioma falado acompanhou a conversa: Inglês → Português → Inglês → Espanhol
- ✓ cada canal recebeu o que devia — Português: 1 originais e 3 traduções · Inglês: 2 originais e 2 traduções
- ✓ nenhum dispositivo deu erro
- ✓ nenhuma falha dentro do áudio (entrada: 0 blocos perdidos · saídas: pt 0 faltas, en 0 faltas · gravador da prova: 0 perdas)

## Um cabo, 2ª parte: o programa toca o Português no cabo e a prova grava

- ✓ a luz do idioma falado acompanhou a conversa: Inglês → Português → Inglês → Espanhol
- ✓ cada canal recebeu o que devia — Português: 1 originais e 3 traduções · Inglês: 2 originais e 2 traduções
- ✓ nenhum dispositivo deu erro
- ✓ nenhuma falha dentro do áudio (entrada: 0 blocos perdidos · saídas: pt 0 faltas, en 0 faltas · gravador da prova: 0 perdas)
- ✓ gravação do cabo A (canal Português) confere
    - ✓ fala 1: tradução com a voz certa, começou 0.49 s depois do fim da fala
    - ✓ fala 2: original, 2.32 s depois do ao vivo (alvo 2.0 s), duração 2.41 s (falada 2.40 s)
    - ✓ fala 3: tradução com a voz certa, começou 0.50 s depois do fim da fala
    - ✓ fala 4: tradução com a voz certa, começou 0.46 s depois do fim da fala

## Saída do ORIGINAL

- ✓ a saída abriu
- ✓ o original saiu inteiro pelo cabo: 8.0 s de som em 1 pedaço(s), 0 ms de buracos, 440 Hz, nível -0.0 dB · faltas de som: 0

## OUVIR no PC

- ✓ o fone abriu
- ✓ canal no MUDO, ouvido só no PC: 8.0 s de som em 1 pedaço(s), 0 ms de buracos, 440 Hz, nível -0.0 dB · faltas de som: 0
- ✓ clicar de novo em OUVIR solta o fone

**RESULTADO: PASSOU**