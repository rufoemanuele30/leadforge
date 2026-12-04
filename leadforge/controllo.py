"""Controllo del sito di un'azienda, da telefono: raggiungibilità, velocità, basi SEO e i segnali
che dicono come lavora (prenotazioni, chat, moduli, pixel, newsletter, negozio, partita IVA).

Solo la home e la sitemap, con un'unica richiesta per pagina: è un controllo da prospezione,
non un audit. Per l'audit vero si usano gli script delle skill (audit_ui, seo-page...).
"""
import re
import socket
import ssl
import time
from datetime import date
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

UA_TELEFONO = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/130.0 Mobile Safari/537.36")
MAX_BYTE = 3_000_000

# Firme cercate nell'HTML. Chiave = segnale, valore = frammenti (minuscoli).
FIRME = {
    "costruttore_wix": ("static.wixstatic.com", "wix.com website builder", "x-wix"),
    "costruttore_jimdo": ("jimdo",),
    "costruttore_altro": ("business.site", "altervista", "weebly", "webnode", "site123", "godaddysites"),
    "wordpress": ("wp-content", "wp-includes"),
    "shopify": ("cdn.shopify.com",),
    "squarespace": ("squarespace",),
    "prenotazione": ("calendly", "fresha", "treatwell", "miodottore", "booksy", "setmore", "acuityscheduling",
                     "simplybook", "zenchef", "thefork", "quandoo", "opentable", "prenota online", "prenotazione online",
                     "book now", "youcanbook", "bookingmood", "planyo", "idoctors", "uala"),
    "chat": ("tidio", "intercom", "crisp.chat", "tawk.to", "livechatinc", "zendesk", "hs-scripts", "drift.com",
             "botpress", "chatbase", "voiceflow"),
    "whatsapp": ("wa.me/", "api.whatsapp.com", "whatsapp://"),
    "pixel_meta": ("connect.facebook.net", "fbq("),
    "analytics": ("googletagmanager.com", "gtag(", "google-analytics.com", "plausible.io", "matomo"),
    "newsletter": ("mailchimp", "list-manage.com", "brevo", "sendinblue", "klaviyo", "mailerlite", "newsletter"),
    "negozio": ("woocommerce", "cdn.shopify.com", "add-to-cart", "aggiungi al carrello", "carrello"),
    "cookie": ("iubenda", "cookiebot", "cookieyes", "complianz", "cookie-law-info", "onetrust"),
    "lavora_con_noi": ("lavora con noi", "lavora-con-noi", "careers", "posizioni aperte", "candidati"),
    # Niente «login» o «accedi»: stanno nel codice di quasi ogni sito WordPress o Wix (falso segnale, 14/11).
    "area_clienti": ("area riservata", "area clienti", "portale clienti"),
    # Segnali per la lente «pulizie» (ALL2SOLVE): con chi lavorano e quanto sono organizzati.
    "squadre": ("squadre", "operatori", "personale qualificato", "nostri addetti", "dipendenti", "collaboratori"),
    "condomini": ("condomin",),
    "uffici": ("pulizia uffici", "pulizie uffici", "uffici e aziende", "negozi", "studi medici"),
    "case_vacanza": ("case vacanza", "casa vacanza", "airbnb", "affitti brevi", "b&b", "check-out", "checkout"),
    "sanificazione": ("sanificazion",),
    "preventivo": ("preventivo", "sopralluogo gratuito"),
    "organizzata": ("iso 9001", "iso 14001", "sa8000", "appalti", "enti pubblici", "pubblica amministrazione"),
}
RE_ANNO = re.compile(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?((?:19|20)\d{2})", re.I)
RE_PIVA = re.compile(r"(?:p\.?\s?iva|partita\s+iva|vat)\D{0,15}(?:it)?\s?(\d{11})", re.I)


class _Lettore(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titolo, self.descrizione, self.viewport = "", "", False
        self.h1, self.moduli, self.immagini, self.immagini_senza_alt = 0, 0, 0, 0
        self.schema, self.link_interni, self.tel, self.mail = [], set(), False, False
        self._in_titolo = self._in_ldjson = False
        self.base = ""

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "title":
            self._in_titolo = True
        elif tag == "meta":
            nome = a.get("name", "").lower()
            if nome == "description":
                self.descrizione = a.get("content", "").strip()
            elif nome == "viewport":
                self.viewport = True
        elif tag == "h1":
            self.h1 += 1
        elif tag == "form":
            self.moduli += 1
        elif tag == "img":
            self.immagini += 1
            self.immagini_senza_alt += not a.get("alt", "").strip()
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._in_ldjson = True
        elif tag == "a":
            href = a.get("href", "")
            self.tel |= href.startswith("tel:")
            self.mail |= href.startswith("mailto:")
            assoluto = urljoin(self.base, href)
            if urlparse(assoluto).netloc == urlparse(self.base).netloc:
                self.link_interni.add(assoluto.split("#")[0])

    def handle_endtag(self, tag):
        self._in_titolo = self._in_titolo and tag != "title"
        self._in_ldjson = self._in_ldjson and tag != "script"

    def handle_data(self, data):
        if self._in_titolo:
            self.titolo += data
        if self._in_ldjson:
            self.schema += re.findall(r'"@type"\s*:\s*"([^"]+)"', data)


def _scarica(url, timeout):
    richiesta = Request(url, headers={"User-Agent": UA_TELEFONO, "Accept-Language": "it-IT,it;q=0.9"})
    inizio = time.perf_counter()
    with urlopen(richiesta, timeout=timeout, context=ssl.create_default_context()) as risposta:
        primo_byte = time.perf_counter() - inizio
        corpo = risposta.read(MAX_BYTE)
        return risposta, corpo, primo_byte, time.perf_counter() - inizio


def controlla_sito(sito, timeout=12):
    """Restituisce un dizionario serializzabile. stato: assente, rotto, vivo."""
    esito = {"stato": "assente", "url": sito, "controllato": date.today().isoformat()}
    if not sito:
        return esito
    url = sito if "://" in sito else "https://" + sito
    try:
        risposta, corpo, primo_byte, totale = _scarica(url, timeout)
    except ssl.SSLError as errore:
        esito.update(stato="rotto", errore=f"certificato HTTPS non valido ({errore.reason})")
        return esito
    except HTTPError as errore:
        esito.update(stato="rotto" if errore.code >= 500 or errore.code == 404 else "bloccato", errore=f"HTTP {errore.code}")
        return esito
    except (URLError, TimeoutError, socket.timeout, OSError) as errore:
        motivo = str(getattr(errore, "reason", errore))
        esito.update(stato="rotto", errore="dominio inesistente" if "getaddrinfo" in motivo else motivo[:160])
        return esito

    finale = risposta.geturl()
    testo = corpo.decode(risposta.headers.get_content_charset() or "utf-8", errors="ignore")
    basso = testo.lower() + " " + str(risposta.headers).lower()
    lettore = _Lettore()
    lettore.base = finale
    try:
        lettore.feed(testo)
    except Exception:  # HTML malformato: teniamo quello che è stato letto
        pass
    anni = [int(a) for a in RE_ANNO.findall(testo)]
    esito.update(
        stato="vivo",
        url_finale=finale,
        https=finale.startswith("https://"),
        primo_byte_s=round(primo_byte, 2),
        html_s=round(totale, 2),
        html_kb=round(len(corpo) / 1024),
        titolo=re.sub(r"\s+", " ", lettore.titolo).strip()[:160],
        descrizione=lettore.descrizione[:300],
        viewport=lettore.viewport,
        h1=lettore.h1,
        moduli=lettore.moduli,
        immagini=lettore.immagini,
        immagini_senza_alt=lettore.immagini_senza_alt,
        schema=sorted(set(lettore.schema)),
        link_interni=len(lettore.link_interni),
        telefono_cliccabile=lettore.tel,
        email_cliccabile=lettore.mail,
        anno_copyright=max(anni) if anni else None,
        partita_iva=bool(RE_PIVA.search(testo)),
        segnali=sorted(s for s, frammenti in FIRME.items() if any(f in basso for f in frammenti)),
    )
    esito["sitemap"] = _esiste(urljoin(finale, "/sitemap.xml"), timeout)
    return esito


def _esiste(url, timeout):
    try:
        with urlopen(Request(url, headers={"User-Agent": UA_TELEFONO}), timeout=timeout) as r:
            return r.status == 200
    except (HTTPError, URLError, TimeoutError, socket.timeout, OSError, ssl.SSLError):
        return False
