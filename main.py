import os
import re
import logging
import threading
import time
import requests
from flask import Flask
from dotenv import load_dotenv
import telebot

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

BOT_TOKEN    = os.getenv("BOT_TOKEN", "8525800333:AAEuQ6I0s8ChF9Vb---BRrPaGrBPwVo90sw")
DEST_CHAT_ID = os.getenv("DEST_CHAT_ID", "5006258716")
PUBLISHER_ID = os.getenv("PUBLISHER_ID", "93292730")

bot = telebot.TeleBot(BOT_TOKEN)

# ─── Keep Alive ───────────────────────────────────────────────────────────────
app = Flask(__name__)

@app.route('/')
def home():
    return "🤖 Curador ativo!"

threading.Thread(target=lambda: app.run(host='0.0.0.0', port=5000), daemon=True).start()

# ─── Controle ─────────────────────────────────────────────────────────────────
produtos_enviados = set()

PRECO_MIN    = 10
PRECO_LIMITE = 300

KEYWORDS_BOAS = [
    "fone", "bluetooth", "earphone", "earbuds", "headphone",
    "cortador", "aparador", "barbeador", "trimmer",
    "halter", "elástico", "corda pular", "academia", "musculação",
    "camiseta", "shorts", "bermuda", "regata",
    "relógio", "smartwatch", "carregador", "suporte",
    "gadget", "kit", "conjunto", "organizador",
]

KEYWORDS_RUINS = [
    "celular", "smartphone", "iphone", "notebook", "laptop",
    "tablet", "televisor", "geladeira", "fogão", "máquina de lavar",
    "pneu", "peça", "componente",
]

QUERIES = [
    "fone bluetooth", "cortador cabelo", "kit academia",
    "camiseta básica", "relógio masculino", "carregador portátil",
    "shorts academia", "aparador barba", "fone sem fio",
    "elástico musculação", "corda pular", "suporte celular",
    "smartwatch barato", "bermuda masculina", "gadget útil",
]

# ─── Helpers ──────────────────────────────────────────────────────────────────
def gerar_link_afiliado(permalink: str) -> str:
    """Gera link direto do ML com tag de afiliado."""
    # Garante que é link do Mercado Livre
    if "mercadolivre.com.br" not in permalink and "mercadolibre.com" not in permalink:
        return permalink
    sep = "&" if "?" in permalink else "?"
    return f"{permalink}{sep}matt_tool={PUBLISHER_ID}&matt_word=oferta&matt_source=whatsapp"

def simplificar_nome(nome: str) -> str:
    nome = re.sub(r'\(.*?\)', '', nome)
    nome = re.sub(r'\b[A-Z]{2,}\d+[A-Z0-9-]*\b', '', nome)
    nome = re.sub(r'\s+', ' ', nome).strip()
    return nome[:55] + "..." if len(nome) > 55 else nome

def uso_ideal(titulo: str) -> str:
    n = titulo.lower()
    if any(k in n for k in ["fone", "earphone", "earbuds", "headphone", "bluetooth"]):
        return "ouvir música sem fio no dia a dia 🎵"
    if any(k in n for k in ["cortador", "aparador", "barbeador", "trimmer"]):
        return "se cuidar em casa sem gastar com barbearia ✂️"
    if any(k in n for k in ["halter", "elástico", "corda", "academia", "musculação"]):
        return "treinar em casa sem pagar academia 💪"
    if any(k in n for k in ["camiseta", "shorts", "bermuda", "regata"]):
        return "looks confortáveis no dia a dia 👕"
    if any(k in n for k in ["relógio", "smartwatch"]):
        return "estilo e praticidade no pulso ⌚"
    if any(k in n for k in ["carregador", "cabo", "suporte"]):
        return "facilitar a vida com seus dispositivos ⚡"
    return "uso prático no dia a dia ✅"

def calcular_score(produto: dict) -> int:
    score = 0
    nome  = produto.get("titulo", "").lower()
    preco = produto.get("preco", 0)
    p_orig = produto.get("preco_original", 0)

    if PRECO_MIN <= preco <= 150:   score += 30
    elif preco <= 200:              score += 20
    elif preco <= PRECO_LIMITE:     score += 5

    if p_orig and p_orig > preco:
        pct = ((p_orig - preco) / p_orig) * 100
        if pct >= 40:   score += 40
        elif pct >= 25: score += 28
        elif pct >= 15: score += 15
        elif pct >= 5:  score += 5

    for kw in KEYWORDS_BOAS:
        if kw in nome:
            score += 20
            break

    for kw in KEYWORDS_RUINS:
        if kw in nome:
            score -= 60
            break

    return min(score, 100)

