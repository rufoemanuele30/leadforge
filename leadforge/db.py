"""Archivio SQLite di LeadForge: aziende, controlli dei siti, contatti e opt-out."""
import hashlib
import json
import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

DATI = Path(os.environ.get("LEADFORGE_DATI") or Path(__file__).resolve().parent.parent / "dati")

# Due spazi separati, ognuno con il suo archivio (dati/<spazio>.sqlite) e le sue lenti di punteggio.
SPAZI = {"all2digital": ("sito", "automazioni"), "all2solve": ("pulizie",)}
SPAZIO = None  # lo spazio dell'archivio aperto, impostato da apri()

# I contenuti di Google Places (voto, recensioni, telefono, indirizzo) si tengono al massimo
# 30 giorni; il place_id si tiene. Vedi LEGGIMI.md, «Regole sui dati».
GIORNI_DATI_GOOGLE = 30

SCHEMA = """
CREATE TABLE IF NOT EXISTS aziende (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    sito TEXT DEFAULT '',
    dominio TEXT DEFAULT '',
    settore TEXT DEFAULT '',
    citta TEXT DEFAULT '',
    fonte TEXT NOT NULL,              -- places, csv:<file>, manuale, rete:<chi>
    place_id TEXT UNIQUE,
    google TEXT DEFAULT '',           -- JSON dei campi Places, scade dopo 30 giorni
    google_letto TEXT DEFAULT '',
    note TEXT DEFAULT '',
    stato TEXT DEFAULT 'nuovo',
    passo INTEGER DEFAULT 0,          -- messaggi mandati nella sequenza (max 3)
    prossimo TEXT DEFAULT '',         -- data del prossimo contatto
    creato TEXT NOT NULL,
    visite INTEGER DEFAULT 0,         -- passaggi di persona (visite + messaggi: max 5)
    consenso TEXT DEFAULT ''          -- canali scritti che il titolare ha accettato, con data e come
);
CREATE UNIQUE INDEX IF NOT EXISTS aziende_dominio ON aziende(dominio) WHERE dominio <> '';
CREATE TABLE IF NOT EXISTS controlli (
    azienda_id INTEGER PRIMARY KEY REFERENCES aziende(id) ON DELETE CASCADE,
    eseguito TEXT NOT NULL,
    risultato TEXT NOT NULL           -- JSON di controllo.controlla_sito
);
CREATE TABLE IF NOT EXISTS punteggi (
    azienda_id INTEGER REFERENCES aziende(id) ON DELETE CASCADE,
    lente TEXT NOT NULL,              -- sito o automazioni
    punti INTEGER NOT NULL,
    classe TEXT NOT NULL,
    motivi TEXT NOT NULL,             -- JSON [[punti, motivo], ...]
    PRIMARY KEY (azienda_id, lente)
);
CREATE TABLE IF NOT EXISTS contatti (
    id INTEGER PRIMARY KEY,
    azienda_id INTEGER REFERENCES aziende(id) ON DELETE CASCADE,
    data TEXT NOT NULL,
    canale TEXT NOT NULL,
    tipo TEXT NOT NULL,               -- mandato, risposta, call, nota
    nota TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS osservazioni (
    id INTEGER PRIMARY KEY,
    azienda_id INTEGER REFERENCES aziende(id) ON DELETE CASCADE,
    lente TEXT NOT NULL,
    punti INTEGER NOT NULL,
    motivo TEXT NOT NULL,             -- cosa ha visto la chat con i suoi strumenti (audit, pagina letta)
    prova TEXT DEFAULT '',            -- url, misura o file che lo dimostra
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bozze (
    id INTEGER PRIMARY KEY,
    azienda_id INTEGER REFERENCES aziende(id) ON DELETE CASCADE,
    canale TEXT NOT NULL,
    passo INTEGER NOT NULL,           -- a quale messaggio della sequenza si riferisce
    testo TEXT NOT NULL,
    stato TEXT DEFAULT 'da_approvare', -- da_approvare, mandata, scartata
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS esclusi (
    impronta TEXT PRIMARY KEY,        -- hash di dominio o place_id: chi ha chiesto di non essere contattato
    data TEXT NOT NULL
);
"""


def archivio(spazio):
    return DATI / f"{spazio}.sqlite"


