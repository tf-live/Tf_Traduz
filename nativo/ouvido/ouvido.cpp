// tf-ouvido: ouve um trecho de fala e devolve o idioma e o texto, na placa de vídeo quando há uma.
//
// Usa o Whisper pelo whisper.cpp e as mesmas bibliotecas (ggml*.dll) do tradutor: basta ficar na pasta dele.
// Fala com o TF Traduz pela entrada e saída padrão, sem rede:
//
//   pedido:   uma linha com campos separados por TAB, e logo depois n amostras float32 a 16 kHz
//             operação (T = idioma e texto, L = só o idioma) | número | n | idiomas possíveis, cada um com a chance que já
//             tinha antes deste trecho (pt:0.97,en:0.03) | idioma obrigatório (ou vazio) | texto dito antes, para dar
//             contexto (ou vazio) | quanto vale o som deste trecho na escolha do idioma (0 a 1)
//
//   Quando o som aponta para um idioma e o que se sabia para outro (alguém falando português cheio de nomes em inglês, ou
//   alguém que mudou mesmo de idioma), escreve o trecho nos dois e fica com o que faz mais sentido: escrever no idioma errado
//   sai com pouca certeza. A escuta, que é a parte cara, é uma só.
//   resposta: uma linha de JSON
//
// Quando a entrada fecha (o TF Traduz terminou), ele termina também.
#include "whisper.cpp"          // o código inteiro: a escolha do idioma e a escrita usam a mesma escuta, sem repetir a conta

#include <chrono>
#include <cstdio>
#include <string>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <windows.h>
#endif

// só existe nos computadores da Apple; aqui o código do Whisper apenas pergunta se há
whisper_aneforge_context * whisper_aneforge_init(const char *) { return nullptr; }
void whisper_aneforge_encode(whisper_aneforge_context *, int64_t, int64_t, const float *, float *) {}
void whisper_aneforge_free(whisper_aneforge_context *) {}

using Relogio = std::chrono::steady_clock;
static double ms_desde(Relogio::time_point t) { return std::chrono::duration<double, std::milli>(Relogio::now() - t).count(); }

static std::string json(const std::string & s) {
    std::string o = "\"";
    for (unsigned char c : s) {
        if (c == '"' || c == '\\') { o += '\\'; o += (char) c; }
        else if (c < 0x20) { char b[8]; snprintf(b, sizeof b, "\\u%04x", c); o += b; }
        else o += (char) c;
    }
    return o + "\"";
}

// corta um caractere UTF-8 pela metade no fim (o modelo pode parar no meio de um ideograma)
static std::string utf8_inteiro(std::string s) {
    size_t i = s.size(), k = 0;
    while (i > 0 && k < 4) {
        unsigned char c = (unsigned char) s[i - 1];
        k++;
        if ((c & 0xC0) != 0x80) {
            size_t precisa = c < 0x80 ? 1 : (c & 0xE0) == 0xC0 ? 2 : (c & 0xF0) == 0xE0 ? 3 : (c & 0xF8) == 0xF0 ? 4 : 1;
            if (precisa > k) s.resize(i - 1);
            break;
        }
        i--;
    }
    return s;
}

static std::vector<std::string> separa(const std::string & s, char d) {
    std::vector<std::string> v;
    size_t a = 0;
    while (true) {
        size_t b = s.find(d, a);
        v.push_back(s.substr(a, b == std::string::npos ? b : b - a));
        if (b == std::string::npos) return v;
        a = b + 1;
    }
}

struct Escrita {
    std::string texto;
    double lp = 0;              // média do logaritmo da certeza de cada pedaço
    int n = 0;
    bool laco = false;          // entrou em repetição
};

// proibidos: tudo o que não é fala (marcas de tempo, idiomas, notas musicais...)
static std::vector<char> proibidos(whisper_context * ctx) {
    std::vector<char> p(whisper_n_vocab(ctx), 0);
    for (int i = whisper_token_eot(ctx) + 1; i < (int) p.size(); i++) p[i] = 1;
    for (const auto & t : non_speech_tokens)
        for (const auto & s : { t, " " + t }) {
            auto it = ctx->vocab.token_to_id.find(s);
            if (it != ctx->vocab.token_to_id.end()) p[it->second] = 1;
        }
    for (const char * s : { " -", " '" }) {
        auto it = ctx->vocab.token_to_id.find(s);
        if (it != ctx->vocab.token_to_id.end()) p[it->second] = 1;
    }
    return p;
}

