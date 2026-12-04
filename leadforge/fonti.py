"""Da dove arrivano le aziende: API ufficiale Google Places, file CSV, inserimento a mano.

Niente scraping di Maps, Instagram, Facebook o LinkedIn: violano i termini delle piattaforme
e mettono a rischio gli account (era il difetto del LeadForge 1).
"""
import csv
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from . import db

CHIAVE = db.DATI / "places_key.txt"
URL_RICERCA = "https://places.googleapis.com/v1/places:searchText"
URL_DETTAGLI = "https://places.googleapis.com/v1/places/{}"

# Campi chiesti: voto e numero di recensioni portano la ricerca allo SKU Enterprise
# (1.000 chiamate gratis al mese nel 2026, fino a 20 aziende per chiamata). Da ricontrollare su
# developers.google.com/maps/billing-and-pricing/pricing prima di cambiare i campi.
CAMPI_RICERCA = ",".join([
    "places.id", "places.displayName", "places.formattedAddress", "places.websiteUri",
    "places.nationalPhoneNumber", "places.rating", "places.userRatingCount",
    "places.primaryTypeDisplayName", "places.businessStatus", "places.googleMapsUri", "nextPageToken",
])
CAMPI_RECENSIONI = "reviews"  # SKU Enterprise + Atmosphere


def dominio_di(url):
    if not url:
        return ""
    url = url if "://" in url else "https://" + url
    host = urlparse(url).netloc.lower().split(":")[0]
    return host.removeprefix("www.")


def _chiave():
    chiave = os.environ.get("GOOGLE_PLACES_KEY") or (CHIAVE.read_text().strip() if CHIAVE.exists() else "")
    if not chiave:
        raise SystemExit(
            f"Manca la chiave Google Places. Chi usa LeadForge la crea su console.cloud.google.com e la salva in {CHIAVE} "
            "(il file è fuori da git). Vedi LEGGIMI.md, «Chiave Google»."
        )
    return chiave


def _chiama(url, campi, corpo=None):
    dati = json.dumps(corpo).encode() if corpo is not None else None
    richiesta = Request(url, data=dati, method="POST" if dati else "GET", headers={
        "Content-Type": "application/json",
        "X-Goog-Api-Key": _chiave(),
        "X-Goog-FieldMask": campi,
    })
    try:
        with urlopen(richiesta, timeout=20) as risposta:
            return json.load(risposta)
    except HTTPError as errore:
        raise SystemExit(f"Google Places ha risposto {errore.code}: {errore.read().decode(errors='ignore')[:400]}")


def cerca_places(con, testo, citta, settore, pagine=1):
    """Ricerca testuale («dentista Roma Prati»). Ogni pagina è una chiamata e porta fino a 20 aziende."""
    nuove, viste, token = 0, 0, None
    for _ in range(max(1, min(pagine, 3))):
        corpo = {"textQuery": f"{testo} {citta}".strip(), "languageCode": "it", "regionCode": "IT", "pageSize": 20}
        if token:
            corpo["pageToken"] = token
        risposta = _chiama(URL_RICERCA, CAMPI_RICERCA, corpo)
        for luogo in risposta.get("places", []):
            viste += 1
            if luogo.get("businessStatus") not in (None, "OPERATIONAL"):
                continue
            google = {
                "voto": luogo.get("rating"),
                "recensioni": luogo.get("userRatingCount"),
                "telefono": luogo.get("nationalPhoneNumber", ""),
                "indirizzo": luogo.get("formattedAddress", ""),
                "tipo": luogo.get("primaryTypeDisplayName", {}).get("text", ""),
                "maps": luogo.get("googleMapsUri", ""),
            }
            sito = luogo.get("websiteUri", "")
            prima = con.execute("SELECT 1 FROM aziende WHERE place_id = ?", (luogo["id"],)).fetchone()
            aggiunta = db.aggiungi_azienda(
                con, luogo.get("displayName", {}).get("text", "—"), "places", sito=sito, dominio=dominio_di(sito),
                settore=settore or google["tipo"], citta=citta, place_id=luogo["id"], google=google,
            )
            nuove += bool(aggiunta and not prima)
        token = risposta.get("nextPageToken")
        if not token:
            break
    con.commit()
    return viste, nuove


def leggi_recensioni(con, azienda_id):
    """Testo delle recensioni (al massimo 5, scelte da Google) per cercare i segnali di problemi."""
    riga = con.execute("SELECT place_id, google FROM aziende WHERE id = ?", (azienda_id,)).fetchone()
    if not riga or not riga["place_id"]:
        return []
    risposta = _chiama(URL_DETTAGLI.format(riga["place_id"]), CAMPI_RECENSIONI)
    testi = [r.get("text", {}).get("text", "") for r in risposta.get("reviews", [])]
    google = json.loads(riga["google"]) if riga["google"] else {}
    google["testi_recensioni"] = [t for t in testi if t]
    con.execute("UPDATE aziende SET google = ?, google_letto = ? WHERE id = ?",
                (json.dumps(google, ensure_ascii=False), db.adesso(), azienda_id))
    con.commit()
    return testi


# Intestazioni accettate nei CSV (fiere, elenchi della Camera di Commercio, contatti passati da colleghi o partner).
ALIAS = {
    "nome": ("nome", "name", "azienda", "ragione sociale"),
    "sito": ("sito", "website", "web", "url"),
    "settore": ("settore", "categoria", "category"),
    "citta": ("citta", "città", "city", "comune"),
    "note": ("note", "notes", "segnale"),
    "fonte": ("fonte", "source", "chi"),
}


def importa_csv(con, percorso):
    percorso = Path(percorso)
    with percorso.open(encoding="utf-8-sig", newline="") as f:
        campione = f.read(4096)
        f.seek(0)
        lettore = csv.DictReader(f, dialect=csv.Sniffer().sniff(campione, delimiters=",;\t"))
        mappa = {campo: next((h for h in lettore.fieldnames or [] if h.strip().lower() in alias), None)
                 for campo, alias in ALIAS.items()}
        if not mappa["nome"]:
            raise SystemExit(f"Nel CSV manca la colonna del nome (una tra: {', '.join(ALIAS['nome'])}).")
        nuove = saltate = 0
        for riga in lettore:
            valore = lambda c: (riga.get(mappa[c]) or "").strip() if mappa[c] else ""
            if not valore("nome"):
                continue
            fonte = f"rete:{valore('fonte')}" if valore("fonte") else f"csv:{percorso.name}"
            id_ = db.aggiungi_azienda(con, valore("nome"), fonte, sito=valore("sito"), dominio=dominio_di(valore("sito")),
                                      settore=valore("settore"), citta=valore("citta"), note=valore("note"))
            nuove += id_ is not None
            saltate += id_ is None
    con.commit()
    return nuove, saltate
