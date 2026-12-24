import os
import sys
import json
import time
import requests
from datetime import datetime, timezone
from google import genai

GEMINI_KEY = os.environ["GEMINI_API_KEY"].strip()
FOOTBALL_KEY = os.environ["FOOTBALL_DATA_KEY"].strip()
DISCORD_WEBHOOK = os.environ["DISCORD_WEBHOOK_URL"].strip()
ODDS_API_KEY = os.environ.get("ODDS_API_KEY", "").strip()  # Opcional
ai_client = genai.Client(api_key=GEMINI_KEY)
MODELO = "gemini-2.5-flash"

HEADERS_FOOTBALL = {"X-Auth-Token": FOOTBALL_KEY}

LIGAS_ODDS = [
    ("Primeira Liga", "soccer_portugal_primeira_liga"),
    ("Premier League", "soccer_epl"),
    ("La Liga", "soccer_spain_la_liga"),
    ("Serie A", "soccer_italy_serie_a"),
    ("Bundesliga", "soccer_germany_bundesliga"),
    ("Ligue 1", "soccer_france_ligue_one"),
]

def obter_forma_equipa(team_id):
    """Vai buscar os últimos 5 resultados reais de uma equipa (V/E/D e golos)."""
    try:
        url = f"https://api.football-data.org/v4/teams/{team_id}/matches?status=FINISHED&limit=5"
        resp = requests.get(url, headers=HEADERS_FOOTBALL, timeout=10)
        if resp.status_code != 200:
            return "sem dados"
        jogos = resp.json().get("matches", [])
        if not jogos:
            return "sem dados"
        forma = []
        golos_m, golos_s = 0, 0
        for j in jogos:
            casa_id = j["homeTeam"]["id"]
            ft = j.get("score", {}).get("fullTime", {})
            gh, ga = ft.get("home"), ft.get("away")
            if gh is None or ga is None:
                continue
            if casa_id == team_id:
                golos_m += gh
                golos_s += ga
                forma.append("V" if gh > ga else ("E" if gh == ga else "D"))
            else:
                golos_m += ga
                golos_s += gh
                forma.append("V" if ga > gh else ("E" if ga == gh else "D"))
        if not forma:
            return "sem dados"
        return f"{'-'.join(forma)} (GM:{golos_m}/GS:{golos_s})"
    except Exception:
        return "sem dados"

def obter_jogos_do_dia():
    """Vai buscar até 30 jogos de hoje nas 12 grandes ligas + forma real dos primeiros jogos."""
    url = "https://api.football-data.org/v4/matches"
    resp = requests.get(url, headers=HEADERS_FOOTBALL, timeout=15)
    resp.raise_for_status()
    dados = resp.json().get("matches", [])[:30]

    resumo = []
    # Para respeitar o limite gratuito da football-data.org (10 pedidos/min),
    # buscamos a forma detalhada para até 4 equipas (2 jogos) por execução ou com pausa
    for idx, m in enumerate(dados):
        casa = m["homeTeam"]["name"]
        fora = m["awayTeam"]["name"]
        casa_id = m["homeTeam"]["id"]
        fora_id = m["awayTeam"]["id"]
        liga = m["competition"]["name"]
        hora = m["utcDate"][11:16]
        match_id = m["id"]

        linha = f"- [ID:{match_id}] [{liga}] {hora} UTC: {casa} vs {fora}"
        if idx < 4:  # Forma real detalhada nos 4 primeiros jogos (8 pedidos, dentro do limite gratuito)
            f_casa = obter_forma_equipa(casa_id)
            f_fora = obter_forma_equipa(fora_id)
            linha += f" | Forma(últ.5): {casa} [{f_casa}] vs {fora} [{f_fora}]"
            time.sleep(0.3)
        resumo.append(linha)

    return "\n".join(resumo) if resumo else "", dados

