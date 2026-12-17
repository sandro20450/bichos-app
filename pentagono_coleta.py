#!/usr/bin/env python3
"""Pentágono — coletor + análise de atrasos (reconstruído para Sandro, 2026-12-16).

Coleta resultados do Resultado Fácil (Caminho da Sorte, Monte Carlos, Lotep),
guarda em SQLite local, valida horários esperados e calcula gatilhos (teto 9x)
reaproveitando a lógica de matrizes do app original.

Uso:
  pentagono.py coletar [--data AAAA-MM-DD]   coleta um dia (padrão: hoje e ontem)
  pentagono.py backfill --dias N             coleta os últimos N dias
  pentagono.py status                        resumo da base
  pentagono.py alertas                       gatilhos no teto agora (JSON)
  pentagono.py verificar                     coleta + alertas novos/falhas (JSON p/ cron)
"""
import argparse, json, math, os, re, sqlite3, sys, time, urllib.request
from datetime import date, datetime, timedelta
from html import unescape
from zoneinfo import ZoneInfo

# A VM roda em UTC; os horários das extrações são de Recife (-03).
TZ = ZoneInfo("America/Recife")

def agora_local():
    return datetime.now(TZ).replace(tzinfo=None)

def hoje_local():
    return agora_local().date()

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "pentagono.db")
ESTADO = os.path.join(BASE, "estado_alertas.json")

BANCAS = {
    "Caminho da Sorte": {
        "url": "https://www.resultadofacil.com.br/resultados-caminho-da-sorte-do-dia-{data}",
        "horarios": ["09:40", "11:00", "12:40", "14:00", "15:40", "17:00", "18:30", "20:00", "21:00"],
    },
    "Monte Carlos": {
        "url": "https://www.resultadofacil.com.br/resultados-nordeste-monte-carlos-do-dia-{data}",
        "horarios": ["10:00", "11:00", "12:40", "14:00", "15:40", "17:00", "18:30"],
    },
    "Lotep": {
        "url": "https://www.resultadofacil.com.br/resultados-lotep-do-dia-{data}",
        "horarios": ["10:45", "12:45", "15:45", "18:00"],
    },
}
# Tradicional suspensa (MP 1.394/2026) — fora da coleta até voltar.

