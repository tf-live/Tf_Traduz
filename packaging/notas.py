"""Texto da página de Releases: como instalar, o que mudou e o autoteste. uso: notas.py <número da montagem> <relatório>"""
import re
import sys
from pathlib import Path

raiz = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(raiz))
from tf_traduz import __version__  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", newline="\n")
novidades = (raiz / "NOVIDADES.md").read_text(encoding="utf-8")
versoes = re.findall(r"^## (\S+)\n(.*?)(?=^## |\Z)", novidades, re.S | re.M)
if not versoes or versoes[0][0] != __version__:
    raise SystemExit(f"NOVIDADES.md não começa pela versão {__version__}")
anterior = f"""
<details>
<summary>O que mudou na {versoes[1][0]}</summary>

{versoes[1][1].strip()}

</details>
""" if len(versoes) > 1 else ""
relatorio = Path(sys.argv[2]).read_text(encoding="utf-8") if len(sys.argv) > 2 else ""
print(f"""# TF Traduz {__version__}

**Já vem tudo dentro. Depois de instalado, não baixa nada e funciona sem internet.**

### Já tem a 0.1.5 ou mais nova instalada?

Baixe **só o `TF-Traduz-Atualizacao.exe`** (daqui de baixo, em *Assets*) e abra. É pequeno e mantém os seus ajustes.

### Primeira vez neste computador, ou quem tem a 0.1.4

1. Baixe os **três arquivos** daqui de baixo (em *Assets*) para a mesma pasta:
   `TF-Traduz-Instalador.exe`, `TF-Traduz-Instalador-1.bin` e `TF-Traduz-Instalador-2.bin`.
2. Espere os três downloads terminarem. São uns 4 GB.
3. Abra o `TF-Traduz-Instalador.exe`.

O programa ocupa cerca de 6 GB. Depois de instalar, pode apagar os três arquivos. Para levar a outro computador, copie os
três num pendrive. São três porque esta página não aceita arquivo de 2 GB ou mais; para ter tudo num arquivo só, veja o
[README](https://github.com/tf-live/Tf_Traduz#um-arquivo-só).

Se aparecer "O Windows protegeu o computador", clique em **Mais informações** e depois em **Executar assim mesmo**.

### O que mudou

{versoes[0][1].strip()}
{anterior}
<details>
<summary>Autoteste desta montagem ({sys.argv[1]}), feito no Windows do GitHub, que não tem placa de vídeo</summary>

{relatorio.strip()}

</details>""")
