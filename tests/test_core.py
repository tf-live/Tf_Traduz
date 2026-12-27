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
    assert 0.6 < ini1 < 0.75            # 1,0 s menos o recuo (0,22 + 0,10)
    assert 3.0 <= fim1 <= 3.2           # fim da fala mais a sobra
    assert ev[2][3] is False and ev[1][3] is False


def test_segmenter_pausa_curta_nao_fecha():
    ev = _roda_seg(_padrao([(False, 0.5), (True, 1.0), (False, 0.2), (True, 1.0), (False, 1.0)]))
    assert [e[0] for e in ev] == ["ini", "fim"]


def test_segmenter_trecho_longo_corta_no_limite_duro_e_emenda():
    ev = _roda_seg(_padrao([(False, 0.5), (True, 20.0), (False, 1.0)]), SegCfg(soft_max=7, hard_max=12))
    tipos = [e[0] for e in ev]
    assert tipos == ["ini", "fim", "ini", "fim"]
    assert ev[1][3] is True             # corte forçado
    assert ev[2][3] is True             # o seguinte começa colado
    assert ev[2][2] == ev[1][2]


def test_segmenter_limite_macio_fecha_na_micro_pausa():
    ev = _roda_seg(_padrao([(False, 0.5), (True, 8.0), (False, 0.1), (True, 2.0), (False, 1.0)]), SegCfg(soft_max=7))
    assert [e[0] for e in ev] == ["ini", "fim", "ini", "fim"]
    assert ev[1][3] is False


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


def test_canal_traducao_que_demora_vira_original():
    ring, ch = _canal(delay=0.2)
    ring.write(np.full(SR, 0.3, np.float32))
    ch.add(Item(seg_id=1, onset=0, end=SR // 2))
    ch.decide(1, "pending")
    ring.write(np.zeros(SR * 4, np.float32))                  # passaram 4 s (limite: 3 s)
    y = ch.render(SR)
    assert np.sum(np.isclose(y, 0.3, atol=0.01)) > SR // 4
    assert ch.n_timeout == 1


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