def obter_odds_reais():
    """Vai buscar odds 1X2 reais nas 6 principais ligas (incluindo Primeira Liga)."""
    if not ODDS_API_KEY:
        return "Sem chave de odds externa configurada (avaliar apenas probabilidades estimadas)."
    linhas = []
    for nome_liga, codigo_liga in LIGAS_ODDS:
        url = f"https://api.the-odds-api.com/v4/sports/{codigo_liga}/odds/?apiKey={ODDS_API_KEY}&regions=eu&markets=h2h"
        try:
            resp = requests.get(url, timeout=12)
            if resp.status_code != 200:
                continue
            jogos = resp.json()[:6]
            for j in jogos:
                casa, fora = j["home_team"], j["away_team"]
                if j.get("bookmakers"):
                    outcomes = j["bookmakers"][0]["markets"][0]["outcomes"]
                    odds_txt = ", ".join([f"{o['name']}: {o['price']}" for o in outcomes])
                    linhas.append(f"- [{nome_liga}] {casa} vs {fora} -> {odds_txt}")
        except Exception:
            continue
    return "\n".join(linhas) if linhas else "Sem odds disponíveis para as ligas configuradas hoje."

def chamar_bot(nome, instrucao, contexto):
    resp = ai_client.models.generate_content(
        model=MODELO,
        contents=f"És o {nome} de uma equipa de análise desportiva.\n\n{instrucao}\n\nDados:\n{contexto}"
    )
    return resp.text.strip()

def enviar_discord(mensagem):
    partes = [mensagem[i:i+1900] for i in range(0, len(mensagem), 1900)]
    for parte in partes:
        requests.post(DISCORD_WEBHOOK, json={"content": parte}, timeout=15)

def guardar_historico(hoje, jogos_txt, b1_forma, b1_golos, b2, b3, relatorio):
    """Guarda o relatório diário e o trabalho dos 5 bots no ficheiro historico.json."""
    ficheiro = "historico.json"
    dados = {
        "ultima_atualizacao": datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
        "estatisticas": {
            "total_analises": 0,
            "acertos": 0,
            "erros": 0,
            "taxa_acerto": 0
        },
        "bots": {
            "estatistico_forma": b1_forma,
            "estatistico_golos": b1_golos,
            "valor": b2,
            "risco": b3,
            "editor": relatorio
        },
        "historico": []
    }

    if os.path.exists(ficheiro):
        try:
            with open(ficheiro, "r", encoding="utf-8") as f:
                antigo = json.load(f)
                if isinstance(antigo, dict):
                    dados["historico"] = antigo.get("historico", [])
                    dados["estatisticas"] = antigo.get("estatisticas", dados["estatisticas"])
        except Exception:
            pass

    registo = {
        "data": hoje,
        "jogos_analisados": jogos_txt.split("\n") if jogos_txt else [],
        "relatorio": relatorio,
        "resultados_finais": [],
        "estado": "A aguardar resultados"
    }

    dados["historico"] = [h for h in dados["historico"] if h.get("data") != hoje]
    dados["historico"].insert(0, registo)
    dados["historico"] = dados["historico"][:30]
    dados["estatisticas"]["total_analises"] = len(dados["historico"])

    with open(ficheiro, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)

def verificar_resultados_noite():
    """Corre à noite para ir buscar os placares finais do dia e atualizar o historico.json."""
    ficheiro = "historico.json"
    if not os.path.exists(ficheiro):
        print("Sem historico.json para verificar hoje.")
        return

    with open(ficheiro, "r", encoding="utf-8") as f:
        dados = json.load(f)

    hoje = datetime.now(timezone.utc).strftime("%d/%m/%Y")
    url = "https://api.football-data.org/v4/matches?status=FINISHED"
    resp = requests.get(url, headers=HEADERS_FOOTBALL, timeout=15)
    if resp.status_code != 200:
        print("Erro ao obter resultados finais.")
        return

    terminados = resp.json().get("matches", [])
    placares = []
    for m in terminados[:20]:
        casa = m["homeTeam"]["name"]
        fora = m["awayTeam"]["name"]
        ft = m.get("score", {}).get("fullTime", {})
        gh, ga = ft.get("home"), ft.get("away")
        if gh is not None and ga is not None:
            placares.append(f"- {casa} {gh} - {ga} {fora}")

    if not placares:
        return

    resumo_noite = chamar_bot(
        "Bot Auditor de Resultados",
        "Compara o relatório da manhã com os resultados finais reais abaixo. "
        "Indica claramente, em português de Portugal, quais os palpites que deram ACERTOU e quais deram FALHOU, "
        "e devolve no final um pequeno resumo (ex.: 'Saldo do dia: 3 ACERTOS / 1 FALHA'). Sê curto e direto.",
        f"RELATÓRIO DA MANHÃ:\n{dados.get('bots', {}).get('editor', '')}\n\nRESULTADOS FINAIS:\n" + "\n".join(placares)
    )

    for reg in dados.get("historico", []):
        if reg.get("data") == hoje:
            reg["resultados_finais"] = placares
            reg["auditoria"] = resumo_noite
            reg["estado"] = "Verificado"
            break

    dados["ultima_atualizacao"] = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    with open(ficheiro, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)

    enviar_discord(f"🌙 **AUDITORIA DE RESULTADOS ({hoje})**\n\n{resumo_noite}")