static bool repetindo(const std::vector<whisper_token> & t) {
    const int n = (int) t.size();
    for (int k = 1; k <= 12; k++) {                 // o mesmo pedaço de k fichas, 4 vezes seguidas (6 se for curtinho)
        const int vezes = k <= 2 ? 6 : 4;
        if (n < k * vezes) continue;
        bool igual = true;
        for (int i = 0; igual && i < k * (vezes - 1); i++) igual = t[n - 1 - i] == t[n - 1 - i - k];
        if (igual) return true;
    }
    return false;
}

static Escrita escreve(whisper_context * ctx, const std::vector<char> & nao, int lang, const std::string & antes, int max_fichas, int fios) {
    std::vector<whisper_token> t;
    if (!antes.empty()) {
        std::vector<whisper_token> p(1024);
        const int k = whisper_tokenize(ctx, (" " + antes).c_str(), p.data(), (int) p.size());
        if (k > 0) {
            const int cabe = std::min(k, 100);
            t.push_back(whisper_token_prev(ctx));
            t.insert(t.end(), p.begin() + (k - cabe), p.begin() + k);
        }
    }
    t.push_back(whisper_token_sot(ctx));
    t.push_back(whisper_token_lang(ctx, lang));
    t.push_back(whisper_token_transcribe(ctx));
    t.push_back(whisper_token_not(ctx));

    Escrita e;
    std::vector<whisper_token> saiu;
    const int nv = whisper_n_vocab(ctx), eot = whisper_token_eot(ctx);
    int passado = 0;
    std::vector<whisper_token> lote = t;
    while (true) {
        if (whisper_decode(ctx, lote.data(), (int) lote.size(), passado, fios) != 0) break;
        passado += (int) lote.size();
        const float * lg = whisper_get_logits(ctx) + (size_t) (lote.size() - 1) * nv;
        int melhor = eot;
        float mx = -INFINITY;
        for (int i = 0; i < nv; i++) if (!nao[i] && lg[i] > mx) { mx = lg[i]; melhor = i; }
        double soma = 0;
        for (int i = 0; i < nv; i++) if (!nao[i]) soma += std::exp((double) lg[i] - mx);
        e.lp += -std::log(soma);
        e.n++;
        if (melhor == eot) break;
        saiu.push_back(melhor);
        if ((int) saiu.size() >= max_fichas || passado + 1 >= whisper_n_text_ctx(ctx)) break;
        if (repetindo(saiu)) { e.laco = true; break; }
        lote.assign(1, melhor);
    }
    if (e.n) e.lp /= e.n;
    for (auto x : saiu) e.texto += whisper_token_to_str(ctx, x);
    e.texto = utf8_inteiro(e.texto);
    return e;
}

// o texto tem alguma letra? (só pontos e vírgulas é sinal de que o modelo se perdeu)
static bool tem_letra(const std::string & s) {
    for (unsigned char c : s) if (c >= 0x80 || isalnum(c)) return true;
    return false;
}

// quanto o texto escrito apoia o idioma em que foi escrito (0 = todo o apoio; quanto mais negativo, menos)
static double peso_do_texto(const Escrita & e) { return 0.6 * e.lp * std::min(e.n, 30); }

// segunda tentativa, quando a primeira saiu insegura ou em laço: a receita completa do Whisper, com sorteio
static bool escreve_de_novo(whisper_context * ctx, const std::vector<float> & x, int lang, int fios, Escrita & e) {
    auto p = whisper_full_default_params(WHISPER_SAMPLING_GREEDY);
    p.n_threads = fios;
    p.language = whisper_lang_str(lang);
    p.no_timestamps = true;
    p.single_segment = true;
    p.no_context = true;
    p.print_progress = p.print_realtime = p.print_timestamps = p.print_special = false;
    p.suppress_nst = true;
    p.temperature = 0.2f;
    p.audio_ctx = ctx->state->exp_n_audio_ctx;
    if (whisper_full(ctx, p, x.data(), (int) x.size()) != 0) return false;
    Escrita n;
    for (int i = 0; i < whisper_full_n_segments(ctx); i++) {
        n.texto += whisper_full_get_segment_text(ctx, i);
        for (int j = 0; j < whisper_full_n_tokens(ctx, i); j++) {
            const auto d = whisper_full_get_token_data(ctx, i, j);
            if (d.id < whisper_token_eot(ctx)) { n.lp += d.plog; n.n++; }
        }
    }
    if (n.n) n.lp /= n.n;
    n.texto = utf8_inteiro(n.texto);
    e = n;
    return true;
}

