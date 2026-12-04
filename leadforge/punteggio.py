"""Punteggio «opportunità» con tre lenti, ognuna con i suoi motivi scritti.

Le prime due servono ALL2DIGITAL (siti e automazioni), la terza ALL2SOLVE (software per le imprese di pulizia).

- lente «sito»: reputazione reale forte e sito che non le rende giustizia.
- lente «automazioni»: molto lavoro che passa a mano da una persona.
- lente «pulizie»: imprese di pulizia con squadre e lavoro ricorrente.

Ogni motivo è una frase che si può citare in un messaggio o in una call: niente punti senza motivo.
"""
import json
from datetime import date

from .controllo import FIRME

SETTORI_PRENOTAZIONE = ("dentist", "odontoiatr", "medic", "fisioterap", "estetic", "parrucch", "barbier", "ristorant",
                        "palestr", "veterinar", "osteopat", "nutrizion", "psicolog", "autoscuol", "officin", "spa",
                        "centro benessere", "tatu", "poliambulator", "clinic")
SETTORI_DOCUMENTI = ("legal", "avvocat", "commercialist", "notai", "immobiliar", "assicura", "edil", "costruzion",
                     "impianti", "logistic", "trasport", "spedizion", "ingrosso", "consulen", "condomin", "ingegner",
                     "architett", "geometr", "serramenti", "infissi", "agenzia viaggi", "caf ", "patronato")

# Frasi delle recensioni che indicano un processo che si inceppa (risposte, attese, preventivi).
# TODO(chi usa LeadForge): questa lista è scritta a tavolino; chi parla con le aziende sa come si lamentano davvero i
# clienti italiani. Aggiungi o togli frasi (minuscole, anche pezzi di parola) guardando recensioni vere.
SEGNALI_RECENSIONI = (
    "non rispond", "mai rispost", "irraggiungibil", "telefono sempre", "squilla a vuoto", "nessuna risposta",
    "attesa", "aspettato", "ritardo", "preventivo", "mai richiamat", "richiamare", "disorganizz", "email",
    "prenotazione", "fattura", "lentezza",
)


def _google(azienda):
    return json.loads(azienda["google"]) if azienda["google"] else {}


def _sito_ignoto(azienda):
    """Le fonti senza sito (ProntoPro) non dicono che il sito manca: dicono che non lo sappiamo."""
    return "sito non trovato" in (azienda["note"] or "")


def _classe(punti):
    return "A" if punti >= 60 else "B" if punti >= 40 else "C" if punti >= 20 else "D"


def lente_sito(azienda, sito):
    g, m = _google(azienda), []
    voto, recensioni = g.get("voto") or 0, g.get("recensioni") or 0
    stato = sito.get("stato", "assente") if sito else "non controllato"
    problemi_sito = 0

    if stato == "assente" and _sito_ignoto(azienda):
        m.append((0, "Sito non ancora cercato: trovalo e salvalo con «sito <id> <url>»"))
    elif stato == "assente":
        m.append((30, "Non ha un sito: chi la cerca trova solo la scheda Google"))
        problemi_sito += 1
    elif stato == "rotto":
        m.append((30, f"Il sito non si apre ({sito.get('errore', 'errore')})"))
        problemi_sito += 1
    elif stato == "vivo":
        if not sito.get("https"):
            m.append((12, "Il sito non è in HTTPS: il browser lo segna «non sicuro»"))
        if not sito.get("viewport"):
            m.append((15, "Il sito non è fatto per il telefono (manca il viewport)"))
        if (sito.get("html_s") or 0) > 3:
            m.append((10, f"Da telefono la home impiega {sito['html_s']} s solo per arrivare"))
        costruttore = next((s.split("_")[1] for s in sito.get("segnali", []) if s.startswith("costruttore_")), None)
        if costruttore:
            m.append((8, f"Fatto con un costruttore ({costruttore}): margine su velocità e identità"))
        anno = sito.get("anno_copyright")
        if anno and anno < date.today().year - 2:
            m.append((8, f"Copyright fermo al {anno}: il sito non viene curato"))
        if not sito.get("descrizione"):
            m.append((5, "Manca la descrizione per Google"))
        if sito.get("h1") != 1:
            m.append((4, f"Titoli principali (H1): {sito.get('h1')} invece di 1"))
        if not sito.get("schema"):
            m.append((4, "Nessun dato strutturato: Google e le AI capiscono meno chi sono"))
        if not {"analytics", "pixel_meta"} & set(sito.get("segnali", [])):
            m.append((6, "Nessuna misura delle visite: se fanno pubblicità non sanno cosa rende"))
        if not sito.get("partita_iva"):
            m.append((3, "Partita IVA non trovata in home (obbligatoria sul sito): da controllare a mano"))
        problemi_sito = sum(1 for p, _ in m if p >= 8)
    else:
        m.append((0, "Sito non ancora controllato: lancia «controlla»"))

    if voto >= 4.4 and recensioni >= 50 and problemi_sito:
        m.append((12, f"Reputazione forte ({voto} su {recensioni} recensioni) che il sito non racconta"))
    elif 0 < recensioni < 10:
        m.append((-10, f"Solo {recensioni} recensioni: attività piccola, budget probabilmente basso"))
    return m


