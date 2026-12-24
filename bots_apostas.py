import os
import requests
from datetime import datetime, timezone
from google import genai

# 1. CHAVES (lidas automaticamente das variáveis de ambiente / GitHub Secrets)
GEMINI_KEY = os.environ["GEMINI_API_KEY"]
FOOTBALL_KEY = os.environ["FOOTBALL_DATA_KEY"]
DISCORD_WEBHOOK = os.environ["DISCORD_WEBHOOK_URL"]
ODDS_API_KEY = os.environ.get("ODDS_API_KEY", "")  # Opcional

ai_client = genai.Client(api_key=GEMINI_KEY)
MODELO = "gemini-2.5-flash"

def obter_jogos_do_dia():
    """Vai buscar os jogos de hoje nas 12 grandes ligas gratuitas (football-data.org)."""
    url = "https://api.football-data.org/v4/matches"
    headers = {"X-Auth-Token": FOOTBALL_KEY}
    resp = requests.get(url, headers=headers, timeout=15)
    resp.raise_for_status()
    dados = resp.json().get("matches", [])
    
    resumo = []
    for m in dados[:10]:  # Limite de 10 jogos para o relatório ser focado
        casa = m["homeTeam"]["name"]
        fora = m["awayTeam"]["name"]
        liga = m["competition"]["name"]
        hora = m["utcDate"][11:16]
        resumo.append(f"- [{liga}] {hora} UTC: {casa} vs {fora}")
    return "\n".join(resumo) if resumo else ""

def obter_odds_reais():
    """Opcional: vai buscar odds 1X2 se a chave da The Odds API estiver configurada."""
    if not ODDS_API_KEY:
        return "Sem chave de odds externa configurada (avaliar apenas probabilidades estimadas)."
    url = f"https://api.the-odds-api.com/v4/sports/soccer_epl/odds/?apiKey={ODDS_API_KEY}&regions=eu&markets=h2h"
    resp = requests.get(url, timeout=15)
    if resp.status_code != 200:
        return "Não foi possível obter odds externas hoje."
    jogos = resp.json()[:5]
    linhas = []
    for j in jogos:
        casa, fora = j["home_team"], j["away_team"]
        if j.get("bookmakers"):
            outcomes = j["bookmakers"][0]["markets"][0]["outcomes"]
            odds_txt = ", ".join([f"{o['name']}: {o['price']}" for o in outcomes])
            linhas.append(f"- {casa} vs {fora} -> {odds_txt}")
    return "\n".join(linhas) if linhas else "Sem odds disponíveis para a liga selecionada."

def chamar_bot(nome, instrucao, contexto):
    resp = ai_client.models.generate_content(
        model=MODELO,
        contents=f"És o {nome} de uma equipa de análise desportiva.\n\n{instrucao}\n\nDados:\n{contexto}"
    )
    return resp.text.strip()

def enviar_discord(mensagem):
    # O Discord tem limite de 2000 caracteres por mensagem
    partes = [mensagem[i:i+1900] for i in range(0, len(mensagem), 1900)]
    for parte in partes:
        requests.post(DISCORD_WEBHOOK, json={"content": parte}, timeout=15)

def main():
    hoje = datetime.now(timezone.utc).strftime("%d/%m/%Y")
    jogos = obter_jogos_do_dia()
    if not jogos:
        enviar_discord(f"**Relatório ({hoje}):** Sem jogos nas ligas principais hoje.")
        return

    odds = obter_odds_reais()
    contexto_base = f"JOGOS DE HOJE ({hoje}):\n{jogos}\n\nODDS DISPONÍVEIS:\n{odds}"

    # Bot 1: Estatístico
    b1 = chamar_bot(
        "Bot Estatístico",
        "Escolhe os 3 jogos mais interessantes e resume o contexto histórico, força das equipas e tendência de golos. Sê curto e direto.",
        contexto_base
    )

    # Bot 2: Odds & Valor
    b2 = chamar_bot(
        "Bot de Odds & Valor",
        "Com base na análise abaixo, aponta os mercados com melhor potencial de valor (ex.: 1X2, Ambas Marcam, Mais de 2.5 Golos) e explica porquê.",
        f"{contexto_base}\n\n[Bot Estatístico]:\n{b1}"
    )

    # Bot 3: Gestor de Risco
    b3 = chamar_bot(
        "Bot de Risco",
        "Critica as sugestões, aponta armadilhas (jogos imprevisíveis, risco de empate, etc.) e dá um nível de confiança (Baixo/Médio/Alto) para cada.",
        f"[Bot Estatístico]:\n{b1}\n\n[Bot de Valor]:\n{b2}"
    )

    # Bot 4: Editor (Relatório Final para o Discord)
    relatorio = chamar_bot(
        "Bot Chefe / Editor",
        "Cria o relatório final diário em português de Portugal, bem formatado para Discord (usa **negrito** e listas curtas), "
        "com: 1) Resumo do dia, 2) Top 3 análises recomendadas (com mercado e nível de confiança), 3) Alerta de risco. "
        "Mantém o texto abaixo de 1700 caracteres.",
        f"Data: {hoje}\n\n[Estatístico]: {b1}\n\n[Valor]: {b2}\n\n[Risco]: {b3}"
    )

    enviar_discord(f"📊 **RELATÓRIO DIÁRIO DE ANÁLISE ({hoje})**\n\n{relatorio}")

if __name__ == "__main__":
    main()
