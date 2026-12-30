# Peças usadas e licenças

Levantamento de 28/12/2026. Vale para **uso interno** da TF. Antes de distribuir ou vender o programa a
terceiros, confira cada licença no site oficial: algumas pedem aviso de autoria e têm regras de uso.

| Peça | Para quê | Licença |
|---|---|---|
| sherpa-onnx | roda o detector de fala, o reconhecimento e as vozes | Apache 2.0 |
| Silero VAD | detector de fala | MIT |
| Whisper turbo (OpenAI) | reconhecimento de fala e de idioma | MIT |
| whisper.cpp | roda o Whisper na placa de vídeo (dentro do `tf-ouvido`) | MIT |
| CED tiny | classificador de sons (voz masculina/feminina) | Apache 2.0 |
| CAM++ (3D-Speaker, Alibaba) | assinatura da voz: quem está falando | Apache 2.0 |
| FLEURS (Google) | gravações usadas para aprender os pesos de homem/mulher e para testar; não vão no programa | CC-BY 4.0 |
| Supertonic 3 (Supertone) | voz da tradução | código MIT; modelo OpenRAIL-M |
| Kokoro-82M | voz do mandarim | Apache 2.0 |
| TranslateGemma 4B (Google) | tradução | Gemma Terms of Use |
| llama.cpp | roda o tradutor | MIT |
| Qt / PySide6 | tela | LGPL 3 |
| Sora (The Sora Project Authors) | a letra da tela; vai junto, com a licença em `packaging/fontes/OFL-Sora.txt` | SIL Open Font License 1.1 |
| PortAudio / sounddevice | entradas e saídas de áudio | MIT |
| libsndfile / soundfile | leitura de arquivos de áudio | LGPL 2.1 / BSD |
| soxr | conversão de taxa de amostragem | LGPL 2.1 |
| NumPy | contas | BSD |
| num2words | números por extenso antes da voz | LGPL |
| PyAV, com o FFmpeg dentro | lê o áudio de vídeos no “Testar com arquivo” | PyAV: BSD. FFmpeg com x264 e x265: GPL |
| certifi | certificados de segurança para download | MPL 2.0 |
| Bibliotecas CUDA (NVIDIA) | conta na placa de vídeo | contrato da NVIDIA (CUDA EULA) |
| Inno Setup | monta o instalador | própria, permite uso comercial; os autores pedem que empresas comprem a licença |

Se um dia o programa for vendido ou distribuído, dois pontos pedem atenção primeiro: o FFmpeg com x264/x265 (GPL), que
só serve para ler gravações de teste e pode sair sem fazer falta ao vivo, e as regras de uso do TranslateGemma e do
Supertonic. O aviso que o Google pede para o TranslateGemma já vai no instalador (`AVISO-GEMMA.txt`).

O modelo Seamless, da Meta, ficou de fora de propósito: a licença dele não permite uso comercial.

O arquivo do TranslateGemma vem de um repositório da comunidade no Hugging Face (Menterium), conferido por
SHA-256 no download. O Whisper da placa de vídeo vem do repositório do whisper.cpp no Hugging Face (ggerganov). Os demais
modelos vêm das páginas de releases do sherpa-onnx e do llama.cpp no GitHub. Todos são conferidos por SHA-256.