def lente_automazioni(azienda, sito):
    g, m = _google(azienda), []
    recensioni = g.get("recensioni") or 0
    settore = f" {azienda['settore']} {g.get('tipo', '')} ".lower()
    segnali = set(sito.get("segnali", [])) if sito else set()

    if recensioni >= 100:
        m.append((15, f"Molti clienti ({recensioni} recensioni): tante richieste da gestire"))
    elif recensioni >= 40:
        m.append((8, f"Clientela regolare ({recensioni} recensioni)"))
    if sito and sito.get("stato") == "vivo":
        canali = {"prenotazione", "chat", "whatsapp"} & segnali
        if not canali and not sito.get("moduli"):
            m.append((20, "Dalla home si contatta solo per telefono o email: ogni richiesta passa da una persona"))
        if "chat" in segnali:
            m.append((-8, "Ha già una chat sul sito"))
        if "negozio" in segnali:
            m.append((10, "Vende online: ordini, schede prodotto e assistenza si possono automatizzare"))
        if "lavora_con_noi" in segnali:
            m.append((8, "Cerca personale: ha più lavoro di quanto riesce a fare"))
        if "newsletter" not in segnali:
            m.append((4, "Nessuna lista clienti: chi ha già comprato non viene ricontattato"))
    elif sito and sito.get("stato") == "assente" and not _sito_ignoto(azienda):
        m.append((4, "Senza sito: probabilmente tutto passa da telefono e WhatsApp"))
    if any(s in settore for s in SETTORI_PRENOTAZIONE) and "prenotazione" not in segnali:
        m.append((12, "Settore che vive di appuntamenti, ma non si prenota online"))
    if any(s in settore for s in SETTORI_DOCUMENTI):
        m.append((12, "Settore con molti preventivi, pratiche e documenti"))
    trovate = [(s, t) for t in g.get("testi_recensioni", []) for s in SEGNALI_RECENSIONI if s in t.lower()]
    for frase, testo in trovate[:3]:
        inizio = max(0, testo.lower().find(frase) - 40)
        m.append((6, f"Una recensione: «…{testo[inizio:inizio + 110].strip()}…»"))
    return m


SETTORI_PULIZIE = ("pulizi", "cleaning", "sanificaz", "multiserviz", "facility")

# Frasi delle recensioni che, per un'impresa di pulizia, dicono che turni e squadre si gestiscono a fatica.
# TODO(chi usa LeadForge): come sopra, sono scritte a tavolino; arricchiscile leggendo recensioni vere.
SEGNALI_RECENSIONI_PULIZIE = (
    "non si sono presentat", "non si è presentat", "puntual", "in ritardo", "sempre persone diverse",
    "cambiano sempre", "non hanno pulito", "ore fatturate", "sostitut",
)