def main():
    if "--verificar" in sys.argv:
        verificar_resultados_noite()
        return

    hoje = datetime.now(timezone.utc).strftime("%d/%m/%Y")
    jogos_txt, _ = obter_jogos_do_dia()
    if not jogos_txt:
        enviar_discord(f"**Relatório ({hoje}):** Sem jogos nas ligas principais hoje.")
        return

    odds = obter_odds_reais()
    contexto_base = f"JOGOS DE HOJE ({hoje}):\n{jogos_txt}\n\nODDS REAIS DISPONÍVEIS (6 LIGAS):\n{odds}"

    # Bot 1A: Estatístico de Forma & Resultados
    b1_forma = chamar_bot(
        "Bot Estatístico (Forma & Resultados)",
        "Escolhe os jogos mais interessantes do dia (mínimo 2, máximo 6, conforme os jogos disponíveis). "
        "Usa os dados reais de forma (últimos 5 jogos) quando disponíveis e foca-te no desempenho casa vs. fora, classificação e confronto direto para 1X2 / Dupla Hipótese. Sê curto e direto.",
        contexto_base
    )

    # Bot 1B: Estatístico de Golos & Mercados
    b1_golos = chamar_bot(
        "Bot Estatístico (Golos & Mercados)",
        "Sobre os jogos abaixo, analisa exclusivamente o potencial de golos: média de golos marcados/sofridos (usa os GM/GS reais quando disponíveis), "
        "tendência para Mais/Menos de 2.5 golos e Ambas Marcam (BTTS). Sê curto e direto.",
        f"{contexto_base}\n\n[Bot Estatístico - Forma]:\n{b1_forma}"
    )

    # Bot 2: Odds & Valor
    b2 = chamar_bot(
        "Bot de Odds & Valor",
        "Cruza a análise de Forma/Resultados com a análise de Golos e as odds reais disponíveis (incluindo Primeira Liga e ligas top). "
        "Aponta os mercados com melhor potencial de valor e sugere como combiná-los numa múltipla (de 2 até 6 jogos).",
        f"{contexto_base}\n\n[Bot Estatístico - Forma]:\n{b1_forma}\n\n[Bot Estatístico - Golos]:\n{b1_golos}"
    )

    # Bot 3: Gestor de Risco
    b3 = chamar_bot(
        "Bot de Risco",
        "Critica as sugestões, aponta armadilhas (jogos imprevisíveis, risco de empate, etc.) e dá um nível de confiança (Baixo/Médio/Alto) para cada. "
        "Se sugerires uma múltipla, podes ir de 2 até ao máximo de 6 jogos, mas avisa claramente como o risco aumenta a cada jogo extra.",
        f"[Estatístico - Forma]:\n{b1_forma}\n\n[Estatístico - Golos]:\n{b1_golos}\n\n[Bot de Valor]:\n{b2}"
    )

    # Bot 4: Editor (Relatório Final para o Discord)
    relatorio = chamar_bot(
        "Bot Chefe / Editor",
        "Cria o relatório final diário em português de Portugal, bem formatado para Discord (usa **negrito** e listas curtas), "
        "com: 1) Resumo do dia, 2) Até 6 análises recomendadas (com mercado, odd se existir e nível de confiança), "
        "3) Sugestão de Múltipla (de 2 até 6 jogos no máximo, escolhidos consoante o risco), 4) Alerta de risco. "
        "Mantém o texto abaixo de 1850 caracteres.",
        f"Data: {hoje}\n\n[Forma]: {b1_forma}\n\n[Golos]: {b1_golos}\n\n[Valor]: {b2}\n\n[Risco]: {b3}"
    )

    guardar_historico(hoje, jogos_txt, b1_forma, b1_golos, b2, b3, relatorio)
    enviar_discord(f"📊 **RELATÓRIO DIÁRIO DE ANÁLISE ({hoje})**\n\n{relatorio}")

if __name__ == "__main__":
    main()
