"""Um tf-ouvido de mentira: fala o mesmo protocolo, sem modelo nenhum. O nome do "modelo" diz como ele se comporta."""
import json
import sys
import time


def diz(d):
    sys.stdout.write(json.dumps(d, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    jeito = open(sys.argv[sys.argv.index("--modelo") + 1], encoding="utf-8").read().strip()
    if jeito == "sem-placa":
        diz({"erro": "nenhuma placa de vídeo que este motor consiga usar"})
        sys.exit(3)
    if jeito == "nem-abre":
        sys.exit(9)
    diz({"pronto": True, "aparelho": "CUDA0", "nome": "Placa de Mentira", "tipo": "gpu", "ms": 5})
    n = 0
    while True:
        cab = sys.stdin.buffer.readline()
        if not cab:
            return
        op, ident, k, langs, forc, antes, vale = cab.decode("utf-8").rstrip("\n").split("\t")
        som = sys.stdin.buffer.read(4 * int(k))
        assert len(som) == 4 * int(k)
        n += 1
        if jeito == "cai-na-terceira" and n == 3:
            sys.exit(1)
        if jeito == "trava" and n == 3:
            time.sleep(60)
        cs = [x.split(":")[0] for x in langs.split(",")]
        r = {"id": int(ident), "lang": forc or cs[0], "probs": {c: 0.9 if i == 0 else 0.1 / len(cs) for i, c in enumerate(cs)},
             "mudo": 0.0, "ms_ouvir": 1}
        if op == "T":
            r.update(texto=" Bom dia a todos. Hoje vamos falar de tecnologia e de pessoas." if jeito != "surdo" else " xyz",
                     certeza=-0.1, fichas=12, refeito=False, ms_escrever=1)
            r["pedido"] = [op, langs, forc, antes, vale]
        diz(r)


if __name__ == "__main__":
    main()
