"""Uscite: la pagina di riepilogo per le persone (dati/report-<spazio>.html), la vista completa per la chat, il CSV."""
import csv
import html
import json

from . import db

STILE = """
:root{--sf:#f7f6f3;--carta:#fff;--testo:#1d1c1a;--tenue:#6b6862;--riga:#e4e1db;--a:#1f7a4d;--b:#8a6d1a;--c:#9a4b2e;--d:#8b8780}
@media (prefers-color-scheme:dark){:root{--sf:#151513;--carta:#1d1d1a;--testo:#ecebe6;--tenue:#a29f97;--riga:#33322e;--a:#5cc28d;--b:#d4b45a;--c:#e0896a;--d:#77746d}}
*{box-sizing:border-box}body{margin:0;background:var(--sf);color:var(--testo);font:15px/1.45 system-ui,sans-serif}
header{padding:24px 16px 8px;max-width:1200px;margin:auto}h1{font-size:22px;margin:0 0 4px}p.tenue{color:var(--tenue);margin:0}
nav{display:flex;gap:8px;flex-wrap:wrap;padding:12px 16px;max-width:1200px;margin:auto}
nav button{font:inherit;border:1px solid var(--riga);background:var(--carta);color:var(--testo);padding:6px 12px;border-radius:6px;cursor:pointer}
nav button[aria-pressed=true]{border-color:var(--testo)}
main{max-width:1200px;margin:auto;padding:0 16px 40px}section{display:grid;gap:10px}section[hidden]{display:none}
article{min-width:0;overflow-wrap:anywhere;background:var(--carta);border:1px solid var(--riga);border-radius:8px;padding:14px 16px}
.testa{display:flex;gap:12px;align-items:baseline;flex-wrap:wrap}.testa h2{font-size:17px;margin:0}
.voto{font-weight:700;font-variant-numeric:tabular-nums}.A{color:var(--a)}.B{color:var(--b)}.C{color:var(--c)}.D{color:var(--d)}
.meta{color:var(--tenue);font-size:13px}ul{margin:8px 0 0;padding-left:18px}li{margin:2px 0}
a{color:inherit}
"""


def _righe(con, lente):
    return con.execute(
        "SELECT a.*, p.punti, p.classe, p.motivi, c.risultato FROM aziende a "
        "LEFT JOIN punteggi p ON p.azienda_id = a.id AND p.lente = ? "
        "LEFT JOIN controlli c ON c.azienda_id = a.id "
        "WHERE a.stato NOT IN ('scartato') ORDER BY COALESCE(p.punti, -1) DESC, a.nome", (lente,)).fetchall()


TITOLI_LENTI = {"sito": "Lente sito", "automazioni": "Lente automazioni", "pulizie": "Lente pulizie"}


def pagina(con):
    lenti = db.SPAZI[db.SPAZIO]
    sezioni = []
    for lente in lenti:
        titolo = TITOLI_LENTI[lente]
        schede = []
        for r in _righe(con, lente):
            motivi = json.loads(r["motivi"]) if r["motivi"] else []
            g = json.loads(r["google"]) if r["google"] else {}
            meta = " · ".join(x for x in (
                r["settore"], r["citta"], f"{g['voto']} su {g['recensioni']} recensioni" if g.get("voto") else "",
                f"stato: {r['stato']}" + (f", messaggio {r['passo']}/3" if r["passo"] else "")
                + (f", visite {r['visite']}" if r["visite"] else ""),
                f"prossimo: {r['prossimo']}" if r["prossimo"] else "", f"fonte: {r['fonte']}") if x)
            sito = (f'<a href="{html.escape(r["sito"])}" rel="noreferrer" target="_blank">{html.escape(r["dominio"] or r["sito"])}</a>'
                    if r["sito"] else "senza sito")
            elenco = "".join(f"<li>{html.escape(m)} <span class=meta>({p:+d})</span></li>" for p, m in motivi if p)
            schede.append(
                f'<article><div class=testa><span class="voto {r["classe"] or "D"}">{r["punti"] if r["punti"] is not None else "—"}'
                f' {r["classe"] or ""}</span><h2>#{r["id"]} {html.escape(r["nome"])}</h2><span class=meta>{sito}</span></div>'
                f'<div class=meta>{html.escape(meta)}</div><ul>{elenco}</ul></article>')
        sezioni.append(f'<section data-lente="{lente}" {"hidden" if lente != lenti[0] else ""}>'
                       f'<h2 class=meta>{titolo}</h2>{"".join(schede) or "<p>Nessuna azienda.</p>"}</section>')
    bozze = con.execute("SELECT b.*, a.nome FROM bozze b JOIN aziende a ON a.id = b.azienda_id "
                        "WHERE b.stato = 'da_approvare' ORDER BY b.id").fetchall()
    if bozze:
        sezioni.insert(0, '<section data-lente="sempre"><h2 class=meta>Da mandare a mano</h2>' + "".join(
            f'<article><div class=testa><h2>#{b["azienda_id"]} {html.escape(b["nome"])}</h2>'
            f'<span class=meta>{html.escape(b["canale"])}, messaggio {b["passo"]}/3, bozza {b["id"]}</span></div>'
            f'<p style="white-space:pre-wrap">{html.escape(b["testo"])}</p></article>' for b in bozze) + "</section>")
    totale = con.execute("SELECT COUNT(*) FROM aziende").fetchone()[0]
    uscita = db.DATI / f"report-{db.SPAZIO}.html"
    uscita.write_text(f"""<!doctype html><html lang=it><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><meta name=robots content=noindex>
<title>LeadForge {db.SPAZIO}</title><style>{STILE}</style></head><body>
<header><h1>LeadForge · {db.SPAZIO}</h1><p class=tenue>{totale} aziende · aggiornato il {db.oggi()} · i messaggi li manda una persona</p></header>
<nav>{"".join(f'<button aria-pressed={"true" if l == lenti[0] else "false"} data-l={l}>{TITOLI_LENTI[l]}</button>' for l in lenti)}</nav>
<main>{"".join(sezioni)}</main>
<script>document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{{
document.querySelectorAll('nav button').forEach(x=>x.setAttribute('aria-pressed',x===b));
document.querySelectorAll('section:not([data-lente=sempre])').forEach(s=>s.hidden=s.dataset.lente!==b.dataset.l)}})</script>
</body></html>""", encoding="utf-8")
    return uscita


