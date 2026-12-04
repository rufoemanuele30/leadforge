"""Aziende da siti pubblici letti in automatico (scraping), oggi ProntoPro.

Regole, fatte rispettare dal codice:
- si legge solo ciò che il robots.txt del sito permette;
- con calma, una richiesta ogni PAUSA_S secondi;
- al primo blocco (403, 429, 503, CAPTCHA) ci si ferma: i blocchi non si aggirano;
- si tengono solo dati aziendali, le schede di persone singole si saltano.
"""
import re
import time
import urllib.robotparser
from datetime import datetime, timedelta
from html import unescape
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from . import db
from .fonti import dominio_di

UA_BROWSER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/130.0 Safari/537.36")
PAUSA_S = 2.0
CACHE = db.DATI / "cache"
PAROLE_IMPRESA = ("srl", "srls", "sas", "snc", "spa", "coop", "service", "servizi", "multiserv", "clean", "clear",
                  "puliz", "group", "impresa", "global", "facility", "sanific", "società", "societa", "ditta", "&",
                  "costruz", "edil", "tech", "eco", "green", "home", "house", "casa", "lux", "italia", "sistem",
                  "solution", "project", "center", "centro", "express", "ambient", "brill", "splend", "igien", "team",
                  "smart", "best", "star", "lavor", "manutenz", "gestion", "point", "plus", "pro ", "s.r.l")
_robots, _ultima = {}, [0.0]


def _permesso(url):
    base = "/".join(url.split("/")[:3])
    if base not in _robots:
        lettore = urllib.robotparser.RobotFileParser(base + "/robots.txt")
        lettore.read()
        _robots[base] = lettore
    return _robots[base].can_fetch(UA_BROWSER, url) and _robots[base].can_fetch("LeadForge", url)


def leggi_pagina(url, timeout=20):
    """Una pagina pubblica, nel rispetto di robots.txt e della pausa. SystemExit se il sito ci blocca."""
    host = url.split("/")[2]
    if not _permesso(url):
        raise SystemExit(f"Il robots.txt di {host} non permette di leggere {url}: ci fermiamo.")
    attesa = PAUSA_S - (time.monotonic() - _ultima[0])
    if attesa > 0:
        time.sleep(attesa)
    _ultima[0] = time.monotonic()
    richiesta = Request(url, headers={"User-Agent": UA_BROWSER, "Accept-Language": "it-IT,it;q=0.9"})
    try:
        with urlopen(richiesta, timeout=timeout) as risposta:
            testo = risposta.read().decode(risposta.headers.get_content_charset() or "utf-8", errors="ignore")
    except HTTPError as errore:
        if errore.code in (403, 429, 503):
            raise SystemExit(f"{host} ci ha bloccato (HTTP {errore.code}): ci fermiamo, non si aggira.")
        raise
    if re.search(r"captcha|cf-challenge|are you a robot|verifica di non essere un robot", testo[:20000], re.I):
        raise SystemExit(f"{host} chiede un CAPTCHA: ci fermiamo, non si aggira.")
    return testo


def _in_cache(nome, url, giorni):
    """Scarica una volta ogni `giorni`: le sitemap pesano qualche MB l'una."""
    CACHE.mkdir(parents=True, exist_ok=True)
    file = CACHE / nome
    if file.exists() and datetime.fromtimestamp(file.stat().st_mtime) > datetime.now() - timedelta(days=giorni):
        return file.read_text(encoding="utf-8")
    testo = leggi_pagina(url, timeout=90)
    file.write_text(testo, encoding="utf-8")
    return testo


def e_persona(nome):
    """«Carla B.», «Agnese Tirabassi», «Angelica»: schede di persone singole, che non teniamo.
    Senza una parola da impresa, un nome di una-tre parole fatte solo di lettere è una persona."""
    if any(p in f"{nome.lower()} " for p in PAROLE_IMPRESA):
        return False
    parole = nome.replace(".", " ").split()
    return len(parole) <= 3 and all(p.isalpha() for p in parole)


def indovina_sito(nome, luoghi=()):
    """Prova i domini più probabili dal nome (globusservice.it, globus-service.it, .com) e tiene il primo
    che risponde, nomina l'azienda, parla di pulizie e nomina uno dei `luoghi` (comune o provincia).
    Senza il luogo i nomi generici sbagliano: eco-service.it era di Rimini, crystalclean.it di Reggio Emilia."""
    pulito = re.sub(r"\b(srls|srl|sas|snc|spa|coop)\b\.?", "", nome.lower().replace("&", " "))
    parole = re.findall(r"[a-z0-9]+", pulito)
    if not parole:
        return ""
    candidati = [f"https://www.{r}.{tld}" for r in ("".join(parole), "-".join(parole)) for tld in ("it", "com")]
    for url in dict.fromkeys(candidati):
        try:
            with urlopen(Request(url, headers={"User-Agent": UA_BROWSER}), timeout=8) as r:
                pagina = r.read(400_000).decode("utf-8", errors="ignore").lower()
        except Exception:
            continue
        testo = re.sub(r"[^a-z0-9]+", " ", pagina)
        if (" ".join(parole) in testo and re.search(r"pulizi|sanific|clean", pagina)
                and any(f" {l} " in f" {testo} " for l in luoghi)):
            return url
    return ""


