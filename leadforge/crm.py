"""Stati e sequenza dei contatti: al massimo 3 messaggi a 4 giorni l'uno dall'altro, poi si chiude.

Regola: il primo messaggio non vende, offre qualcosa; nessuno riceve un quarto messaggio.
I messaggi li manda sempre una persona.
"""
from . import db

# «intervista»: imprese che hanno accettato di raccontarci come lavorano (ALL2SOLVE), prima di qualsiasi vendita.
STATI = ("nuovo", "scelto", "in_sequenza", "risposto", "intervista", "call", "proposta", "cliente", "perso", "scartato")
MAX_MESSAGGI = 3
GIORNI_TRA_MESSAGGI = 4


def registra_messaggio(con, azienda_id, canale, nota=""):
    azienda = con.execute("SELECT passo, stato FROM aziende WHERE id = ?", (azienda_id,)).fetchone()
    if not azienda:
        raise SystemExit(f"Nessuna azienda con id {azienda_id}.")
    if azienda["passo"] >= MAX_MESSAGGI:
        raise SystemExit(f"Ha già ricevuto {MAX_MESSAGGI} messaggi: niente quarto messaggio. Segna «perso» o aspetta una risposta.")
    passo = azienda["passo"] + 1
    # Dopo il terzo messaggio la data serve a chiudere: se entro 4 giorni non risponde, diventa «perso».
    prossimo = db.fra_giorni(GIORNI_TRA_MESSAGGI)
    con.execute("UPDATE aziende SET passo = ?, stato = 'in_sequenza', prossimo = ? WHERE id = ?", (passo, prossimo, azienda_id))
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