// a melhor placa: a dedicada com mais memória; a integrada, só se não houver outra
static int escolhe_placa(std::string & nome, std::string & descr, std::string & tipo) {
    int melhor = -1, ordem = 0;
    double nota = -1;
    for (size_t i = 0; i < ggml_backend_dev_count(); i++) {
        auto * d = ggml_backend_dev_get(i);
        const auto t = ggml_backend_dev_type(d);
        if (t != GGML_BACKEND_DEVICE_TYPE_GPU && t != GGML_BACKEND_DEVICE_TYPE_IGPU) continue;
        size_t livre = 0, total = 0;
        ggml_backend_dev_memory(d, &livre, &total);
        const double n = (double) total + (t == GGML_BACKEND_DEVICE_TYPE_GPU ? 1e15 : 0);
        if (n > nota) { nota = n; melhor = ordem; nome = ggml_backend_dev_name(d); descr = ggml_backend_dev_description(d); tipo = t == GGML_BACKEND_DEVICE_TYPE_GPU ? "gpu" : "igpu"; }
        ordem++;
    }
    return melhor;
}

static bool le_linha(std::string & s) {
    s.clear();
    int c;
    while ((c = fgetc(stdin)) != EOF) {
        if (c == '\n') return true;
        s += (char) c;
        if (s.size() > 1 << 20) return false;
    }
    return false;
}

static void diz(const std::string & s) { fputs(s.c_str(), stdout); fputc('\n', stdout); fflush(stdout); }

