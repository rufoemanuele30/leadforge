"""Stati e sequenza dei contatti: al massimo 3 messaggi a 4 giorni l'uno dall'altro, poi si chiude.

Regola: il primo messaggio non vende, offre qualcosa; nessuno riceve un quarto messaggio.
I messaggi li manda sempre una persona.

Dal 12/12/2026 il primo contatto è la visita (il giro, formazione/vendita/acquisizione-dal-vivo/STRATEGIA.md):
visite e messaggi insieme sono al massimo 5 passaggi; email e WhatsApp solo con il consenso del titolare
(Garante, provv. n. 351 del 14/05/2026).
"""
from . import db

# «intervista»: imprese che hanno accettato di raccontarci come lavorano (ALL2SOLVE), prima di qualsiasi vendita.
# «visitato»: siamo passati di persona e non c'è ancora un secondo incontro fissato.
STATI = ("nuovo", "scelto", "visitato", "in_sequenza", "risposto", "intervista", "call", "proposta", "cliente", "perso", "scartato")
MAX_MESSAGGI = 3
MAX_PASSAGGI = 5
GIORNI_TRA_MESSAGGI = 4
GIORNI_TRA_VISITE = 7

# Esito della visita → stato dell'azienda. «incontro» = secondo incontro fissato, cioè lo scopo della prima visita.
ESITI_VISITA = {"assente": "visitato", "parlato": "visitato", "incontro": "call", "no": "perso"}
# Canali scritti per cui serve il consenso prima del primo messaggio promozionale (art. 130 Codice privacy).
CANALI_CON_CONSENSO = ("email", "whatsapp")
# Stati in cui il titolare ci ha già risposto o incontrato: la conversazione è aperta.
STATI_IN_CONVERSAZIONE = ("risposto", "intervista", "call", "proposta", "cliente")


def passaggi(azienda):
    return (azienda["visite"] or 0) + (azienda["passo"] or 0)


def aggiungi_consenso(con, azienda_id, canali, come):
    """Annota i canali scritti accettati dal titolare, con data e modo («detto a voce in visita»)."""
    attuale = con.execute("SELECT consenso FROM aziende WHERE id = ?", (azienda_id,)).fetchone()
    if attuale is None:
        raise SystemExit(f"Nessuna azienda con id {azienda_id}.")
    voce = f"{','.join(canali)} {db.oggi()}: {come}"
    nuovo = f"{attuale['consenso']}; {voce}" if attuale["consenso"] else voce
    con.execute("UPDATE aziende SET consenso = ? WHERE id = ?", (nuovo, azienda_id))
    return nuovo


def ha_consenso(azienda, canale):
    # Ogni voce è «canale1,canale2 AAAA-MM-GG: come», separata da «; ».
    return any(canale in parte.split(" ", 1)[0].split(",") for parte in (azienda["consenso"] or "").split("; ") if parte)


def registra_visita(con, azienda_id, esito, nota="", prossimo="", consenso=None):
    """Una visita di persona: conta nei 5 passaggi e sposta lo stato secondo l'esito."""
    azienda = con.execute("SELECT * FROM aziende WHERE id = ?", (azienda_id,)).fetchone()
    if not azienda:
        raise SystemExit(f"Nessuna azienda con id {azienda_id}.")
    if esito not in ESITI_VISITA:
        raise SystemExit(f"Esito sconosciuto: {esito}. Esiti: {', '.join(ESITI_VISITA)}")
    if passaggi(azienda) >= MAX_PASSAGGI and esito != "no":
        raise SystemExit(f"Ha già avuto {MAX_PASSAGGI} passaggi (visite e messaggi): si chiude, non si torna. "
                         "Segna «perso» con il motivo.")
    visite = (azienda["visite"] or 0) + 1
    stato = ESITI_VISITA[esito]
    chiusa = False
    if stato == "visitato" and visite + (azienda["passo"] or 0) >= MAX_PASSAGGI:
        stato, chiusa = "perso", True  # quinto passaggio senza secondo incontro: si chiude
    if stato == "perso":
        prossimo = ""
    elif not prossimo and stato == "visitato":
        prossimo = db.fra_giorni(GIORNI_TRA_VISITE)
    con.execute("UPDATE aziende SET visite = ?, stato = ?, prossimo = ? WHERE id = ?", (visite, stato, prossimo, azienda_id))
    testo = f"visita {visite}: {esito}. {nota}".strip()
    if chiusa:
        testo += f" Chiusa: {MAX_PASSAGGI} passaggi senza secondo incontro."
    con.execute("INSERT INTO contatti (azienda_id, data, canale, tipo, nota) VALUES (?, ?, 'di persona', 'visita', ?)",
                (azienda_id, db.oggi(), testo))
    if consenso:
        aggiungi_consenso(con, azienda_id, consenso, "detto a voce in visita")
    con.commit()
    return {"visita": visite, "passaggi": f"{visite + (azienda['passo'] or 0)}/{MAX_PASSAGGI}", "stato": stato,
            "prossimo": prossimo, "chiusa": chiusa}


