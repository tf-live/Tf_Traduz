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
familia = lambda v: v.rsplit(".", 1)[0]                                                    # noqa: E731
irmas = [v for v in versoes[1:] if familia(v[0]) == familia(__version__)]                  # 0.2.2 mostra também a 0.2.1 e a 0.2.0
anterior = "".join(f"""
<details{" open" if irmas else ""}>
<summary>O que mudou na {num}</summary>

{texto.strip()}

</details>
""" for num, texto in (irmas or versoes[1:2]))
relatorio = Path(sys.argv[2]).read_text(encoding="utf-8") if len(sys.argv) > 2 else ""
print(f"""# TF Traduz {__version__}

### Baixe um arquivo só: `TF-Traduz-Atualizacao.exe`

Está aqui embaixo, em *Assets*. É para quem já tem o TF Traduz instalado (0.1.5 ou mais nova): baixe, abra e pronto. Ele traz
tudo o que esta versão tem de novo, não baixa nada depois e mantém os seus ajustes.

Se aparecer "O Windows protegeu o computador", clique em **Mais informações** e depois em **Executar assim mesmo**.

**Computador que ainda não tem o TF Traduz:** instale antes o completo, da
[versão 0.1.6](https://github.com/tf-live/Tf_Traduz/releases/tag/build-11), e depois abra esta atualização.

### O que mudou

{versoes[0][1].strip()}
{anterior}
<details>
<summary>Autoteste desta montagem ({sys.argv[1]}), feito no Windows do GitHub, que não tem placa de vídeo</summary>

{relatorio.strip()}

</details>""")