# ─── Busca direto na API do ML ────────────────────────────────────────────────
def buscar_ofertas() -> list:
    todos = []
    for query in QUERIES:
        try:
            resp = requests.get(
                "https://api.mercadolivre.com.br/sites/MLB/search",
                params={"q": query, "sort": "price_asc", "limit": 10},
                timeout=10
            )
            resp.raise_for_status()
            for item in resp.json().get("results", []):
                permalink = item.get("permalink", "")
                # Só aceita links do Mercado Livre
                if "mercadolivre.com.br" not in permalink:
                    continue
                todos.append({
                    "titulo":         item.get("title", ""),
                    "preco":          item.get("price", 0),
                    "preco_original": item.get("original_price") or 0,
                    "link":           permalink,
                    "id":             item.get("id", ""),
                    "thumbnail":      item.get("thumbnail", ""),
                })
        except Exception as e:
            log.error(f"Erro '{query}': {e}")
        time.sleep(0.3)

    vistos = set()
    candidatos = []
    for p in todos:
        if p["id"] in produtos_enviados or p["id"] in vistos:
            continue
        if not (PRECO_MIN <= p["preco"] <= PRECO_LIMITE):
            continue
        score = calcular_score(p)
        if score >= 60:
            p["score"] = score
            p["link_afiliado"] = gerar_link_afiliado(p["link"])
            candidatos.append(p)
            vistos.add(p["id"])

    candidatos.sort(key=lambda x: x["score"], reverse=True)
    return candidatos

# ─── Formatação ───────────────────────────────────────────────────────────────
def formatar_post(produto: dict) -> str:
    nome   = simplificar_nome(produto["titulo"])
    preco  = produto["preco"]
    p_orig = produto.get("preco_original", 0)
    link   = produto["link_afiliado"]
    score  = produto.get("score", 0)

    economia = round(p_orig - preco, 2) if p_orig and p_orig > preco else None
    desconto = int(((p_orig - preco) / p_orig) * 100) if economia else None

    if desconto and desconto >= 30:
        chamada = f"🔥 CAIU {desconto}% — CORRE!"
    elif desconto:
        chamada = "🔥 SUPER OFERTA DO DIA!"
    else:
        chamada = "🔥 ACHADO DO DIA!"

    linhas = []
    linhas.append(chamada)
    linhas.append("")
    linhas.append(f"💡 {nome}")
    linhas.append("")
    if economia:
        linhas.append(f"De R$ {p_orig:.2f} por R$ {preco:.2f}")
        if desconto:
            linhas.append(f"📉 {desconto}% OFF — Economize R$ {economia:.2f}")
    else:
        linhas.append(f"💰 R$ {preco:.2f}")
    linhas.append("")
    linhas.append(f"⚡ Ideal para: {uso_ideal(produto['titulo'])}")
    linhas.append("")
    linhas.append("⚠️ Pode acabar a qualquer momento!")
    linhas.append("")
    linhas.append(f"👉 Comprar agora: {link}")
    linhas.append("")
    linhas.append(f"Score: {score}/100")

    return "\n".join(linhas)

# ─── Envio ────────────────────────────────────────────────────────────────────
def enviar(chat_id, produto: dict):
    texto = formatar_post(produto)
    try:
        if produto.get("thumbnail"):
            bot.send_photo(chat_id, produto["thumbnail"], caption=texto)
        else:
            bot.send_message(chat_id, texto)
        produtos_enviados.add(produto["id"])
        log.info(f"Enviado: {produto['titulo'][:50]}")
    except Exception as e:
        log.error(f"Erro ao enviar: {e}")

def loop_curadoria():
    while True:
        log.info("Iniciando curadoria...")
        produtos = buscar_ofertas()
        if produtos:
            bot.send_message(DEST_CHAT_ID, f"🛍️ {len(produtos)} oferta(s) novas selecionadas!")
            time.sleep(1)
            for p in produtos:
                enviar(DEST_CHAT_ID, p)
                time.sleep(1.5)
        else:
            log.info("Nenhum produto novo passou no filtro.")
        time.sleep(3 * 3600)

# ─── Comandos ─────────────────────────────────────────────────────────────────
@bot.message_handler(commands=["start", "help"])
def start(message):
    bot.reply_to(message,
        "👋 Olá! Sou seu Curador de Ofertas!\n\n"
        "Busco automaticamente a cada 3h os melhores produtos "
        "do Mercado Livre e te mando com link direto de afiliado.\n\n"
        "Comandos:\n"
        "/buscar — Busca ofertas agora\n"
        "/status — Estatísticas"
    )

@bot.message_handler(commands=["buscar"])
def cmd_buscar(message):
    bot.reply_to(message, "🔍 Buscando... aguarde!")
    threading.Thread(target=lambda: _buscar(message.chat.id), daemon=True).start()

def _buscar(chat_id):
    produtos = buscar_ofertas()
    if not produtos:
        bot.send_message(chat_id, "😕 Nenhum produto novo passou no filtro. Tente mais tarde.")
        return
    bot.send_message(chat_id, f"✅ {len(produtos)} oferta(s) encontrada(s)!")
    time.sleep(1)
    for p in produtos:
        enviar(chat_id, p)
        time.sleep(1.5)

@bot.message_handler(commands=["status"])
def cmd_status(message):
    bot.reply_to(message,
        f"📊 Status:\n\n"
        f"Produtos já sugeridos: {len(produtos_enviados)}\n"
        f"Próxima busca: em até 3h\n"
        f"Publisher ID: {PUBLISHER_ID}"
    )

# ─── Entry Point ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    log.info("🚀 Bot iniciado!")
    threading.Thread(target=loop_curadoria, daemon=True).start()
    bot.infinity_polling(timeout=60, long_polling_timeout=30)
