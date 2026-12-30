import numpy as np
import pytest

from tf_traduz import dsp
from tf_traduz.channel import ChannelOut, Item
from tf_traduz.dsp import SR
from tf_traduz.ring import Ring
from tf_traduz.segmenter import HOP, SegCfg, Segmenter
from tf_traduz.stt import parece_alucinacao


def test_ring_le_o_que_gravou_e_zera_o_resto():
    r = Ring(1.0, 1000)
    r.write(np.arange(600, dtype=np.float32))
    assert np.array_equal(r.read(100, 50), np.arange(100, 150, dtype=np.float32))
    r.write(np.arange(600, 1500, dtype=np.float32))          # deu a volta
    assert r.write_pos == 1500
    assert np.array_equal(r.read(1400, 100), np.arange(1400, 1500, dtype=np.float32))
    assert np.all(r.read(0, 100) == 0)                         # já foi sobrescrito
    meio = r.read(1450, 100)                                   # metade existe, metade é futuro
    assert np.array_equal(meio[:50], np.arange(1450, 1500, dtype=np.float32)) and np.all(meio[50:] == 0)


def _padrao(seg_s):
    """Lista de (fala?, segundos) -> quadros booleanos."""
    out = []
    for b, s in seg_s:
        out += [b] * int(round(s * 16000 / HOP))
    return out


def _roda_seg(frames, cfg=None):
    it = iter(frames)
    ev = []
    seg = Segmenter("", cfg or SegCfg(), on_start=lambda i, o, c: ev.append(("ini", i, o, c)),
                    on_end=lambda i, e, f: ev.append(("fim", i, e, f)), frame_fn=lambda fr: next(it))
    seg.feed(np.zeros(len(frames) * HOP, np.float32))
    seg.flush()
    return ev


def test_segmenter_fecha_na_pausa_e_recua_o_inicio():
    ev = _roda_seg(_padrao([(False, 1.0), (True, 2.0), (False, 1.0), (True, 1.0), (False, 1.0)]))
    assert [e[0] for e in ev] == ["ini", "fim", "ini", "fim"]
    ini1, fim1 = ev[0][2] / 16000, ev[1][2] / 16000
    assert 0.55 < ini1 < 0.65           # 1,0 s menos o recuo (0,30 + 0,10)
    assert 3.0 <= fim1 <= 3.2           # fim da fala mais a sobra
    assert ev[2][3] is False and ev[1][3] is False


def test_segmenter_pausa_curta_nao_fecha():
    ev = _roda_seg(_padrao([(False, 0.5), (True, 1.0), (False, 0.2), (True, 1.0), (False, 1.0)]))
    assert [e[0] for e in ev] == ["ini", "fim"]


