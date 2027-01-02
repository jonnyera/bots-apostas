import os
import re
import json
import time
import datetime
import urllib.request
from google import genai

# ==============================================================================
# 1. CONFIGURAÇÃO E CHAVES (lidas dos Secrets do GitHub Actions)
# ==============================================================================
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
FOOTBALL_API_KEY = os.environ.get("FOOTBALL_API_KEY", "").strip()
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
MODO = os.environ.get("MODO", "analise").strip().lower()  # "analise" (09:00) ou "auditoria" (08:30)

HISTORICO_FILE = "historico.json"

client = genai.Client(api_key=GEMINI_API_KEY)
MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-2.5-flash"]

LIGAS_PRINCIPAIS = {
    "PL": "Premier League",
    "ELC": "Championship",
    "PD": "La Liga",
    "SA": "Serie A",
    "BL1": "Bundesliga",
    "FL1": "Ligue 1",
    "PPL": "Primeira Liga",
    "DED": "Eredivisie",
    "CL": "Champions League",
    "BSA": "Brasileirão Série A",
}

# ==============================================================================
# 2. FUNÇÕES AUXILIARES (API, CLASSIFICAÇÕES, HISTÓRICO, JSON E DISCORD)
# ==============================================================================
def estrutura_base_historico():
    return {
        "ultima_atualizacao": "",
        "estatisticas": {
            "total_multiplas": 0,
            "greens_multipla": 0,
            "reds_multipla": 0,
            "taxa_acerto_multipla": 0,
            "total_jogos": 0,
            "greens_jogos": 0,
            "reds_jogos": 0,
            "taxa_acerto_jogos": 0,
        },
        "desempenho_bots": {
            "estatistico_forma": {"acertos": 0, "total": 0, "score": 0},
            "estatistico_golos": {"acertos": 0, "total": 0, "score": 0},
            "valor": {"acertos": 0, "total": 0, "score": 0},
            "risco": {"acertos": 0, "total": 0, "score": 0},
        },
        "licoes_aprendidas": [],
        "bots": {},
        "historico": [],
    }


def carregar_historico():
    if os.path.exists(HISTORICO_FILE):
        try:
            with open(HISTORICO_FILE, "r", encoding="utf-8") as f:
                dados = json.load(f)
            base = estrutura_base_historico()
            for k, v in base.items():
                dados.setdefault(k, v)
            for k, v in base["estatisticas"].items():
                dados["estatisticas"].setdefault(k, v)
            for k, v in base["desempenho_bots"].items():
                dados["desempenho_bots"].setdefault(k, v)
            return dados
        except Exception:
            pass
    return estrutura_base_historico()


def guardar_historico(dados):
    with open(HISTORICO_FILE, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)


