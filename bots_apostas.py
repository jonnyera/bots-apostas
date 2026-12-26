import os
import json
import time
import datetime
import urllib.request
import urllib.error
from google import genai

# ==============================================================================
# 1. CONFIGURAÇÃO E CHAVES (lidas dos Secrets do GitHub Actions)
# ==============================================================================
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
FOOTBALL_API_KEY = os.environ.get("FOOTBALL_API_KEY", "").strip()
ODDS_API_KEY = os.environ.get("ODDS_API_KEY", "").strip()
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
MODO = os.environ.get("MODO", "analise").strip().lower()  # "analise" (09:00) ou "auditoria" (23:30)

HISTORICO_FILE = "historico.json"

client = genai.Client(api_key=GEMINI_API_KEY)
MODELO_GEMINI = "gemini-3.5-flash-lite"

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
}

# ==============================================================================
# 2. FUNÇÕES AUXILIARES (API, HISTÓRICO E DISCORD)
# ==============================================================================
def carregar_historico():
    if os.path.exists(HISTORICO_FILE):
        try:
            with open(HISTORICO_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "ultima_atualizacao": "",
        "estatisticas": {"total_analises": 0, "acertos": 0, "erros": 0, "taxa_acerto": 0},
        "bots": {},
        "historico": [],
    }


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
            headers={"Content-Type": "application/json", "User-Agent": "BotsApostas/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                resp.read()
        except Exception as e:
            print(f"Erro ao enviar parte {idx + 1} para o Discord: {e}")
        time.sleep(1)


def obter_jogos_do_dia(data_str):
    if not FOOTBALL_API_KEY:
        print("Aviso: FOOTBALL_API_KEY não configurada.")
        return []

    data_fim = (datetime.date.fromisoformat(data_str) + datetime.timedelta(days=2)).strftime("%Y-%m-%d")
    url = f"https://api.football-data.org/v4/matches?dateFrom={data_str}&dateTo={data_fim}"
    req = urllib.request.Request(url, headers={"X-Auth-Token": FOOTBALL_API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            matches = data.get("matches", [])
            codigos_disponiveis = sorted(
                set(m.get("competition", {}).get("code", "?") for m in matches)
            )
            print(f"API ({data_str} a {data_fim}): {len(matches)} jogos totais. Ligas: {codigos_disponiveis}")

            filtrados = [
                m for m in matches if m.get("competition", {}).get("code") in LIGAS_PRINCIPAIS
            ]
            print(f"Jogos após filtro LIGAS_PRINCIPAIS: {len(filtrados)}")

            if not filtrados and matches:
                print("Sem jogos nas ligas principais; a usar fallback com jogos disponíveis na API.")
                return matches[:15]

            return filtrados[:30]
    except Exception as e:
        print(f"Erro ao obter jogos: {e}")
        return []


def chamar_bot(prompt, tentativas=3):
    for tentativa in range(1, tentativas + 1):
        try:
            resp = client.models.generate_content(
                model=MODELO_GEMINI,
                contents=prompt,
            )
            return resp.text.strip()
        except Exception as e:
            print(f"Erro no bot (tentativa {tentativa}/{tentativas}): {e}")
            if tentativa < tentativas:
                espera = 5 * tentativa
                print(f"A aguardar {espera}s antes de tentar novamente...")
                time.sleep(espera)
            else:
                return f"Erro ao executar bot após {tentativas} tentativas: {e}"


# ==============================================================================
# 3. ROTINA DA MANHÃ — OS 5 BOTS (09:00 UTC)
# ==============================================================================
def executar_analise_diaria():
    hoje = datetime.date.today()
    data_iso = hoje.strftime("%Y-%m-%d")
    data_pt = hoje.strftime("%d/%m/%Y")

    jogos = obter_jogos_do_dia(data_iso)
    if not jogos:
        msg = f"**Relatório ({data_pt}):** Sem jogos disponíveis na API hoje."
        enviar_discord(msg)
        hist = carregar_historico()
        hist["ultima_atualizacao"] = f"{data_pt} — Sem jogos nas ligas principais"
        guardar_historico(hist)
        return

    lista_jogos_txt = "\n".join(
        [
            f"- {LIGAS_PRINCIPAIS.get(j.get('competition', {}).get('code'), j.get('competition', {}).get('name', 'Liga'))}: "
            f"{j['homeTeam']['name']} vs {j['awayTeam']['name']} ({j['utcDate'][0:10]} {j['utcDate'][11:16]} UTC)"
            for j in jogos
        ]
    )

    # 1. Bot Estatístico (Forma)
    prompt_forma = f"""
És o Bot Estatístico (Forma), especialista no mercado 1X2 e Dupla Hipótese.
Analisa os jogos abaixo considerando força relativa, fator casa/fora e consistência recente:

{lista_jogos_txt}

Seleciona os 8 jogos com maior confiança estatística e indica a tua leitura (1X2 ou Dupla Hipótese) em 1 linha curta por jogo.
"""
    res_forma = chamar_bot(prompt_forma)
    time.sleep(3)

    # 2. Bot Estatístico (Golos) — OBRIGADO A VARIAR AS LINHAS (0.5, 1.5, 2.5, 3.5)
    prompt_golos = f"""
És o Bot Estatístico (Golos), especialista em mercados de golos.
Analisa os jogos abaixo usando expectativas de golos (GM/GS) e perfil ofensivo/defensivo:

{lista_jogos_txt}

REGRAS OBRIGATÓRIAS:
1. PROIBIDO escolher "Mais de 2.5" para todos os jogos.
2. Avalia TODAS as linhas: Mais/Menos 0.5, 1.5, 2.5 e 3.5 golos (usa linhas como Mais de 1.5, Menos de 3.5, Menos de 2.5 ou Mais de 3.5 quando fizerem mais sentido para o perfil do jogo).
3. Escolhe os 8 jogos com melhor relação risco/retorno.
4. Formato curto (1 linha por jogo):
- [Casa vs Fora] — [Linha exata: Mais/Menos 0.5/1.5/2.5/3.5] | BTTS: [Sim/Não]
"""
    res_golos = chamar_bot(prompt_golos)
    time.sleep(3)

    # 3. Bot de Valor / Odds — 1 ÚNICA MÚLTIPLA FINAL (SEM FORÇAR MISTURA)
    prompt_valor = f"""
És o Bot de Valor / Odds.
Com base nas análises dos dois bots (Forma e Golos), constrói APENAS 1 ÚNICA MÚLTIPLA FINAL (entre 3 e 6 jogos) escolhendo puramente pela QUALIDADE e CONFIANÇA estatística.

REGRAS:
- NÃO és obrigado a misturar os dois bots: se as melhores escolhas forem só de Forma, usa só Forma; se forem só de Golos, usa só Golos; se o melhor for misturar, mistura.
- Indica para cada jogo: nome do jogo, mercado exato e [Forma] ou [Golos].

--- FORMA ---
{res_forma}

--- GOLOS ---
{res_golos}
"""
    res_valor = chamar_bot(prompt_valor)
    time.sleep(3)

    # 4. Bot de Gestão de Risco — PODE AJUSTAR A LINHA OU REMOVER O JOGO
    prompt_risco = f"""
És o Bot de Gestão de Risco (com poder de ajuste).
Revê a múltipla abaixo:
1. Se encontrares algum jogo-armadilha, **NÃO o deixes igual**:
   - Ajusta o mercado para uma opção mais segura (ex.: mudar "Mais de 2.5" para "Mais de 1.5" ou "Menos de 3.5"/"Menos de 1.5", ou mudar Vitória seca para Dupla Hipótese 1X/X2), OU remove o jogo da múltipla se continuar arriscado.
2. Devolve a **Múltipla Final Ajustada**.
3. No fim, escreve em 2 linhas:
   - Nível de Confiança: [Baixa / Média / Alta]
   - Ajuste feito: [explica em 1 frase curta que jogo foi ajustado/removido e porquê, ou "Nenhum ajuste necessário"]

{res_valor}
"""
    res_risco = chamar_bot(prompt_risco)
    time.sleep(3)

    # 5. Bot Editor (Chefe)
    prompt_editor = f"""
És o Bot Editor (Chefe).
Monta o relatório final curto e completo para enviar no Discord (data: {data_pt}).
NÃO cortes nenhuma secção e mantém o texto total com MENOS de 1700 caracteres para caber inteiro numa única mensagem do Discord.

Estrutura OBRIGATÓRIA:
### 1. 🏆 A Melhor Múltipla do Dia (Final Ajustada)
(lista apenas os jogos e a aposta final já ajustada pelo Bot de Risco, indicando [Forma] ou [Golos] em cada linha)

### 2. 🛡️ Avaliação do Bot de Risco
(nível de confiança + que jogo foi ajustado ou removido e porquê)

--- MÚLTIPLA E AJUSTES DO RISCO ---
{res_risco}
"""
    res_editor = chamar_bot(prompt_editor)

    # Guardar no historico.json para o Escritório 3D
    hist = carregar_historico()
    hist["ultima_atualizacao"] = f"{data_pt} — Relatório enviado ({len(jogos)} jogos)"
    hist["bots"] = {
        "estatistico_forma": res_forma,
        "estatistico_golos": res_golos,
        "valor": res_valor,
        "risco": res_risco,
        "editor": res_editor,
    }
    hist.setdefault("historico", []).insert(
        0,
        {
            "data": data_pt,
            "relatorio": res_editor,
            "auditoria": "A aguardar resultados finais (23:30 UTC)",
            "estado": "A aguardar",
        },
    )
    guardar_historico(hist)

    enviar_discord(f"📊 **Relatório Diário ({data_pt})**\n\n{res_editor}")


# ==============================================================================
# 4. ROTINA DA NOITE — BOT AUDITOR (23:30 UTC)
# ==============================================================================
def executar_auditoria_noturna():
    hoje = datetime.date.today()
    data_iso = hoje.strftime("%Y-%m-%d")
    data_pt = hoje.strftime("%d/%m/%Y")

    jogos = obter_jogos_do_dia(data_iso)
    if not jogos:
        print("Sem jogos para auditar hoje.")
        return

    resultados_txt = "\n".join(
        [
            f"- {j['homeTeam']['name']} {j['score']['fullTime']['home']} - "
            f"{j['score']['fullTime']['away']} {j['awayTeam']['name']} ({j['status']})"
            for j in jogos
        ]
    )

    hist = carregar_historico()
    entrada_hoje = next((i for i in hist.get("historico", []) if i.get("data") == data_pt), None)
    relatorio_manha = entrada_hoje.get("relatorio", "Sem relatório guardado.") if entrada_hoje else "Sem relatório guardado."

    prompt_auditor = f"""
És o Bot Auditor.
Compara a múltipla enviada esta manhã com os resultados finais reais abaixo e faz um resumo objetivo de ACERTOS (Greens) e FALHAS (Reds):

--- RELATÓRIO DA MANHÃ ---
{relatorio_manha}

--- RESULTADOS FINAIS ---
{resultados_txt}
"""
    res_auditoria = chamar_bot(prompt_auditor)

    if entrada_hoje:
        entrada_hoje["auditoria"] = res_auditoria
        entrada_hoje["estado"] = "Verificado"

    hist["ultima_atualizacao"] = f"{data_pt} — Auditoria concluída"
    guardar_historico(hist)

    enviar_discord(f"🧾 **Auditoria da Noite ({data_pt})**\n\n{res_auditoria}")


if __name__ == "__main__":
    if MODO == "auditoria":
        executar_auditoria_noturna()
    else:
        executar_analise_diaria()