def conectar():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS resultados(
        banca TEXT, data TEXT, horario TEXT,
        p1 TEXT, p2 TEXT, p3 TEXT, p4 TEXT, p5 TEXT,
        coletado_em TEXT, PRIMARY KEY(banca, data, horario))""")
    return con

def baixar(url):
    # curl é mais tolerante que urllib com as respostas truncadas do site
    import subprocess
    ultimo_erro = None
    for tentativa in range(3):
        try:
            r = subprocess.run(
                ["curl", "-sL", "-A", "Mozilla/5.0", "--max-time", "25",
                 "-w", "\n%{http_code}", url],
                capture_output=True, text=True, timeout=35)
            corpo, _, codigo = r.stdout.rpartition("\n")
            if codigo.strip() == "404":
                raise RuntimeError("HTTP 404")
            if codigo.strip() == "200" and len(corpo) > 5000:
                return corpo
            ultimo_erro = RuntimeError(f"HTTP {codigo.strip()} tam={len(corpo)}")
        except RuntimeError as e:
            if "404" in str(e):
                raise
            ultimo_erro = e
        except Exception as e:
            ultimo_erro = e
        time.sleep(2 * (tentativa + 1))
    raise ultimo_erro

def texto_limpo(html):
    html = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
    return unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)))

def extrair(html):
    """Retorna {horario: [p1..p5]} a partir do texto da página do Resultado Fácil.

    Padrão de cada bloco: '... das HH:MM do dia DD/MM/AAAA' precedido pela
    tabela 'Prêmio Milhar Grupo 1º NNNN GG 2º ...'. Lemos os pares prêmio/milhar
    do bloco que antecede cada marcador de horário.
    """
    txt = texto_limpo(html)
    achados = {}
    for m in re.finditer(r"das (\d{2}):(\d{2}) do dia \d{2}/\d{2}/\d{4}", txt):
        horario = f"{m.group(1)}:{m.group(2)}"
        bloco = txt[max(0, m.start() - 600):m.start()]
        premios = dict(re.findall(r"([1-5])º\s+(\d{4})\s+\d{2}\b", bloco))
        if len(premios) == 5:
            achados[horario] = [premios[str(i)] for i in range(1, 6)]
    return achados

def coletar_dia(con, banca, dia):
    url = BANCAS[banca]["url"].format(data=dia.isoformat())
    html = baixar(url)
    achados = extrair(html)
    novos = 0
    agora = agora_local().isoformat(timespec="seconds")
    for horario, premios in achados.items():
        cur = con.execute(
            "INSERT OR IGNORE INTO resultados VALUES (?,?,?,?,?,?,?,?,?)",
            (banca, dia.isoformat(), horario, *premios, agora))
        novos += cur.rowcount
    con.commit()
    return achados, novos

def historico(con, banca):
    rows = con.execute(
        "SELECT data, horario, p1,p2,p3,p4,p5 FROM resultados WHERE banca=? ORDER BY data, horario",
        (banca,)).fetchall()
    return rows

# --- Lógica de gatilhos (matrizes do app original, teto 9x) ---
def gerar_matrizes():
    esq = []
    cms = [{"c_min": 0, "c_max": 499, "m_min": 0, "m_max": 4999},
           {"c_min": 500, "c_max": 999, "m_min": 5000, "m_max": 9999}]
    for cm in cms:
        for g in range(1, 14):
            esq.append({"alvos": set(range(g, g + 13)), "modo": "grupo",
                        "nome": f"G13: {g:02d}-{g+12:02d}", "lim": 9, **cm})
        esq.append({"alvos": set(range(1, 26, 2)), "modo": "grupo", "nome": "G: ÍMPARES", "lim": 9, **cm})
        esq.append({"alvos": set(range(2, 26, 2)), "modo": "grupo", "nome": "G: PARES", "lim": 9, **cm})
        esq.append({"alvos": set(range(0, 50)), "modo": "dezena", "nome": "D: BAIXAS", "lim": 9, **cm})
        esq.append({"alvos": set(range(50, 100)), "modo": "dezena", "nome": "D: ALTAS", "lim": 9, **cm})
    esq += [
        {"alvos": {0,1,2,3,4}, "modo": "unidade", "nome": "U: BAIXAS (0-4)", "lim": 9, "c_min": 0, "c_max": 999, "m_min": 0, "m_max": 9999},
        {"alvos": {5,6,7,8,9}, "modo": "unidade", "nome": "U: ALTAS (5-9)", "lim": 9, "c_min": 0, "c_max": 999, "m_min": 0, "m_max": 9999},
        {"alvos": {1,3,5,7,9}, "modo": "unidade", "nome": "U: ÍMPARES", "lim": 9, "c_min": 0, "c_max": 999, "m_min": 0, "m_max": 9999},
        {"alvos": {0,2,4,6,8}, "modo": "unidade", "nome": "U: PARES", "lim": 9, "c_min": 0, "c_max": 999, "m_min": 0, "m_max": 9999},
    ]
    return esq

def metricas(valores, cfg):
    cur_p = cur_c = cur_m = max_p = max_c = max_m = 0
    for milhar in valores:
        m = int(milhar); c = int(milhar[-3:]); d = int(milhar[-2:]); u = int(milhar[-1:])
        g = 25 if d == 0 else math.ceil(d / 4)
        hit = (cfg["modo"] == "grupo" and g in cfg["alvos"]) or \
              (cfg["modo"] == "dezena" and d in cfg["alvos"]) or \
              (cfg["modo"] == "unidade" and u in cfg["alvos"])
        if hit: cur_p = 0
        else: cur_p += 1; max_p = max(max_p, cur_p)
        if cfg["c_min"] <= c <= cfg["c_max"]: cur_c = 0
        else: cur_c += 1; max_c = max(max_c, cur_c)
        if cfg["m_min"] <= m <= cfg["m_max"]: cur_m = 0
        else: cur_m += 1; max_m = max(max_m, cur_m)
    return cur_p, cur_c, cur_m, max_p, max_c, max_m

def milhares_preditivas(valores):
    recentes = valores[-100:]
    sniper = vulcao = mutante = ""
    for pos in range(4):
        delays = {}
        for d in range(10):
            delay = 0
            for val in reversed(valores):
                if val[pos] == str(d): break
                delay += 1
            delays[str(d)] = delay
        coldest = max(delays, key=delays.get)
        freqs = {str(d): 0 for d in range(10)}
        for val in recentes: freqs[val[pos]] += 1
        hottest = max(freqs, key=freqs.get)
        sniper += coldest; vulcao += hottest
        mutante += coldest if pos % 2 == 0 else hottest
    return sniper, vulcao, mutante

def alertas_atuais(con, limiar=9):
    """Alvos no teto (9x), deduplicados como no app original."""
    saida = []
    matrizes = gerar_matrizes()
    for banca in BANCAS:
        rows = historico(con, banca)
        if len(rows) < 30: continue
        ultimo = f"{rows[-1][0]} {rows[-1][1]}"
        for pi in range(5):
            valores = [r[2 + pi] for r in rows]
            vistos = set()
            for cfg in matrizes:
                ap, ac, am, mp, mc, mm = metricas(valores, cfg)
                tipo = None
                if am >= limiar and ac >= limiar and ap >= limiar: tipo = "TOTAL (G+C+M)"
                elif am >= limiar: tipo = f"MILHAR {cfg['m_min']}-{cfg['m_max']}"
                elif ac >= limiar: tipo = f"CENTENA {cfg['c_min']}-{cfg['c_max']}"
                elif ap >= limiar: tipo = cfg["nome"]
                if not tipo: continue
                chave = (banca, pi, tipo.split()[0] if tipo.startswith(("MILHAR", "CENTENA")) else tipo,
                         cfg["m_min"] if tipo.startswith("MILHAR") else cfg["c_min"] if tipo.startswith("CENTENA") else "")
                if chave in vistos: continue
                vistos.add(chave)
                s, v, mu = milhares_preditivas(valores)
                saida.append({
                    "id": f"{banca}|P{pi+1}|{tipo}",
                    "banca": banca, "premio": f"{pi+1}º prêmio", "alvo": tipo,
                    "atraso": max(ap, ac, am), "atraso_principal": ap,
                    "atraso_centena": ac, "atraso_milhar": am,
                    "recorde_principal": mp, "ultimo_sorteio": ultimo,
                    "sniper": s, "vulcao": v, "mutante": mu,
                })
    return saida


def alertas_sequencia_centena(con):
    """Ideia de Sandro (16/12/2026): dígito da casa das centenas repetido
    3x seguidas no mesmo prêmio/banca. Alerta quando a sequência chega a 3."""
    saida = []
    for banca in BANCAS:
        rows = historico(con, banca)
        if len(rows) < 3: continue
        for pi in range(5):
            valores = [r[2 + pi] for r in rows]
            digito = valores[-1][1]
            n = 0
            for v in reversed(valores):
                if v[1] == digito: n += 1
                else: break
            if n >= 3:
                saida.append({
                    "id": f"SEQ|{banca}|P{pi+1}|{digito}|{rows[-n][0]} {rows[-n][1]}",
                    "banca": banca, "premio": f"{pi+1}º prêmio",
                    "alvo": f"SEQUÊNCIA CENTENA: dígito {digito} repetido {n}x",
                    "atraso": n, "ultimo_sorteio": f"{rows[-1][0]} {rows[-1][1]}",
                    "milhares": valores[-n:],
                    "sniper": "-", "vulcao": "-", "mutante": "-",
                })
    return saida

def cmd_coletar(args):
    con = conectar()
    dias = [date.fromisoformat(args.data)] if args.data else [hoje_local() - timedelta(days=1), hoje_local()]
    for dia in dias:
        for banca in BANCAS:
            try:
                achados, novos = coletar_dia(con, banca, dia)
                print(f"{dia} {banca}: {len(achados)} extrações na página, {novos} novas")
            except Exception as e:
                print(f"{dia} {banca}: ERRO {type(e).__name__}: {e}")

def cmd_backfill(args):
    con = conectar()
    hoje = hoje_local()
    total = 0
    for i in range(args.dias, -1, -1):
        dia = hoje - timedelta(days=i)
        for banca in BANCAS:
            ja = con.execute("SELECT COUNT(*) FROM resultados WHERE banca=? AND data=?",
                             (banca, dia.isoformat())).fetchone()[0]
            if ja >= len(BANCAS[banca]["horarios"]):
                continue
            try:
                _, novos = coletar_dia(con, banca, dia)
                total += novos
            except Exception as e:
                print(f"{dia} {banca}: ERRO {e}", flush=True)
            time.sleep(0.4)
        if i % 30 == 0:
            print(f"... {dia} acumulado novo: {total}", flush=True)
    print(f"Backfill concluído: {total} registros novos")

def cmd_status(args):
    con = conectar()
    for banca in BANCAS:
        n, dmin, dmax = con.execute(
            "SELECT COUNT(*), MIN(data), MAX(data) FROM resultados WHERE banca=?", (banca,)).fetchone()
        ult = con.execute(
            "SELECT data, horario, p1 FROM resultados WHERE banca=? ORDER BY data DESC, horario DESC LIMIT 1",
            (banca,)).fetchone()
        print(f"{banca}: {n} sorteios ({dmin} a {dmax}); último: {ult}")

def cmd_alertas(args):
    con = conectar()
    print(json.dumps(alertas_atuais(con), ensure_ascii=False, indent=1))

def cmd_verificar(args):
    """Para o cron: coleta hoje/ontem, valida horários devidos e reporta
    apenas alertas NOVOS no teto e falhas de coleta (JSON)."""
    con = conectar()
    agora = agora_local()
    falhas = []
    novos_registros = 0
    for dia in [hoje_local() - timedelta(days=1), hoje_local()]:
        for banca, cfg in BANCAS.items():
            try:
                _, novos = coletar_dia(con, banca, dia)
                novos_registros += novos
            except Exception as e:
                falhas.append(f"{banca} {dia}: erro ao baixar ({type(e).__name__})")
                continue
            if dia == hoje_local():
                # horários que já deveriam ter saído (folga de 25 min)
                devidos = [h for h in cfg["horarios"]
                           if datetime.combine(dia, datetime.strptime(h, "%H:%M").time()) + timedelta(minutes=25) < agora]
                temos = {r[0] for r in con.execute(
                    "SELECT horario FROM resultados WHERE banca=? AND data=?", (banca, dia.isoformat()))}
                faltando = [h for h in devidos if h not in temos]
                if faltando:
                    falhas.append(f"{banca}: extrações devidas ainda não coletadas hoje: {', '.join(faltando)}")
    atuais = alertas_atuais(con, limiar=9) + alertas_sequencia_centena(con)
    pre = []  # Sandro pediu em 16/12/2026: alertar apenas no teto 9x, sem pré-alerta
    ids_atuais = {a["id"] for a in atuais}
    ids_pre = {a["id"] for a in pre}
    try:
        estado = json.load(open(ESTADO))
    except Exception:
        estado = {"alertados": [], "pre_alertados": []}
    novos_alertas = [a for a in atuais if a["id"] not in estado.get("alertados", [])]
    novos_pre = [a for a in pre if a["id"] not in estado.get("pre_alertados", [])]
    # mantém no estado só os que continuam na faixa (se sair e voltar, alerta de novo)
    json.dump({"alertados": sorted(ids_atuais), "pre_alertados": sorted(ids_pre),
               "atualizado_em": agora.isoformat(timespec="seconds")},
              open(ESTADO, "w"), ensure_ascii=False)
    print(json.dumps({"novos_registros": novos_registros, "falhas": falhas,
                      "novos_pre_alertas": novos_pre,
                      "novos_alertas": novos_alertas,
                      "total_no_teto": len(atuais)}, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("coletar"); c.add_argument("--data")
    b = sub.add_parser("backfill"); b.add_argument("--dias", type=int, default=180)
    sub.add_parser("status"); sub.add_parser("alertas"); sub.add_parser("verificar")
    args = p.parse_args()
    {"coletar": cmd_coletar, "backfill": cmd_backfill, "status": cmd_status,
     "alertas": cmd_alertas, "verificar": cmd_verificar}[args.cmd](args)