def _testo_pulizie(azienda):
    """Segnali presi dal testo che l'azienda scrive di sé (note: descrizione su ProntoPro, segnalazioni)."""
    note = (azienda["note"] or "").lower()
    chiavi = ("squadre", "condomini", "uffici", "case_vacanza", "sanificazione", "preventivo", "organizzata", "lavora_con_noi")
    return {k for k in chiavi if any(f in note for f in FIRME[k])}


def lente_pulizie(azienda, sito):
    """ALL2SOLVE, imprese di pulizia: premia chi ha squadre e lavoro ricorrente da organizzare."""
    g, m = _google(azienda), []
    settore = f" {azienda['settore']} {g.get('tipo', '')} {azienda['nome']} ".lower()
    if not any(s in settore for s in SETTORI_PULIZIE):
        return [(0, "Non è un'impresa di pulizia: lente non applicabile")]
    segnali = (set(sito.get("segnali", [])) if sito else set()) | _testo_pulizie(azienda)
    recensioni = g.get("recensioni") or 0

    if "squadre" in segnali:
        m.append((15, "Lavora con squadre di operatori: turni, presenze e ore da organizzare ogni settimana"))
    if "lavora_con_noi" in segnali:
        m.append((12, "Cerca personale: la squadra cresce e organizzarla a mano diventa più difficile"))
    if "condomini" in segnali:
        m.append((10, "Pulisce condomini: interventi ricorrenti da pianificare e da rendicontare agli amministratori"))
    if "case_vacanza" in segnali:
        m.append((10, "Lavora con case vacanza: pulizie legate ai check-out, orari che cambiano ogni giorno"))
    if "uffici" in segnali:
        m.append((6, "Pulisce uffici e negozi: contratti ricorrenti con orari fissi"))
    if "organizzata" in segnali:
        m.append((8, "Struttura organizzata (appalti o certificazioni): ha già processi da far girare meglio"))
    if "sanificazione" in segnali:
        m.append((4, "Fa anche sanificazioni: servizi diversi da tenere in ordine"))
    if "preventivo" in segnali and not {"chat", "prenotazione"} & segnali:
        m.append((6, "Preventivi chiesti a mano: ogni richiesta passa da una persona"))
    if "area_clienti" in segnali:
        m.append((-6, "Ha già un'area clienti sul sito: forse usa un gestionale"))
    if azienda["fonte"].startswith("prontopro"):
        m.append((5, "Paga per ricevere richieste su ProntoPro: cerca clienti nuovi e conosce gli strumenti online"))
    if recensioni >= 30:
        m.append((8, f"Clientela regolare ({recensioni} recensioni)"))
    elif 0 < recensioni < 5:
        m.append((-8, f"Solo {recensioni} recensioni: forse lavora da sola o quasi"))
    trovate = [(s, t) for t in g.get("testi_recensioni", []) for s in SEGNALI_RECENSIONI_PULIZIE if s in t.lower()]
    for frase, testo in trovate[:3]:
        inizio = max(0, testo.lower().find(frase) - 40)
        m.append((6, f"Una recensione: «…{testo[inizio:inizio + 110].strip()}…»"))
    return m


LENTI = {"sito": lente_sito, "automazioni": lente_automazioni, "pulizie": lente_pulizie}


def calcola(azienda, sito, osservazioni=(), lenti=None):
    """{lente: (punti 0-100, classe, motivi)} per le lenti date (di default tutte). Le osservazioni sono i motivi verificati dalla chat."""
    risultato = {}
    for nome, lente in LENTI.items():
        if lenti is not None and nome not in lenti:
            continue
        verificati = [(o["punti"], f"[verificato] {o['motivo']}") for o in osservazioni if o["lente"] == nome]
        motivi = sorted(lente(azienda, sito) + verificati, key=lambda x: -x[0])
        punti = max(0, min(100, sum(p for p, _ in motivi)))
        risultato[nome] = (punti, _classe(punti), motivi)
    return risultato