def enviar_discord(mensagem):
    if not DISCORD_WEBHOOK_URL:
        print("Aviso: DISCORD_WEBHOOK_URL não configurado.")
        return

    partes = [mensagem[i : i + 1850] for i in range(0, len(mensagem), 1850)]
    for idx, parte in enumerate(partes):
        payload = json.dumps({"content": parte}).encode("utf-8")
        req = urllib.request.Request(
            DISCORD_WEBHOOK_URL,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "BotsApostas/2.4"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                resp.read()
        except Exception as e:
            print(f"Erro ao enviar parte {idx + 1} para o Discord: {e}")
        time.sleep(1)


def obter_jogos_do_dia(data_str, tentativas=4):
    if not FOOTBALL_API_KEY:
        print("Aviso: FOOTBALL_API_KEY não configurada.")
        return []

    url = f"https://api.football-data.org/v4/matches?date={data_str}"
    for tentativa in range(1, tentativas + 1):
        req = urllib.request.Request(url, headers={"X-Auth-Token": FOOTBALL_API_KEY})
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                matches = data.get("matches", [])
                filtrados = [
                    m for m in matches if m.get("competition", {}).get("code") in LIGAS_PRINCIPAIS
                ]
                print(f"API ({data_str}): {len(matches)} totais | {len(filtrados)} ligas principais")
                if not filtrados and matches:
                    return matches[:15]
                return filtrados[:30]
        except Exception as e:
            print(f"Erro ao obter jogos (tentativa {tentativa}/{tentativas}): {e}")
            if tentativa < tentativas:
                espera = 10 * tentativa
                print(f"A aguardar {espera}s antes de tentar novamente...")
                time.sleep(espera)
    return []


def obter_classificacoes(codigos_ligas):
    """Obtém a tabela classificativa atual (posição, pontos, V-E-D, golos, forma) para as ligas do dia."""
    tabelas = {}
    if not FOOTBALL_API_KEY:
        return tabelas

    for codigo in codigos_ligas:
        if codigo not in LIGAS_PRINCIPAIS:
            continue
        url = f"https://api.football-data.org/v4/competitions/{codigo}/standings"
        req = urllib.request.Request(url, headers={"X-Auth-Token": FOOTBALL_API_KEY})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                standings = data.get("standings", [])
                # Usa a tabela TOTAL (ou a primeira disponível)
                total_obj = next((s for s in standings if s.get("type") == "TOTAL"), None)
                if not total_obj and standings:
                    total_obj = standings[0]
                if not total_obj:
                    continue

                mapa_equipas = {}
                for row in total_obj.get("table", []):
                    team_id = row.get("team", {}).get("id")
                    if not team_id:
                        continue
                    pos = row.get("position", "?")
                    pts = row.get("points", 0)
                    v = row.get("won", 0)
                    e = row.get("draw", 0)
                    d = row.get("lost", 0)
                    gm = row.get("goalsFor", 0)
                    gs = row.get("goalsAgainst", 0)
                    forma = row.get("form") or ""
                    forma_txt = f" | Forma: {forma}" if forma else ""
                    mapa_equipas[team_id] = f"{pos}.º ({pts} pts, {v}V-{e}E-{d}D, {gm}:{gs} golos{forma_txt})"

                tabelas[codigo] = mapa_equipas
                print(f"Classificação obtida para {codigo}: {len(mapa_equipas)} equipas")
        except Exception as e:
            print(f"Aviso: não foi possível obter classificação de {codigo} ({e}).")
        time.sleep(1.5)  # respeita o limite de pedidos da API gratuita
    return tabelas


def chamar_bot(prompt, tentativas=3):
    """Chama o Gemini com retry e modelo de reserva. Devolve None se falhar tudo."""
    for modelo in MODELOS_GEMINI:
        for tentativa in range(1, tentativas + 1):
            try:
                resp = client.models.generate_content(
                    model=modelo,
                    contents=prompt,
                )
                texto = (resp.text or "").strip()
                if texto:
                    return texto
            except Exception as e:
                print(f"Erro no modelo {modelo} (tentativa {tentativa}/{tentativas}): {e}")
                if tentativa < tentativas:
                    time.sleep(10 * tentativa)
        print(f"A tentar modelo de reserva após falha em {modelo}...")
    return None


def extrair_json(texto):
    if not texto:
        return None
    try:
        match = re.search(r"\{.*\}", texto, re.DOTALL)
        if match:
            return json.loads(match.group(0))
    except Exception as e:
        print(f"Falha ao extrair JSON: {e}")
    return None


def formatar_licoes(hist):
    licoes = hist.get("licoes_aprendidas", [])[-10:]
    if not licoes:
        return "Sem aprendizagens anteriores ainda. Segue a análise estatística normal."
    return (
        "Usa estas notas como CONTEXTO (nunca como proibição absoluta — analisa sempre o adversário e o momento de cada jogo):\n"
        + "\n".join([f"- {l}" for l in licoes])
    )


# ==============================================================================
# 3. ROTINA DA MANHÃ — OS 5 BOTS COM AUTO-APRENDIZAGEM CONTEXTUAL (09:00 UTC)
# ==============================================================================
def executar_analise_diaria():
    hoje = datetime.date.today()
    data_iso = hoje.strftime("%Y-%m-%d")
    data_pt = hoje.strftime("%d/%m/%Y")

    hist = carregar_historico()
    licoes_txt = formatar_licoes(hist)

    jogos = obter_jogos_do_dia(data_iso)
    if not jogos:
        msg = f"⚠️ **Relatório ({data_pt}):** Sem jogos disponíveis na API hoje (ou erro temporário após várias tentativas)."
        enviar_discord(msg)
        hist["ultima_atualizacao"] = f"{data_pt} — Sem jogos nas ligas principais"
        guardar_historico(hist)
        return

    # Buscar classificações reais apenas das ligas que têm jogos hoje
    codigos_ligas_hoje = sorted(
        {j.get("competition", {}).get("code") for j in jogos if j.get("competition", {}).get("code") in LIGAS_PRINCIPAIS}
    )
    classificacoes = obter_classificacoes(codigos_ligas_hoje)

    linhas_jogos = []
    for j in jogos:
        cod_liga = j.get("competition", {}).get("code")
        nome_liga = LIGAS_PRINCIPAIS.get(cod_liga, j.get("competition", {}).get("name", "Liga"))
        casa_nome = j["homeTeam"]["name"]
        fora_nome = j["awayTeam"]["name"]
        casa_id = j["homeTeam"].get("id")
        fora_id = j["awayTeam"].get("id")
        hora = j["utcDate"][11:16]

        tabela_liga = classificacoes.get(cod_liga, {})
        info_casa = tabela_liga.get(casa_id)
        info_fora = tabela_liga.get(fora_id)

        linha = f"- {nome_liga}: {casa_nome} vs {fora_nome} ({hora} UTC)"
        if info_casa or info_fora:
            linha += f"\n  • Casa [{casa_nome}]: {info_casa or 'sem dados'}"
            linha += f"\n  • Fora [{fora_nome}]: {info_fora or 'sem dados'}"
        linhas_jogos.append(linha)

    lista_jogos_txt = "\n".join(linhas_jogos)

    # 1. Bot Estatístico (Forma)
    prompt_forma = f"""
És o Bot Estatístico (Forma), especialista no mercado 1X2 e Dupla Hipótese.
APRENDIZAGENS ANTERIORES (Greens e Reds — usa como contexto, não como proibição):
{licoes_txt}

REGRA DE OURO: Analisa EXCLUSIVAMENTE os jogos listados abaixo para hoje ({data_pt}). É PROIBIDO inventar jogos fora desta lista.
Usa SEMPRE os dados REAIS da época atual fornecidos abaixo (posição na tabela, pontos, V-E-D, golos marcados:sofridos e forma recente). NÃO te guies apenas pela fama histórica do nome da equipa.
{lista_jogos_txt}

REGRAS OBRIGATÓRIAS:
1. OBRIGATÓRIO: Analisa e lista TODOS os jogos fornecidos para hoje, sem excluir nenhum jogo (quem seleciona os melhores para a múltipla é o Bot de Valor).
2. Foca-te no mercado 1X2 (Vitória Casa, Empate ou Vitória Fora).
3. Usa Dupla Hipótese (1X ou X2) APENAS quando considerares que existe um risco real e evidente de empate (ex.: equipa superior a jogar fora num campo difícil ou jogo muito equilibrado). Não uses Dupla Hipótese por defeito em jogos com favorito claro.
4. Formato curto (1 linha por jogo):
- [Casa vs Fora] — [Leitura: Vitória de X / Empate / Dupla Hipótese (1X/X2)] — [justificação curta baseada na tabela/forma real]
"""
    res_forma = chamar_bot(prompt_forma)
    if not res_forma:
        enviar_discord(f"⚠️ **Relatório ({data_pt}):** Falha temporária no Gemini (erro 503) no Bot de Forma. Sem relatório hoje para evitar jogos inventados.")
        return
    time.sleep(3)

    # 2. Bot Estatístico (Golos)
    prompt_golos = f"""
És o Bot Estatístico (Golos), especialista em mercados de golos.
APRENDIZAGENS ANTERIORES (Greens e Reds — usa como contexto, não como proibição):
{licoes_txt}

REGRA DE OURO: Analisa EXCLUSIVAMENTE os jogos listados abaixo para hoje ({data_pt}). É PROIBIDO inventar jogos fora desta lista.
Usa os dados REAIS de golos marcados e sofridos de cada equipa fornecidos abaixo para estimar o ritmo do jogo.
{lista_jogos_txt}

REGRAS OBRIGATÓRIAS:
1. PROIBIDO escolher "Mais de 2.5" para todos os jogos.
2. Avalia TODAS as linhas: Mais/Menos 0.5, 1.5, 2.5 e 3.5 golos.
3. Escolhe os jogos com melhor relação risco/retorno.
4. Formato curto (1 linha por jogo):
- [Casa vs Fora] — [Linha exata: Mais/Menos 0.5/1.5/2.5/3.5] | BTTS: [Sim/Não]
"""
    res_golos = chamar_bot(prompt_golos)
    if not res_golos:
        enviar_discord(f"⚠️ **Relatório ({data_pt}):** Falha temporária no Gemini (erro 503) no Bot de Golos. Sem relatório hoje para evitar jogos inventados.")
        return
    time.sleep(3)

    # 3. Bot de Valor — 1 ÚNICA MÚLTIPLA FINAL (1 MERCADO POR JOGO)
    prompt_valor = f"""
És o Bot de Valor. NÃO fales de odds nem inventes valores de odds.
APRENDIZAGENS ANTERIORES (Greens e Reds — usa como contexto, não como proibição):
{licoes_txt}

REGRAS DE OURO:
1. Usa EXCLUSIVAMENTE os jogos que estão nas análises abaixo. É PROIBIDO inventar jogos fora desta lista.
2. Constrói APENAS 1 ÚNICA MÚLTIPLA FINAL (entre 2 e 6 jogos, conforme os jogos disponíveis) escolhendo puramente pela QUALIDADE e CONFIANÇA estatística.
3. NÃO és obrigado a misturar Forma e Golos — usa só o que for melhor.
4. **OBRIGATÓRIO PARA [Golos]:** Escolhe APENAS 1 mercado por jogo — OU a linha de golos (ex.: "Menos de 2.5 golos") OU o BTTS (ex.: "Ambas Marcam: Não"). NUNCA metas os dois mercados juntos no mesmo jogo (PROIBIDO escrever "| BTTS: ..." na múltipla final).
5. Indica para cada jogo: nome do jogo, mercado exato (apenas 1) e [Forma] ou [Golos].

--- FORMA ---
{res_forma}

--- GOLOS ---
{res_golos}
"""
    res_valor = chamar_bot(prompt_valor)
    if not res_valor:
        enviar_discord(f"⚠️ **Relatório ({data_pt}):** Falha temporária no Gemini (erro 503) no Bot de Valor. Sem relatório hoje para evitar jogos inventados.")
        return
    time.sleep(3)

    # 4. Bot de Gestão de Risco
    prompt_risco = f"""
És o Bot de Gestão de Risco (com poder de ajuste e gestão de stake).
APRENDIZAGENS ANTERIORES (Greens e Reds — usa como contexto, não como proibição):
{licoes_txt}

Revê a múltipla abaixo (NÃO inventes jogos novos):
1. Tens permissão TOTAL para alterar, proteger (ex.: passar de Vitória seca para Dupla Hipótese 1X/X2, ou Mais de 2.5 -> Mais de 1.5 / Menos de 3.5) ou remover quantos jogos forem necessários da múltipla (pode ser 1, 2, 3 ou mais jogos).
2. Avalia CADA jogo da múltipla individualmente. Não te limites a ajustar apenas um jogo por hábito; se houver vários jogos-armadilha ou arriscados, ajusta-os todos ou remove os piores para proteger a banca.
3. Garante que cada jogo tem APENAS 1 único mercado (ex.: se algum jogo tiver golos + BTTS juntos, mantém apenas o mais seguro).
4. Devolve a **Múltipla Final Ajustada**.
5. No fim, escreve:
  - Nível de Confiança: [Baixa / Média / Alta]
  - Stake Recomendada: [0.5u / 1u / 1.5u]
  - Ajuste feito: [1 frase curta explicando todos os ajustes feitos, ou "Nenhum ajuste necessário"]

{res_valor}
"""
    res_risco = chamar_bot(prompt_risco)
    if not res_risco:
        enviar_discord(f"⚠️ **Relatório ({data_pt}):** Falha temporária no Gemini (erro 503) no Bot de Risco. Sem relatório hoje para evitar jogos inventados.")
        return
    time.sleep(3)

    # 5. Bot Editor (Chefe)
    prompt_editor = f"""
És o Bot Editor (Chefe).
Monta o relatório final curto e executivo para o Discord em Português de Portugal (data: {data_pt}). NÃO menciones odds.
Mantém o texto com MENOS de 1700 caracteres. É PROIBIDO inventar jogos fora do texto abaixo.
Cada jogo da lista deve ter APENAS 1 mercado (nunca coloques "| BTTS:" junto com uma linha de golos).
Em vez de escreveres "1X2 (Vitória de X)", escreve de forma limpa apenas "Vitória de X".

Estrutura OBRIGATÓRIA:
### 1. 🏆 A Melhor Múltipla do Dia (Final Ajustada)
(lista apenas os jogos, 1 mercado exato já ajustado e [Forma] ou [Golos])

### 2. 🛡️ Avaliação do Bot de Risco
(nível de confiança + stake recomendada + ajuste feito)

--- MÚLTIPLA E AJUSTES DO RISCO ---
{res_risco}
"""
    res_editor = chamar_bot(prompt_editor)
    if not res_editor:
        enviar_discord(f"⚠️ **Relatório ({data_pt}):** Falha temporária no Gemini (erro 503) no Bot Editor. Sem relatório hoje para evitar jogos inventados.")
        return

    hist["ultima_atualizacao"] = f"{data_pt} — Relatório enviado ({len(jogos)} jogos)"
    hist["bots"] = {
        "estatistico_forma": res_forma,
        "estatistico_golos": res_golos,
        "valor": res_valor,
        "risco": res_risco,
        "editor": res_editor,
    }

    # Evitar duplicados no mesmo dia: remove qualquer entrada anterior com a mesma data
    hist["historico"] = [i for i in hist.get("historico", []) if i.get("data") != data_pt]
    hist["historico"].insert(
        0,
        {
            "data": data_pt,
            "relatorio": res_editor,
            "auditoria": "A aguardar auditoria da manhã seguinte (08:30 UTC)",
            "estado": "A aguardar",
            "resultado_multipla": None,
            "jogos_avaliados": [],
            "stake": None,
            "retorno": None,
            "lucro": None,
        },
    )
    guardar_historico(hist)

    enviar_discord(f"📊 **Relatório Diário ({data_pt})**\n\n{res_editor}")


# ==============================================================================
# 4. ROTINA DE AUDITORIA — ONTEM + SCORE DOS BOTS + APRENDIZAGEM (08:30 UTC)
# ==============================================================================
def executar_auditoria_matinal():
    alvo = datetime.date.today() - datetime.timedelta(days=1)
    data_iso = alvo.strftime("%Y-%m-%d")
    data_pt = alvo.strftime("%d/%m/%Y")

    jogos = obter_jogos_do_dia(data_iso)
    if not jogos:
        msg = f"⚠️ **Auditoria ({data_pt}):** Não foi possível obter os resultados na API (erro temporário após várias tentativas)."
        print(msg)
        enviar_discord(msg)
        return

    resultados_txt = "\n".join(
        [
            f"- {j['homeTeam']['name']} {j['score']['fullTime']['home']} - "
            f"{j['score']['fullTime']['away']} {j['awayTeam']['name']} ({j['status']})"
            for j in jogos
        ]
    )

    hist = carregar_historico()
    entrada_dia = next((i for i in hist.get("historico", []) if i.get("data") == data_pt), None)
    if not entrada_dia:
        print(f"Sem relatório guardado para {data_pt}.")
        return

    relatorio_dia = entrada_dia.get("relatorio", "")

    prompt_auditor = f"""
És o Bot Auditor com função de auto-aprendizagem contextual.
Compara a múltipla de {data_pt} com os resultados finais abaixo.

REGRAS OBRIGATÓRIAS:
- ESCREVE TUDO (incluindo "resumo_discord" e "licao_aprendida") ESTRITAMENTE EM PORTUGUÊS DE PORTUGAL (PT-PT). PROIBIDO escrever em inglês.
- Se algum jogo estiver com "None - None" ou estado diferente de FINISHED, marca como "PENDENTE" (NÃO digas que foi adiado).
- Devolve APENAS um objeto JSON válido com esta estrutura exata (sem texto fora do JSON):
{{
  "resultado_multipla": "GREEN" | "RED" | "PENDENTE",
  "resumo_discord": "Texto curto em PT-PT com Greens, Reds, Pendentes e 1 frase de balanço.",
  "jogos": [
    {{"jogo": "Equipa A vs Equipa B", "mercado": "...", "origem": "Forma" | "Golos", "placar": "X-Y", "estado": "GREEN" | "RED" | "PENDENTE"}}
  ],
  "desempenho_bots": {{
    "estatistico_forma": {{"acertos": 0, "total": 0}},
    "estatistico_golos": {{"acertos": 0, "total": 0}},
    "valor": {{"acertos": 0, "total": 0}},
    "risco": {{"acertos": 0, "total": 0}}
  }},
  "licao_aprendida": "1 frase curta e contextual EM PORTUGUÊS DE PORTUGAL sobre o que correu MAL (e porquê naquele tipo de jogo) OU o que correu BEM (padrão a repetir). Nunca proíbas uma equipa ou mercado de forma absoluta."
}}

--- RELATÓRIO ({data_pt}) ---
{relatorio_dia}

--- RESULTADOS FINAIS ---
{resultados_txt}
"""
    bruto = chamar_bot(prompt_auditor)
    if not bruto:
        enviar_discord(f"⚠️ **Auditoria ({data_pt}):** Falha temporária no Gemini (erro 503). Tenta re-executar mais tarde.")
        return

    dados = extrair_json(bruto)

    if dados:
        res_multipla = dados.get("resultado_multipla", "PENDENTE")
        resumo = dados.get("resumo_discord", bruto)
        licao = dados.get("licao_aprendida", "").strip()

        entrada_dia["auditoria"] = resumo
        entrada_dia["estado"] = "Verificado" if res_multipla in ("GREEN", "RED") else "Pendente"
        entrada_dia["resultado_multipla"] = res_multipla
        entrada_dia["jogos_avaliados"] = dados.get("jogos", [])

        # Atualizar estatísticas globais
        est = hist["estatisticas"]
        if res_multipla in ("GREEN", "RED"):
            est["total_multiplas"] += 1
            if res_multipla == "GREEN":
                est["greens_multipla"] += 1
            else:
                est["reds_multipla"] += 1
            est["taxa_acerto_multipla"] = round(
                (est["greens_multipla"] / est["total_multiplas"]) * 100, 1
            )

        for j in dados.get("jogos", []):
            if j.get("estado") in ("GREEN", "RED"):
                est["total_jogos"] += 1
                if j.get("estado") == "GREEN":
                    est["greens_jogos"] += 1
                else:
                    est["reds_jogos"] += 1
        if est["total_jogos"] > 0:
            est["taxa_acerto_jogos"] = round((est["greens_jogos"] / est["total_jogos"]) * 100, 1)

        # Atualizar score de cada bot (0 a 100%)
        db = hist["desempenho_bots"]
        for bot_nome, vals in dados.get("desempenho_bots", {}).items():
            if bot_nome in db and bot_nome != "valor":
                db[bot_nome]["acertos"] += int(vals.get("acertos", 0))
                db[bot_nome]["total"] += int(vals.get("total", 0))
                if db[bot_nome]["total"] > 0:
                    db[bot_nome]["score"] = round(
                        (db[bot_nome]["acertos"] / db[bot_nome]["total"]) * 100
                    )

        # Garantir que o Bot de Valor é sempre avaliado com base nos jogos da múltipla final
        jogos_auditados = dados.get("jogos", [])
        acertos_valor = sum(1 for j in jogos_auditados if j.get("estado") == "GREEN")
        total_valor = sum(1 for j in jogos_auditados if j.get("estado") in ("GREEN", "RED"))
        if total_valor > 0:
            db["valor"]["acertos"] += acertos_valor
            db["valor"]["total"] += total_valor
            db["valor"]["score"] = round((db["valor"]["acertos"] / db["valor"]["total"]) * 100)

        # Guardar aprendizagem contextual (Greens e Reds)
        if licao:
            hist["licoes_aprendidas"].append(f"[{data_pt}] {licao}")
            hist["licoes_aprendidas"] = hist["licoes_aprendidas"][-15:]

        msg_discord = f"🧾 **Auditoria de {data_pt} — {res_multipla}**\n\n{resumo}"
        if licao:
            msg_discord += f"\n\n🧠 **Aprendizagem do dia:** {licao}"
    else:
        entrada_dia["auditoria"] = bruto
        entrada_dia["estado"] = "Verificado"
        msg_discord = f"🧾 **Auditoria de {data_pt}**\n\n{bruto}"

    hist["ultima_atualizacao"] = f"{data_pt} — Auditoria concluída"
    guardar_historico(hist)
    enviar_discord(msg_discord)


if __name__ == "__main__":
    if MODO == "auditoria":
        executar_auditoria_matinal()
    else:
        executar_analise_diaria()
