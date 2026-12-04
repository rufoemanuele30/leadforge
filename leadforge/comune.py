"""Cartella comune: più PC lavorano sugli stessi spazi senza scriversi addosso.

La cartella è sincronizzata da Drive, OneDrive o Dropbox, quindi ogni PC scrive SOLO il proprio file,
<cartella_comune>/<spazio>/<pc>.json, e non apre mai l'archivio SQLite in comune. Il file dice quali aziende
questo PC sta seguendo e chi ha chiesto di non essere contattato; gli altri PC lo leggono a ogni comando.
"""
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path

from . import db, impostazioni

FORME_SOCIETARIE = {"srl", "srls", "snc", "sas", "spa", "sapa", "scarl", "soc", "coop"}
IMPRONTA = re.compile(r"^[0-9a-f]{64}$")


def normalizza(testo):
    """Minuscole, senza accenti né punteggiatura né forme societarie (srl, snc, s.r.l. ...)."""
    t = unicodedata.normalize("NFKD", (testo or "").lower()).encode("ascii", "ignore").decode()
    t = re.sub(r"\b([a-z])\.(?=[a-z]\.|[a-z]\b)", r"\1", t)  # s.r.l. -> srl
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(w for w in t.split() if w not in FORME_SOCIETARIE)


def chiave(dominio, place_id, nome, citta):
    """Chiave di confronto: dominio se c'è, altrimenti place_id, altrimenti nome normalizzato + città."""
    if dominio:
        return "d:" + dominio.strip().lower()
    if place_id:
        return "p:" + place_id.strip()
    return f"n:{normalizza(nome)}|{normalizza(citta)}"


def _radice(imp):
    cartella = (imp.get("cartella_comune") or "").strip()
    return Path(os.path.expanduser(cartella)) if cartella else None


def _non_raggiungibile(radice):
    return f"La cartella comune non esiste o non è raggiungibile ({radice}): non vedo gli altri PC e il mio file non è aggiornato."


def costruisci_file(con, imp):
    aziende = []
    for r in con.execute(
            "SELECT a.nome, a.citta, a.dominio, a.place_id, a.stato, a.passo, a.prossimo, "
            "(SELECT MAX(c.data) FROM contatti c WHERE c.azienda_id = a.id) AS ultimo FROM aziende a "
            "WHERE a.stato <> 'nuovo' OR EXISTS (SELECT 1 FROM bozze b WHERE b.azienda_id = a.id) ORDER BY a.id"):
        aziende.append({"chiave": chiave(r["dominio"], r["place_id"], r["nome"], r["citta"]), "nome": r["nome"],
                        "citta": r["citta"], "dominio": r["dominio"], "place_id": r["place_id"], "stato": r["stato"],
                        "passo": r["passo"], "ultimo_contatto": r["ultimo"] or "", "prossimo": r["prossimo"]})
    esclusi = [r["impronta"] for r in con.execute("SELECT impronta FROM esclusi ORDER BY impronta")]
    return {"pc": impostazioni.pc_di(imp), "nome": impostazioni.nome_di(imp), "aggiornato": db.adesso(),
            "aziende": aziende, "esclusi": esclusi}


def scrivi(con, imp, spazio):
    """Scrive il file di questo PC. Restituisce un avviso (testo) se non ci riesce, altrimenti None."""
    radice = _radice(imp)
    if not radice:
        return None
    if not radice.is_dir():
        return _non_raggiungibile(radice)
    try:
        cartella = radice / spazio
        cartella.mkdir(exist_ok=True)
        contenuto = costruisci_file(con, imp)
        fd, tmp = tempfile.mkstemp(dir=cartella, prefix=".scrittura-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(contenuto, f, ensure_ascii=False, indent=1)
            os.replace(tmp, cartella / f"{contenuto['pc']}.json")
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError as errore:
        return f"Non riesco a scrivere nella cartella comune ({errore.__class__.__name__}): il tuo file non è stato aggiornato."
    return None


def _valido(dati):
    if not isinstance(dati, dict) or not isinstance(dati.get("aziende"), list) or not isinstance(dati.get("esclusi"), list):
        return None
    testo = lambda v: v if isinstance(v, str) else ""
    aziende = [{k: (x.get(k) if isinstance(x.get(k), int) and k == "passo" else testo(x.get(k)))
                for k in ("chiave", "nome", "citta", "dominio", "place_id", "stato", "passo", "ultimo_contatto", "prossimo")}
               for x in dati["aziende"] if isinstance(x, dict)]
    return {"pc": testo(dati.get("pc")), "nome": testo(dati.get("nome")), "aggiornato": testo(dati.get("aggiornato")),
            "aziende": aziende, "esclusi": [e for e in dati["esclusi"] if isinstance(e, str) and IMPRONTA.match(e)]}


def leggi_altri(imp, spazio):
    """I file degli altri PC nello stesso spazio. Restituisce (lista, avvisi); i file illeggibili si saltano."""
    radice = _radice(imp)
    if not radice:
        return [], []
    if not radice.is_dir():
        return [], [_non_raggiungibile(radice)]
    mio, altri, avvisi = impostazioni.pc_di(imp), [], []
    cartella = radice / spazio
    try:
        file = sorted(p for p in cartella.glob("*.json") if p.stem != mio) if cartella.is_dir() else []
    except OSError as errore:
        return [], [f"Non riesco a leggere la cartella comune ({errore.__class__.__name__})."]
    for p in file:
        try:
            dati = _valido(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            dati = None
        if not dati:
            avvisi.append(f"Il file {p.name} della cartella comune è illeggibile o a metà sincronizzazione: saltato.")
            continue
        dati["pc"] = dati["pc"] or p.stem
        if dati["pc"] == mio:
            continue
        altri.append(dati)
    return altri, avvisi


def leggi_proprio(imp, spazio):
    radice = _radice(imp)
    if not radice:
        return None
    try:
        return _valido(json.loads((radice / spazio / f"{impostazioni.pc_di(imp)}.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def sincronizza_esclusi(con, altri):
    """Gli esclusi degli altri PC entrano nella tabella locale. Restituisce quanti sono nuovi."""
    nuovi = 0
    for pc in altri:
        for impronta in pc["esclusi"]:
            nuovi += con.execute("INSERT OR IGNORE INTO esclusi VALUES (?, ?)", (impronta, db.oggi())).rowcount
    return nuovi


def chi(pc):
    return pc["nome"] or pc["pc"]


def trova(altri, azienda):
    """Le aziende degli altri PC che corrispondono a una riga di `aziende` (per dominio, place_id o nome + città)."""
    dominio, place_id = (azienda["dominio"] or "").lower(), azienda["place_id"] or ""
    nome, citta = normalizza(azienda["nome"]), normalizza(azienda["citta"])
    trovate = []
    for pc in altri:
        for x in pc["aziende"]:
            if ((dominio and x["dominio"].lower() == dominio) or (place_id and x["place_id"] == place_id)
                    or (nome and normalizza(x["nome"]) == nome and normalizza(x["citta"]) == citta)):
                trovate.append({"da": chi(pc), "pc": pc["pc"], "stato": x["stato"], "passo": x["passo"],
                                "ultimo_contatto": x["ultimo_contatto"], "prossimo": x["prossimo"],
                                "dal": x["ultimo_contatto"] or pc["aggiornato"][:10], "aggiornato": pc["aggiornato"]})
                break
    return trovate