# Servizi di ProntoPro che fa un'impresa di pulizia con squadre (ALL2SOLVE). Restano fuori quelli di
# altri mestieri che hanno «pulizia» nel nome: caldaie, condizionatori, denti, viso, fosse biologiche, auto.
SERVIZI_PULIZIE = (
    "impresa-di-pulizie", "pulizia", "pulizie", "pulizia-uffici", "pulizia-negozi", "pulizie-industriali",
    "pulizie-aziendali", "pulizia-scale", "pulizia-cortile-condominiale", "pulizie-alberghi", "pulizia-camera-hotel",
    "pulizie-airbnb", "pulizia-e-cambio-biancheria", "pulizie-fine-cantiere", "pulizia-post-cantiere", "pulizie-sgrosso",
    "pulizia-ospedaliera", "pulizie-studio-medico", "pulizie-supermercato", "pulizia-palestra", "pulizia-capannone",
    "pulizie-ristorante", "sanificazione-ambientale", "pulizie-domestiche", "pulizie-a-ore", "pulizia-casa",
    "pulizia-appartamenti", "pulizia-ambienti", "pulizie-a-fondo",
)

# --- ProntoPro -----------------------------------------------------------------------------------
# Chi è iscritto paga per ricevere richieste: cerca clienti. La sitemap pubblica elenca un profilo per
# ogni coppia impresa-servizio, con indirizzi come /pro/<impresa>-<area>-<comune>-<servizio>_<id>.

def _profili_prontopro(area, servizi):
    """{impresa: (comune, [url dei profili])} per l'area e i servizi cercati."""
    indice = _in_cache("prontopro-sitemap.xml", "https://prontopro.it/sitemap.xml", giorni=7)
    mappe = sorted(set(re.findall(r"https://prontopro\.it/sitemap/pro-\d+\.xml", indice)))
    # Il servizio è uno di quelli dati, esatto e attaccato all'id: così il comune («monte-compatri») resta intero.
    regola = re.compile(rf"https://prontopro\.it/pro/([a-z0-9-]+?)-{re.escape(area)}-([a-z0-9-]+?)-"
                        rf"({'|'.join(map(re.escape, servizi))})_(\d+)")
    imprese = {}
    for mappa in mappe:
        for m in regola.finditer(_in_cache(mappa.rsplit("/", 1)[1], mappa, giorni=14)):
            imprese.setdefault(m.group(1), (m.group(2), []))[1].append(m.group(0))
    return imprese


def _scheda_prontopro(url):
    """(nome, descrizione) dal profilo."""
    t = leggi_pagina(url)
    if url.rsplit("_", 1)[-1] not in t:  # profilo chiuso: ProntoPro rimanda a una pagina generica
        return "", ""
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", t, re.S)
    nome = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", h1.group(1)))).strip() if h1 else ""
    meta = len(nome) // 2  # ProntoPro a volte ripete il nome: «A.afirc Snc A.afirc Snc»
    if len(nome) % 2 and nome[:meta] == nome[meta + 1:]:
        nome = nome[:meta]
    corpo = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S)
    righe = [unescape(x).strip() for x in re.sub(r"<[^>]+>", "\n", corpo).split("\n") if x.strip()]
    descr = ""
    if "Chi siamo" in righe:  # la descrizione sta tra i controlli di sicurezza e il piè di pagina
        fine = righe.index("Chi siamo")
        inizio = max((i for i, r in enumerate(righe[:fine])
                      if r.startswith("Numero di telefono") or r == "Controlli di sicurezza"), default=fine - 1)
        descr = " ".join(righe[inizio + 1:fine])
    return nome, descr[:600]


def cerca_prontopro(con, area="roma", servizi=SERVIZI_PULIZIE, massimo=30, settore="impresa di pulizie"):
    """Legge la sitemap, poi una scheda per impresa non ancora in archivio (al massimo `massimo` nuove)."""
    imprese = _profili_prontopro(area, servizi)
    gia = {m.group(1) for r in con.execute("SELECT note FROM aziende WHERE fonte = 'prontopro'")
           for m in [re.search(r"profilo: (\S+)", r["note"] or "")] if m}
    file_persone = CACHE / "prontopro-persone.txt"  # schede di persone già viste: non si rileggono
    persone = set(file_persone.read_text(encoding="utf-8").split()) if file_persone.exists() else set()
    nuove, saltate, lette = [], 0, 0
    for slug, (comune, urls) in sorted(imprese.items()):
        if len(nuove) >= massimo:
            break
        if (gia | persone) & set(urls):
            continue
        lette += 1
        nome, descr = _scheda_prontopro(urls[0])
        if not nome or e_persona(nome):
            persone.add(urls[0])
            saltate += 1
            file_persone.write_text("\n".join(sorted(persone)), encoding="utf-8")
            continue
        servizi = sorted({re.sub(r"_\d+$", "", u.split(f"-{area}-{comune}-", 1)[-1]).replace("-", " ") for u in urls})
        sito = indovina_sito(nome, (comune.replace("-", " "), area.replace("-", " ")))
        note = (f"ProntoPro: {descr} | servizi: {', '.join(servizi)} | "
                f"sito {'indovinato dal nome, da confermare' if sito else 'non trovato'} | profilo: {urls[0]}")
        id_ = db.aggiungi_azienda(con, nome, "prontopro", sito=sito, dominio=dominio_di(sito), settore=settore,
                                  citta=comune.replace("-", " ").title(), note=note)
        con.commit()
        if id_:
            nuove.append({"azienda_id": id_, "nome": nome, "comune": comune, "sito": sito or None})
    return {"imprese_nella_sitemap": len(imprese), "schede_lette": lette, "persone_saltate": saltate,
            "nuove": nuove}