REGOLE_MESSAGGIO = [
    "Primo contatto = visita al titolare nell'ora morta (comando «giro»): email e WhatsApp a freddo no, serve il consenso "
    "(Garante n. 351 del 14/05/2026). Lo scopo della prima visita è fissare un secondo incontro, non firmare.",
    "Prepara per la visita: tre motivi verificati con la prova, una bozza da mostrare sul telefono (non da lasciare), "
    "il caso più vicino in due righe. Mai citare un dato che non hai visto tu.",
    "Si parla del problema del titolare, non del «sito»; il prezzo solo se lo chiede, come fascia.",
    "Dopo la visita: «visita <id> --esito ...»; se dice «mandatemelo su WhatsApp» aggiungi --consenso whatsapp.",
    "Messaggi scritti solo con il consenso o dopo una sua risposta; al massimo 5 passaggi in tutto (visite e messaggi), "
    "3 messaggi al massimo; li manda a mano {nome}. Testi con draft-outreach e voce-e-testi.",
]

# Imprese di pulizia (ALL2SOLVE): prima si ascolta, poi si vende. La prima visita chiede un'intervista.
REGOLE_INTERVISTA = [
    "Obiettivo: 15 minuti di intervista al titolare su come organizza squadre, turni, ore e clienti. Non si vende niente.",
    "Primo contatto: visita in ufficio (il titolare spesso è nei cantieri: chiedi quando trovarlo) o presentazione da un "
    "collega o da un'associazione; email e WhatsApp a freddo no, serve il consenso (Garante n. 351 del 14/05/2026).",
    "Parla ALL2SOLVE al «noi»: stiamo costruendo uno strumento per le imprese di pulizia e vogliamo capire prima come lavorano.",
    "Dai un motivo per dire sì: un riassunto di cosa fanno gli altri titolari, o una prova gratuita quando lo strumento è pronto.",
    "Cita una cosa vera e verificata di loro (condomini, case vacanza, squadre); mai un dato che non hai visto.",
    "Dopo la visita: «visita <id> --esito ...»; al massimo 5 passaggi in tutto; i messaggi li manda a mano {nome}.",
    "Dopo il sì: segna con --stato intervista e la data; le risposte vanno in «segna ... nota».",
]


def mostra(con, azienda_id, nome="chi usa LeadForge"):
    """Tutto quello che serve a una chat per ragionare su un'azienda, in un solo oggetto."""
    r = con.execute("SELECT * FROM aziende WHERE id = ?", (azienda_id,)).fetchone()
    if not r:
        raise SystemExit(f"Nessuna azienda con id {azienda_id}.")
    c = con.execute("SELECT eseguito, risultato FROM controlli WHERE azienda_id = ?", (azienda_id,)).fetchone()
    punteggi = {p["lente"]: {"punti": p["punti"], "classe": p["classe"],
                             "motivi": [{"punti": a, "motivo": b} for a, b in json.loads(p["motivi"]) if a]}
                for p in con.execute("SELECT * FROM punteggi WHERE azienda_id = ?", (azienda_id,)) if p["lente"] in db.SPAZI[db.SPAZIO]}
    tabella = lambda nome: [dict(x) for x in con.execute(f"SELECT * FROM {nome} WHERE azienda_id = ? ORDER BY id", (azienda_id,))]
    azienda = {k: r[k] for k in r.keys() if k not in ("google", "google_letto")}
    return {
        "azienda": azienda,
        "google": json.loads(r["google"]) if r["google"] else None,
        "google_letto": r["google_letto"] or None,
        "controllo_sito": json.loads(c["risultato"]) if c else None,
        "punteggi": punteggi,
        "osservazioni": tabella("osservazioni"),
        "bozze": tabella("bozze"),
        "contatti": tabella("contatti"),
        "regole_messaggio": [r.format(nome=nome) for r in (REGOLE_INTERVISTA if db.SPAZIO == "all2solve" else REGOLE_MESSAGGIO)],
    }


def esporta_csv(con, percorso):
    lenti = db.SPAZI[db.SPAZIO]
    colonne = "".join(f", p{i}.punti AS {l}_punti" for i, l in enumerate(lenti))
    unioni = "".join(f" LEFT JOIN punteggi p{i} ON p{i}.azienda_id = a.id AND p{i}.lente = '{l}'" for i, l in enumerate(lenti))
    righe = con.execute(
        "SELECT a.id, a.nome, a.sito, a.settore, a.citta, a.fonte, a.stato, a.passo, a.prossimo" + colonne +
        " FROM aziende a" + unioni + " ORDER BY a.id").fetchall()
    with open(percorso, "w", encoding="utf-8-sig", newline="") as f:
        scrittore = csv.writer(f, delimiter=";")
        scrittore.writerow(righe[0].keys() if righe else ["id"])
        scrittore.writerows(tuple(r) for r in righe)
    return len(righe)
