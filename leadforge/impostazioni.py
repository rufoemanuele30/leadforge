"""Impostazioni di questo PC (dati/impostazioni.json, fuori da git): chi lo usa, lo spazio di lavoro, la cartella comune."""
import hashlib
import json
import os
import re
import socket
import tempfile
import unicodedata

from . import db

NOME_GENERICO = "chi usa LeadForge"
PREDEFINITE = {"nome": "", "spazio_predefinito": "", "cartella_comune": "", "pc": ""}


def percorso():
    return db.DATI / "impostazioni.json"


def leggi():
    """Le impostazioni salvate, completate con i valori vuoti; un file illeggibile vale come file vuoto."""
    imp = dict(PREDEFINITE)
    try:
        grezzo = json.loads(percorso().read_text(encoding="utf-8"))
        if isinstance(grezzo, dict):
            imp.update({k: str(grezzo[k]) for k in PREDEFINITE if isinstance(grezzo.get(k), str)})
    except (OSError, ValueError):
        pass
    return imp


def slug(nome):
    testo = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", testo).strip("-")


def nome_di(imp):
    return imp.get("nome") or NOME_GENERICO


def pc_di(imp):
    """Nome del file nella cartella comune: lo slug del nome, o un codice stabile se il nome manca."""
    return imp.get("pc") or slug(imp.get("nome", "")) or "pc-" + hashlib.sha1(socket.gethostname().encode()).hexdigest()[:6]


def salva(imp):
    db.DATI.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=db.DATI, prefix=".impostazioni-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({k: imp.get(k, "") for k in PREDEFINITE}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, percorso())


def aggiorna(nome=None, spazio=None, cartella=None):
    imp = leggi()
    if nome is not None:
        if not slug(nome):
            raise SystemExit("Il nome deve contenere almeno una lettera o un numero.")
        imp["nome"] = nome.strip()
        imp["pc"] = slug(nome)
    if spazio is not None:
        if spazio not in db.SPAZI:
            raise SystemExit(f"Spazio sconosciuto: {spazio}. Spazi: {', '.join(db.SPAZI)}")
        imp["spazio_predefinito"] = spazio
    if cartella is not None:
        imp["cartella_comune"] = cartella.strip()
    salva(imp)
    return imp


def mostra(imp):
    cartella = imp.get("cartella_comune", "")
    return {**imp, "pc": pc_di(imp), "nome_usato": nome_di(imp),
            "cartella_comune_raggiungibile": bool(cartella) and os.path.isdir(os.path.expanduser(cartella))}