def registra_messaggio(con, azienda_id, canale, nota=""):
    azienda = con.execute("SELECT passo, visite, stato FROM aziende WHERE id = ?", (azienda_id,)).fetchone()
    if not azienda:
        raise SystemExit(f"Nessuna azienda con id {azienda_id}.")
    if azienda["passo"] >= MAX_MESSAGGI:
        raise SystemExit(f"Ha già ricevuto {MAX_MESSAGGI} messaggi: niente quarto messaggio. Segna «perso» o aspetta una risposta.")
    if passaggi(azienda) >= MAX_PASSAGGI and azienda["stato"] not in STATI_IN_CONVERSAZIONE:
        raise SystemExit(f"Ha già avuto {MAX_PASSAGGI} passaggi (visite e messaggi) senza risposta: si chiude.")
    passo = azienda["passo"] + 1
    # Dopo il terzo messaggio la data serve a chiudere: se entro 4 giorni non risponde, diventa «perso».
    prossimo = db.fra_giorni(GIORNI_TRA_MESSAGGI)
    # Un messaggio dentro una conversazione già aperta (es. il riepilogo dopo l'incontro) non la riporta in sequenza.
    stato = azienda["stato"] if azienda["stato"] in STATI_IN_CONVERSAZIONE else "in_sequenza"
    if stato != "in_sequenza":
        # In una conversazione aperta la data già fissata (es. il secondo incontro) non si perde.
        gia = con.execute("SELECT prossimo FROM aziende WHERE id = ?", (azienda_id,)).fetchone()["prossimo"]
        prossimo = max(prossimo, gia or "")
    con.execute("UPDATE aziende SET passo = ?, stato = ?, prossimo = ? WHERE id = ?", (passo, stato, prossimo, azienda_id))
    con.execute("INSERT INTO contatti (azienda_id, data, canale, tipo, nota) VALUES (?, ?, ?, 'mandato', ?)",
                (azienda_id, db.oggi(), canale, f"messaggio {passo}/{MAX_MESSAGGI}. {nota}".strip()))
    con.commit()
    return passo, prossimo


def registra(con, azienda_id, tipo, nota="", canale="", stato=None, prossimo=""):
    """Risposta, call o nota; può cambiare stato e data del prossimo passo."""
    con.execute("INSERT INTO contatti (azienda_id, data, canale, tipo, nota) VALUES (?, ?, ?, ?, ?)",
                (azienda_id, db.oggi(), canale, tipo, nota))
    if stato:
        if stato not in STATI:
            raise SystemExit(f"Stato sconosciuto: {stato}. Stati: {', '.join(STATI)}")
        con.execute("UPDATE aziende SET stato = ? WHERE id = ?", (stato, azienda_id))
    con.execute("UPDATE aziende SET prossimo = ? WHERE id = ?", (prossimo, azienda_id))
    con.commit()


def da_fare_oggi(con):
    """Chi va ricontattato oggi o è in ritardo. Dopo il terzo messaggio senza risposta si chiude da solo."""
    chiusi = con.execute(
        "UPDATE aziende SET stato = 'perso', prossimo = '' WHERE stato = 'in_sequenza' AND passo >= ? "
        "AND prossimo <> '' AND prossimo <= ?", (MAX_MESSAGGI, db.oggi())).rowcount
    con.commit()
    righe = con.execute(
        "SELECT id, nome, stato, passo, prossimo FROM aziende WHERE prossimo <> '' AND prossimo <= ? "
        "ORDER BY prossimo", (db.oggi(),)).fetchall()
    return righe, chiusi