def test_segmenter_fala_corrida_corta_no_limite_duro_entre_duas_palavras():
    # 12 s de fala sem nenhuma pausa; a cada 1,28 s o volume cai um instante (o espaço entre duas palavras)
    n = int(12 * 16000 / HOP)
    x = np.full(n * HOP, 0.2, np.float32)
    baixos = [k for k in range(40, n, 40)]
    for k in baixos:
        x[k * HOP:(k + 1) * HOP] = 0.01
    ev = []
    seg = Segmenter("", SegCfg(), on_start=lambda i, o, c: ev.append(("ini", i, o, c)),
                    on_end=lambda i, e, f: ev.append(("fim", i, e, f)), frame_fn=lambda fr: True)
    seg.feed(x)
    seg.flush()
    cortes = [e for e in ev if e[0] == "fim" and e[3]]
    assert len(cortes) == 2
    for (_, i, fim, _f) in cortes:
        assert min(abs(fim - (k * HOP + HOP // 2)) for k in baixos) <= HOP      # cortou no ponto baixo
        nxt = next(e for e in ev if e[0] == "ini" and e[1] == i + 1)
        assert nxt[2] == fim and nxt[3] is True                                # e o seguinte começa colado
    inis = {e[1]: e[2] for e in ev if e[0] == "ini"}
    assert all(3.7 <= (fim - inis[i]) / 16000 <= 5.05 for (_, i, fim, _f) in cortes)


@pytest.mark.parametrize("buracos, detector, corte", [
    # sem pausa: corta no ponto mais baixo, mas não nos últimos 0,3 s, para sobrar fala com que conferir a última palavra
    ([(4.10, 4.14, 0.05), (4.85, 4.89, 0.01)], None, (4.10, 4.14)),
    # houve uma pausa curtinha, mesmo que no finzinho: é ali
    ([(4.10, 4.14, 0.05), (4.72, 4.86, 0.0005)], None, (4.72, 4.86)),
    # a pessoa se calou bem no limite: espera o detector confirmar, e fecha na pausa, sem cortar
    ([(4.10, 4.14, 0.05), (4.93, 6.00, 0.0005)], 4.93 + 0.13, None),
])
def test_segmenter_onde_corta_a_fala_corrida(buracos, detector, corte):
    t = np.arange(int(7 * 16000)) / 16000
    x = np.full(len(t), 0.2, np.float32)
    for a, b, v in buracos:
        x[(t >= a) & (t < b)] = v
    ev, passo = [], [0]

    def fala(_quadro):
        passo[0] += 1
        return detector is None or passo[0] * HOP / 16000 < detector
    seg = Segmenter("", SegCfg(), on_start=lambda i, o, c: None, on_end=lambda i, e, f: ev.append((e / 16000, f)), frame_fn=fala)
    seg.feed(x)
    fim, forcado = ev[0]
    assert forcado is (corte is not None)
    if corte:
        assert corte[0] - 0.03 <= fim <= corte[1] + 0.03
    else:
        assert 4.9 < fim < 5.3 and len(ev) == 1


@pytest.mark.parametrize("dur,pausa,fecha", [
    (1.0, 0.25, False), (1.0, 0.5, True),       # frase curta: só uma pausa de verdade
    (2.1, 0.15, False), (2.1, 0.30, True),      # já comprida: uma respirada basta
    (3.2, 0.13, False), (3.2, 0.20, True),      # longa: uma respirada curta
    (4.4, 0.13, True),                          # comprida demais: a primeira micro pausa
])
def test_segmenter_quanto_mais_comprido_menor_a_pausa_que_fecha(dur, pausa, fecha):
    # o detector só avisa o silêncio depois de 0,10 s: aqui o padrão já vem com esse desconto
    ev = _roda_seg(_padrao([(False, 0.5), (True, dur), (False, pausa - 0.10), (True, 1.0), (False, 1.0)]))
    assert (len([e for e in ev if e[0] == "ini"]) == 2) is fecha


def test_segmenter_mede_o_silencio_antes_de_cada_trecho():
    pausas = []
    seg = Segmenter("", SegCfg(), on_start=lambda i, o, c: pausas.append(seg.pausa_antes), frame_fn=lambda fr: next(it))
    quadros = _padrao([(False, 0.5), (True, 2.0), (False, 1.5), (True, 2.0), (False, 0.6), (True, 1.0)])
    it = iter(quadros)
    seg.feed(np.zeros(len(quadros) * HOP, np.float32))
    assert pausas[0] > 10 and abs(pausas[1] - 1.4) < 0.1 and abs(pausas[2] - 0.5) < 0.1


def _canal(delay=0.5):
    ring = Ring(30.0, SR)
    ch = ChannelOut("c", "pt", ring, delay_s=delay, timeout_s=3.0, gap_s=0.05)
    return ring, ch


def test_canal_passa_o_original_com_o_atraso_alvo():
    ring, ch = _canal(delay=0.5)
    x = np.linspace(0.1, 0.5, SR).astype(np.float32)
    ch.add(Item(seg_id=1, onset=0))
    ch.decide(1, "pass")
    saida = []
    for i in range(0, SR, 480):
        ring.write(x[i:i + 480])
        saida.append(ch.render(480))
    y = np.concatenate(saida)
    d = int(0.5 * SR)
    assert np.all(y[: d - 480] == 0)                          # antes do atraso: silêncio
    ini = int(np.flatnonzero(np.abs(y) > 0)[0])
    assert abs(ini - d) <= 480
    ini -= 1                                                  # a 1ª amostra do fade vale zero
    trecho = y[ini + 400: ini + 4000]                         # depois do fade de entrada
    assert np.allclose(trecho, x[400:4000], atol=1e-6)        # é o original, amostra por amostra


def test_canal_nao_encavala_e_respeita_a_ordem():
    ring, ch = _canal(delay=0.2)
    ring.write(np.full(SR * 2, 0.3, np.float32))              # 2 s de "original"
    tts = np.full(SR // 2, 0.5, np.float32)                   # 0,5 s de "tradução"
    ch.add(Item(seg_id=1, onset=0, end=SR // 2))
    ch.add(Item(seg_id=2, onset=SR, end=SR + SR // 2))
    ch.decide(1, "pending")
    ch.decide(2, "pass")
    y0 = ch.render(SR // 4)
    assert np.all(y0 == 0) and ch.mode_now == "aguardando"    # o 2 espera o 1 ficar pronto
    ch.set_tts(1, tts, "olá")
    y = ch.render(SR * 2)
    n7 = int(np.sum(np.isclose(y, 0.5)))
    assert abs(n7 - len(tts)) < 10
    i_tts_fim = int(np.flatnonzero(np.isclose(y, 0.5))[-1])
    i_pass_ini = int(np.flatnonzero(np.isclose(y, 0.3, atol=0.01))[0])
    assert i_pass_ini > i_tts_fim                             # o original só entra depois da tradução
    assert ch.n_tts == 1 and ch.n_pass == 1 and ch.last_text == "olá"


def test_canal_traducao_que_demora_e_pulada_e_nunca_vira_original():
    ring, ch = _canal(delay=0.2)
    ring.write(np.full(SR, 0.3, np.float32))
    ch.add(Item(seg_id=1, onset=0, end=SR // 2))
    ch.decide(1, "pending")
    ch.add(Item(seg_id=2, onset=SR // 2, end=SR, kind="pending"))
    ring.write(np.zeros(SR * 4, np.float32))                  # passaram 4 s (limite: 3 s)
    assert not np.any(ch.render(SR))
    assert ch.n_perdidas == 2 and ch.n_pass == 0 and not ch.items
    assert ch.set_tts(1, np.ones(10, np.float32), "tarde") is False      # chegou depois: não toca mais nada


def test_canal_do_idioma_falado_e_o_original_inteiro_sem_buraco_nas_pausas():
    """O canal de quem fala não pode picotar: pausas, respiração e ambiente saem junto, no atraso alvo."""
    rng = np.random.default_rng(3)
    x = (0.02 * rng.standard_normal(SR * 12)).astype(np.float32)          # ruído de sala o tempo todo
    ring = Ring(30.0, SR)
    ch = ChannelOut("c", "pt", ring, delay_s=2.0)
    trechos = {1: (SR, 3 * SR), 2: (int(3.4 * SR), 5 * SR), 3: (int(6.2 * SR), 9 * SR)}
    out = []
    for i in range(0, len(x), 480):
        ring.write(x[i:i + 480])
        w = i + 480
        for sid, (a, b) in trechos.items():
            if w - 480 <= a + 9600 < w:                                    # o detector avisa 0,2 s depois
                ch.add(Item(seg_id=sid, onset=a, kind="pass", pausa=0.5))
            if w - 480 <= b + 9600 < w:
                ch.set_end(sid, b)
        out.append(ch.render(480))
    y = np.concatenate(out)
    ini = 3 * SR                                                           # 1 s do começo da fala mais 2 s de atraso
    assert not np.any(y[: ini - 480])
    d = 2 * SR - 480                                                       # o bloco que chegou agora já conta
    a, b = ini + 960, len(y)
    assert np.allclose(y[a:b], x[a - d:b - d], atol=1e-6)                  # amostra por amostra, até o fim
    assert ch.mode_now == "original" and abs(ch.atraso_s - 2.0) < 0.05


def test_canal_original_que_era_outro_idioma_cala_na_hora_e_da_lugar_a_traducao():
    ring = Ring(30.0, SR)
    ring.write(np.full(SR * 4, 0.3, np.float32))
    ch = ChannelOut("p", "pt", ring, delay_s=1.0)
    ch.add(Item(seg_id=1, onset=0, end=3 * SR, kind="pass"))
    assert np.abs(ch.render(SR // 2)).max() > 0.29            # o original começou a tocar
    ch.decide(1, "pending")                                   # ...mas o trecho era de outro idioma
    y = ch.render(SR // 2)
    assert np.all(y[600:] == 0) and np.abs(np.diff(y)).max() < 0.002      # cala em 6 ms, sem estalo
    ch.set_tts(1, np.full(SR, 0.5, np.float32), "oi")
    y = ch.render(2 * SR)
    assert np.isclose(y, 0.5).sum() == SR and not np.isclose(y, 0.3, atol=0.05).any()
    assert ch.n_tts == 1 and ch.n_pass == 0 and not ch.items


def test_canal_forcar_original_e_mudo():
    ring, ch = _canal()
    ring.write(np.full(SR, 0.25, np.float32))
    ch.force_original = True
    y = ch.render(4800)
    assert np.allclose(y, 0.25) and ch.mode_now == "original"
    ch.mute = True
    y = ch.render(4800)
    assert np.all(y[480:] == 0) and np.all(np.diff(y[:480]) <= 1e-6)      # cala em 10 ms, descendo sem degrau
    assert np.all(ch.render(4800) == 0) and ch.level == 0.0


def test_tom_da_voz_separa_homem_de_mulher():
    t = np.arange(16000 * 2) / 16000
    def voz(f0):
        return sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 12)).astype(np.float32) * 0.1
    f_h, n_h = dsp.median_f0(voz(118.0))
    f_m, n_m = dsp.median_f0(voz(212.0))
    assert n_h > 50 and abs(f_h - 118) < 6
    assert n_m > 50 and abs(f_m - 212) < 8


def test_acabamento_da_fala_corta_silencio_e_iguala_volume():
    sr = 24000
    fala = (0.5 * np.sin(2 * np.pi * 220 * np.arange(sr) / sr)).astype(np.float32)
    x = np.concatenate([np.zeros(sr // 2, np.float32), fala, np.zeros(sr // 2, np.float32)])
    y = dsp.finish_tts(x, sr, target_rms=0.1)
    assert abs(len(y) / SR - 1.0) < 0.12                      # sobrou só a fala (1 s)
    assert abs(dsp.speech_level(y, SR) - 0.1) < 0.02
    assert dsp.peak(dsp.soft_limit(np.array([2.0, -3.0, 0.1], np.float32))) <= 0.89 + 1e-6


@pytest.mark.parametrize("texto,dur,esperado", [
    ("", 2.0, True), ("Legendas pela comunidade Amara.org", 3.0, True), ("...", 1.0, True),
    ("bom dia a todos bom dia a todos bom dia a todos bom dia a todos", 6.0, True),
    ("Bom dia a todos. Hoje vamos falar sobre os resultados.", 4.0, False), ("Obrigado.", 0.8, False),
])
def test_filtro_de_texto_inventado(texto, dur, esperado):
    assert parece_alucinacao(texto, dur) is esperado


def test_repeticao_inventada_pelo_reconhecimento_e_cortada():
    from tf_traduz.stt import tira_repeticao as t
    assert t("Vamos começar com os números. Vamos começar", 1.6) == "Vamos começar com os números."
    assert t("Estou muito feliz por estar aqui. Estou muito feliz por estar aqui.", 2.4) == "Estou muito feliz por estar aqui."
    # repetição de verdade, com tempo para ela, fica
    assert t("Muito bem. Muito bem.", 2.0) == "Muito bem. Muito bem."
    assert t("Vamos começar com os números. Vamos começar", 3.2) == "Vamos começar com os números. Vamos começar"
    # texto rápido sem repetição não é mexido
    assert t("Bom dia a todos. Vamos começar a reunião de hoje.", 2.0) == "Bom dia a todos. Vamos começar a reunião de hoje."
    assert t("你好，欢迎大家。你好，欢迎大家。", 1.2) == "你好，欢迎大家。"