int main(int argc, char ** argv) {
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
    SetConsoleOutputCP(CP_UTF8);
#endif
    std::string modelo;
    bool placa = true, listar = false;
    int fios = 4;
    double cauda = 10;              // silêncio que o modelo ouve depois da fala (s); menos que isso, ele às vezes não fecha a frase
    for (int i = 1; i < argc; i++) {
        const std::string a = argv[i];
        if (a == "--modelo" && i + 1 < argc) modelo = argv[++i];
        else if (a == "--fios" && i + 1 < argc) fios = std::max(1, atoi(argv[++i]));
        else if (a == "--processador") placa = false;
        else if (a == "--cauda" && i + 1 < argc) cauda = atof(argv[++i]);          // 0 = a janela inteira de 30 s (mais lento)
        else if (a == "--listar") listar = true;
    }
    ggml_backend_load_all();
    std::string nome = "CPU", descr, tipo = "cpu";
    const int qual = placa ? escolhe_placa(nome, descr, tipo) : -1;
    if (placa && qual < 0) { diz("{\"erro\":\"nenhuma placa de vídeo que este motor consiga usar\"}"); return 3; }
    if (listar) { diz("{\"aparelho\":" + json(nome) + ",\"nome\":" + json(descr) + ",\"tipo\":" + json(tipo) + "}"); return 0; }

    auto t0 = Relogio::now();
    auto cp = whisper_context_default_params();
    cp.use_gpu = qual >= 0;
    cp.gpu_device = std::max(0, qual);
    cp.flash_attn = true;
    whisper_context * ctx = whisper_init_from_file_with_params(modelo.c_str(), cp);
    if (!ctx) { diz("{\"erro\":\"o modelo de reconhecimento não abriu\"}"); return 4; }
    const auto nao = proibidos(ctx);
    {   // aquece: a primeira conta numa placa prepara os programas dela
        std::vector<float> z(16000, 0.0f), pr(whisper_lang_max_id() + 1);
        if (whisper_pcm_to_mel(ctx, z.data(), (int) z.size(), fios) != 0 || whisper_lang_auto_detect(ctx, 0, fios, pr.data()) < 0) {
            diz("{\"erro\":\"a placa não conseguiu fazer a conta\"}");
            return 5;
        }
    }
    char b[256];
    snprintf(b, sizeof b, ",\"ms\":%.0f}", ms_desde(t0));
    diz("{\"pronto\":true,\"aparelho\":" + json(nome) + ",\"nome\":" + json(descr) + ",\"tipo\":" + json(tipo) + b);

    std::string linha;
    std::vector<float> x, probs(whisper_lang_max_id() + 1);
    while (le_linha(linha)) {
        const auto c = separa(linha, '\t');
        if (c.size() < 6) { diz("{\"erro\":\"pedido incompleto\"}"); return 6; }
        const char op = c[0].empty() ? 'T' : c[0][0];
        const int n = atoi(c[2].c_str());
        if (n < 0 || n > 16000 * 60) { diz("{\"erro\":\"trecho de tamanho impossível\"}"); return 6; }
        x.resize(n);
        if (n && fread(x.data(), sizeof(float), n, stdin) != (size_t) n) return 0;
        if (x.size() < 1600) x.resize(1600, 0.0f);
        auto t1 = Relogio::now();
        // a conta cresce com o tamanho da janela: ouve o trecho e mais um pouco de silêncio, em vez dos 30 s de sempre
        ctx->state->exp_n_audio_ctx = cauda > 0 ? std::min(whisper_n_audio_ctx(ctx), (int) (x.size() / 320 + cauda * 50)) : 0;
        std::string r = "{\"id\":" + std::to_string(atol(c[1].c_str()));
        if (whisper_pcm_to_mel(ctx, x.data(), (int) x.size(), fios) != 0 || whisper_lang_auto_detect(ctx, 0, fios, probs.data()) < 0) {
            diz(r + ",\"erro\":\"falhou ao ouvir\"}");
            continue;
        }
        // a chance de não haver fala sai da mesma conta que escolhe o idioma
        double mudo = 0;
        {
            const float * lg = whisper_get_logits(ctx);
            const int nv = whisper_n_vocab(ctx);
            const float mx = *std::max_element(lg, lg + nv);
            double s = 0;
            for (int i = 0; i < nv; i++) s += std::exp((double) lg[i] - mx);
            mudo = std::exp((double) lg[whisper_token_nosp(ctx)] - mx) / s;
        }
        std::string pj;
        struct Cand { int id; double antes, som; };
        std::vector<Cand> cs;
        const double vale = c.size() > 6 && !c[6].empty() ? atof(c[6].c_str()) : 1.0;
        for (const auto & item : separa(c[3], ',')) {
            if (item.empty()) continue;
            const auto par = separa(item, ':');
            const int id = whisper_lang_id(par[0].c_str());
            if (id < 0) continue;
            snprintf(b, sizeof b, "%s\"%s\":%.6g", pj.empty() ? "" : ",", par[0].c_str(), probs[id]);
            pj += b;
            cs.push_back({ id, std::log(par.size() > 1 ? std::max(1e-9, atof(par[1].c_str())) : 1.0), vale * std::log(std::max(1e-5, (double) probs[id])) });
        }
        if (cs.empty()) cs.push_back({ (int) (std::max_element(probs.begin(), probs.end()) - probs.begin()), 0, 0 });
        const auto maior = [&](auto f) { return *std::max_element(cs.begin(), cs.end(), [&](const Cand & p, const Cand & q) { return f(p) < f(q); }); };
        const Cand esperado = maior([](const Cand & q) { return q.antes; }), ouvido = maior([](const Cand & q) { return q.som; });
        int lang = maior([](const Cand & q) { return q.antes + q.som; }).id;
        const int obrigado = c[4].empty() ? -1 : whisper_lang_id(c[4].c_str());
        if (obrigado >= 0) lang = obrigado;
        const double ms_ouvir = ms_desde(t1);

        auto t2 = Relogio::now();
        const double dur = n / 16000.0;
        const int max_fichas = std::min(220, 16 + (int) (12 * dur));
        Escrita e;
        bool escrito = false;
        std::string textos;
        if (obrigado < 0 && esperado.id != ouvido.id && dur >= 1.4) {       // som e memória discordam: escreve nos dois
            const Escrita ea = escreve(ctx, nao, esperado.id, "", max_fichas, fios), eb = escreve(ctx, nao, ouvido.id, "", max_fichas, fios);
            // um dos dois se perdeu (repetição, só pontuação)? acontece no idioma errado e no certo também: não serve de prova
            const bool serve = !ea.laco && !eb.laco && tem_letra(ea.texto) && tem_letra(eb.texto);
            const double pa = serve ? peso_do_texto(ea) : 0, pb = serve ? peso_do_texto(eb) : 0;
            const bool fica = esperado.antes + esperado.som + pa >= ouvido.antes + ouvido.som + pb;
            lang = fica ? esperado.id : ouvido.id;
            e = fica ? ea : eb;
            escrito = true;
            snprintf(b, sizeof b, ",\"textos\":{\"%s\":%.3f,\"%s\":%.3f},\"rival\":", whisper_lang_str(esperado.id), pa, whisper_lang_str(ouvido.id), pb);
            textos = b + json((fica ? eb : ea).texto);
        }
        r += ",\"lang\":" + json(whisper_lang_str(lang)) + ",\"probs\":{" + pj + "}" + textos;
        snprintf(b, sizeof b, ",\"mudo\":%.4f,\"ms_ouvir\":%.0f", mudo, ms_ouvir);
        r += b;
        if (op != 'L') {
            if (!escrito || !c[5].empty()) e = escreve(ctx, nao, lang, c[5], max_fichas, fios);
            bool refeito = false;
            if (e.laco || (e.n > 3 && e.lp < -1.0)) refeito = escreve_de_novo(ctx, x, lang, fios, e);
            r += ",\"texto\":" + json(e.texto);
            snprintf(b, sizeof b, ",\"certeza\":%.3f,\"fichas\":%d,\"refeito\":%s,\"ms_escrever\":%.0f", e.lp, e.n, refeito ? "true" : "false", ms_desde(t2));
            r += b;
        }
        snprintf(b, sizeof b, ",\"ms\":%.0f}", ms_desde(t1));
        diz(r + b);
    }
    whisper_free(ctx);
    return 0;
}