def apri(spazio):
    global SPAZIO
    if spazio not in SPAZI:
        raise SystemExit(f"Spazio sconosciuto: {spazio}. Spazi: {', '.join(SPAZI)}")
    SPAZIO = spazio
    DATI.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(archivio(spazio))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    # Archivi creati prima delle visite (12/12/2026): le colonne nuove si aggiungono senza toccare i dati.
    colonne = {r["name"] for r in con.execute("PRAGMA table_info(aziende)")}
    for nome, tipo in (("visite", "INTEGER DEFAULT 0"), ("consenso", "TEXT DEFAULT ''")):
        if nome not in colonne:
            con.execute(f"ALTER TABLE aziende ADD COLUMN {nome} {tipo}")
    con.commit()
    return con


def oggi():
    return date.today().isoformat()


def adesso():
    return datetime.now().isoformat(timespec="seconds")


def fra_giorni(n):
    return (date.today() + timedelta(days=n)).isoformat()


def impronta(valore):
    return hashlib.sha256(valore.strip().lower().encode()).hexdigest()


def escluso(con, dominio="", place_id=""):
    chiavi = [impronta(v) for v in (dominio, place_id) if v]
    return any(con.execute("SELECT 1 FROM esclusi WHERE impronta = ?", (k,)).fetchone() for k in chiavi)


def aggiungi_azienda(con, nome, fonte, sito="", dominio="", settore="", citta="", place_id=None, google=None, note=""):
    """Inserisce o aggiorna per place_id o dominio. Restituisce l'id, o None se l'azienda è esclusa."""
    if escluso(con, dominio, place_id or ""):
        return None
    esistente = None
    if place_id:
        esistente = con.execute("SELECT id FROM aziende WHERE place_id = ?", (place_id,)).fetchone()
    if not esistente and dominio:
        esistente = con.execute("SELECT id FROM aziende WHERE dominio = ?", (dominio,)).fetchone()
    if not esistente and not dominio and not place_id:
        # Senza sito né place_id l'unica chiave è nome + città: evita i doppioni quando si reimporta un CSV.
        esistente = con.execute("SELECT id FROM aziende WHERE lower(trim(nome)) = lower(trim(?)) AND lower(citta) = lower(?)",
                                (nome, citta)).fetchone()
    campi_google = (json.dumps(google, ensure_ascii=False), adesso()) if google else None
    if esistente:
        con.execute(
            "UPDATE aziende SET sito = COALESCE(NULLIF(?, ''), sito), dominio = COALESCE(NULLIF(?, ''), dominio),"
            " settore = COALESCE(NULLIF(?, ''), settore), citta = COALESCE(NULLIF(?, ''), citta),"
            " place_id = COALESCE(?, place_id) WHERE id = ?",
            (sito, dominio, settore, citta, place_id, esistente["id"]),
        )
        if campi_google:
            con.execute("UPDATE aziende SET google = ?, google_letto = ? WHERE id = ?", (*campi_google, esistente["id"]))
        return esistente["id"]
    cur = con.execute(
        "INSERT INTO aziende (nome, sito, dominio, settore, citta, fonte, place_id, google, google_letto, note, creato)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (nome, sito, dominio, settore, citta, fonte, place_id,
         campi_google[0] if campi_google else "", campi_google[1] if campi_google else "", note, adesso()),
    )
    return cur.lastrowid


def pulisci_dati_google(con):
    """Svuota i campi Places più vecchi di 30 giorni; restano nome, sito e place_id."""
    soglia = (datetime.now() - timedelta(days=GIORNI_DATI_GOOGLE)).isoformat(timespec="seconds")
    cur = con.execute(
        "UPDATE aziende SET google = '', google_letto = '' WHERE google_letto <> '' AND google_letto < ?", (soglia,)
    )
    return cur.rowcount


def dimentica(con, azienda_id):
    """Cancella l'azienda e i suoi contatti e la mette tra gli esclusi, così non rientra da nessuna fonte."""
    riga = con.execute("SELECT dominio, place_id FROM aziende WHERE id = ?", (azienda_id,)).fetchone()
    if not riga:
        return False
    for valore in (riga["dominio"], riga["place_id"]):
        if valore:
            con.execute("INSERT OR IGNORE INTO esclusi VALUES (?, ?)", (impronta(valore), oggi()))
    con.execute("DELETE FROM aziende WHERE id = ?", (azienda_id,))
    return True
