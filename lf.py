"""LeadForge 2, fatto per essere usato da una chat di Claude: trova aziende da fonti lecite,
controlla il sito, dà un punteggio con i motivi, salva le verifiche e le bozze della chat,
tiene il conto dei messaggi che una persona manda a mano.

Ogni comando risponde in JSON. Si parte sempre da «prossimi», che dice cosa fare adesso.
Due spazi separati: all2digital (lenti sito e automazioni) e all2solve (lente pulizie), scelti con
--spazio o con lo spazio predefinito di «imposta». Uso (Python 3.13, solo libreria standard):
    python lf.py [--spazio all2digital|all2solve] <comando> --help
Il manuale per la chat è la skill «leadforge»; per le persone c'è dati/report-<spazio>.html.
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from leadforge import aggiorna

# Prima di tutto: se su GitHub c'è una versione nuova la scarica e riparte con quella.
if aggiorna.aggiorna_se_serve():
    aggiorna.rilancia()

from leadforge import comune, controllo, crm, db, fonti, impostazioni, pubblico, punteggio, report

sys.stdout.reconfigure(encoding="utf-8")


def _lenti():
    return db.SPAZI[db.SPAZIO]


def _comando(a, resto):
    """Il comando da lanciare, con --spazio solo se la chat l'ha scelto esplicitamente."""
    return f"python lf.py {f'--spazio {a.ctx.spazio} ' if a.ctx.esplicito else ''}{resto}"


def _nome(a):
    return impostazioni.nome_di(a.ctx.imp)


def _segna_gia_seguite(con, altri):
    """Annota nelle note le aziende che un altro PC sta già seguendo («già seguita da X»)."""
    segnalate = []
    for r in con.execute("SELECT id, nome, citta, dominio, place_id, note FROM aziende").fetchall():
        note = r["note"] or ""
        for m in comune.trova(altri, r):
            marca = f"già seguita da {m['da']}"
            if marca in note:
                continue
            note = (note + "; " if note else "") + f"{marca} (stato {m['stato']})"
            con.execute("UPDATE aziende SET note = ? WHERE id = ?", (note, r["id"]))
            segnalate.append({"azienda_id": r["id"], "nome": r["nome"], "gia_seguita_da": m["da"], "stato": m["stato"]})
    con.commit()
    return segnalate


def _ricalcola(con, ids=None):
    filtro = "WHERE a.id IN ({})".format(",".join("?" * len(ids))) if ids else ""
    righe = con.execute(f"SELECT a.*, c.risultato FROM aziende a LEFT JOIN controlli c ON c.azienda_id = a.id {filtro}",
                        ids or ()).fetchall()
    for r in righe:
        sito = json.loads(r["risultato"]) if r["risultato"] else None
        osservazioni = con.execute("SELECT lente, punti, motivo FROM osservazioni WHERE azienda_id = ?", (r["id"],)).fetchall()
        for lente, (punti, classe, motivi) in punteggio.calcola(r, sito, osservazioni, _lenti()).items():
            con.execute("INSERT OR REPLACE INTO punteggi VALUES (?, ?, ?, ?, ?)",
                        (r["id"], lente, punti, classe, json.dumps(motivi, ensure_ascii=False)))
    con.commit()
    return {"ricalcolate": len(righe), "riepilogo_per_persone": str(report.pagina(con))}


def cmd_prossimi(con, a):
    """La coda di lavoro della chat, dalla cosa più urgente."""
    nome = _nome(a)
    da_fare, chiusi = crm.da_fare_oggi(con)
    coda, seguite_da_altri = [], []
    for b in con.execute("SELECT b.id, b.azienda_id, a.nome, b.canale, b.passo FROM bozze b JOIN aziende a ON a.id = b.azienda_id "
                         "WHERE b.stato = 'da_approvare' ORDER BY b.id"):
        if b["canale"] == "di persona":
            coda.append({"azione": "fare_visita", "azienda_id": b["azienda_id"], "nome": b["nome"], "bozza_id": b["id"],
                         "perche": f"Visita preparata: {nome} va dal titolare con il foglio e la bozza sul telefono; poi si registra com'è andata.",
                         "comando": _comando(a, f"visita {b['azienda_id']} --esito assente|parlato|incontro|no --nota \"...\"")})
            continue
        coda.append({"azione": "far_mandare_bozza", "azienda_id": b["azienda_id"], "nome": b["nome"], "bozza_id": b["id"],
                     "perche": f"Bozza del messaggio {b['passo']}/3 su {b['canale']} in attesa: mostrala a {nome}; "
                               "quando dice che l'ha mandata registra con «mandato».",
                     "comando": _comando(a, f"mandato {b['azienda_id']} --bozza {b['id']}")})
    for r in da_fare:
        senza_bozza = not con.execute("SELECT 1 FROM bozze WHERE azienda_id = ? AND stato = 'da_approvare'", (r["id"],)).fetchone()
        if r["stato"] == "in_sequenza" and r["passo"] < crm.MAX_MESSAGGI and senza_bozza:
            coda.append({"azione": "scrivere_seguito", "azienda_id": r["id"], "nome": r["nome"],
                         "perche": f"Nessuna risposta al messaggio {r['passo']}: tocca al {r['passo'] + 1}/3, con un'offerta nuova, non un sollecito.",
                         "comando": _comando(a, f"mostra {r['id']}")})
        elif r["stato"] == "visitato":
            coda.append({"azione": "tornare_in_visita", "azienda_id": r["id"], "nome": r["nome"],
                         "perche": f"È il giorno del ritorno ({r['prossimo']}): passaggio con una cosa nuova, non lo stesso discorso.",
                         "comando": _comando(a, "giro")})
        elif r["stato"] != "in_sequenza":
            coda.append({"azione": "passo_in_scadenza", "azienda_id": r["id"], "nome": r["nome"],
                         "perche": f"Stato «{r['stato']}» con scadenza {r['prossimo']}: chiedi a {nome} com'è andata.",
                         "comando": _comando(a, f"segna {r['id']} nota --nota \"...\" --stato ...")})
    n = con.execute("SELECT COUNT(*) FROM aziende a LEFT JOIN controlli c ON c.azienda_id = a.id WHERE c.azienda_id IS NULL").fetchone()[0]
    if n:
        coda.append({"azione": "controllare_siti", "quante": n, "perche": "Aziende senza controllo del sito: punteggio incompleto.",
                     "comando": _comando(a, "controlla")})
    for lente in _lenti():
        # Per le interviste ALL2SOLVE (lente pulizie) bastano segnali più deboli: si chiede ascolto, non si vende.
        classi = ("A", "B", "C") if lente == "pulizie" else ("A", "B")
        scelti = 0
        for r in con.execute(
                "SELECT a.id, a.nome, a.citta, a.dominio, a.place_id, p.punti, p.classe FROM aziende a "
                "JOIN punteggi p ON p.azienda_id = a.id AND p.lente = ? "
                f"WHERE a.stato IN ('nuovo', 'scelto') AND p.classe IN ({','.join('?' * len(classi))}) "
                "AND NOT EXISTS (SELECT 1 FROM bozze b WHERE b.azienda_id = a.id) ORDER BY p.punti DESC", (lente, *classi)).fetchall():
            if scelti >= a.quanti:
                break
            if db.escluso(con, r["dominio"], r["place_id"] or ""):
                continue
            if comune.trova(a.ctx.altri, r):
                continue
            scelti += 1
            coda.append({"azione": "verificare_e_scrivere", "lente": lente, "azienda_id": r["id"], "nome": r["nome"],
                         "punti": r["punti"], "classe": r["classe"],
                         "perche": "Tra le migliori non ancora contattate: verifica i motivi con i tuoi strumenti, aggiungi quello "
                                   "che trovi con «osserva», poi preparala per il giro (visita). Messaggi scritti solo con il consenso.",
                         "comando": _comando(a, f"mostra {r['id']}")})
    for r in con.execute("SELECT id, nome, citta, dominio, place_id FROM aziende a WHERE stato IN ('nuovo', 'scelto') "
                         "AND NOT EXISTS (SELECT 1 FROM bozze b WHERE b.azienda_id = a.id AND b.stato = 'da_approvare') "
                         "AND passo = 0 ORDER BY id").fetchall():
        for m in comune.trova(a.ctx.altri, r)[:1]:
            seguite_da_altri.append({"nome": r["nome"], "da": m["da"], "stato": m["stato"]})
    esito = {"oggi": db.oggi(), "chiuse_come_perse": chiusi, "coda": coda, "seguite_da_altri": seguite_da_altri,
             "nota": "Coda vuota: servono aziende nuove (importa, aggiungi, cerca)." if not coda else ""}
    if not a.ctx.imp.get("nome"):
        esito["avviso_nome"] = "imposta il nome con `lf.py imposta --nome ...`"
    return esito


def cmd_cerca(con, a):
    viste, nuove = fonti.cerca_places(con, a.testo, a.citta, a.settore, a.pagine)
    return {"lette": viste, "nuove": nuove, "chiamate_massime": a.pagine, "poi": _comando(a, "controlla")}


def cmd_prontopro(con, a):
    if db.SPAZIO != "all2solve":
        raise SystemExit("ProntoPro vale solo per lo spazio all2solve (imprese di pulizia): rilancia con --spazio all2solve.")
    servizi = tuple(a.servizi.split(",")) if a.servizi else pubblico.SERVIZI_PULIZIE
    esito = pubblico.cerca_prontopro(con, a.area, servizi, a.max, a.settore)
    return {**esito, "poi": _comando(a, "controlla")}


def cmd_sito(con, a):
    """Salva il sito trovato dalla chat (o corregge quello indovinato) e lo ricontrolla."""
    if not con.execute("SELECT 1 FROM aziende WHERE id = ?", (a.id,)).fetchone():
        raise SystemExit(f"Nessuna azienda con id {a.id}.")
    con.execute("UPDATE aziende SET sito = ?, dominio = ?, note = replace(replace(note, 'sito non trovato', 'sito trovato'), "
                "'sito indovinato dal nome, da confermare', 'sito confermato') WHERE id = ?",
                (a.url, fonti.dominio_di(a.url), a.id))
    con.commit()
    return cmd_controlla(con, argparse.Namespace(id=[a.id], tutti=False))


def cmd_importa(con, a):
    nuove, saltate = fonti.importa_csv(con, a.file)
    return {"importate_o_aggiornate": nuove, "escluse_per_richiesta": saltate, "poi": _comando(a, "controlla")}


def cmd_aggiungi(con, a):
    id_ = db.aggiungi_azienda(con, a.nome, f"rete:{a.chi}" if a.chi else "manuale", sito=a.sito,
                              dominio=fonti.dominio_di(a.sito), settore=a.settore, citta=a.citta, note=a.note)
    con.commit()
    if not id_:
        raise SystemExit("Esclusa: ha chiesto di non essere contattata.")
    return {"azienda_id": id_, "poi": _comando(a, f"controlla --id {id_}")}


def cmd_controlla(con, a):
    filtro = "WHERE a.id IN ({})".format(",".join("?" * len(a.id))) if a.id else (
        "" if a.tutti else "WHERE c.azienda_id IS NULL")
    righe = con.execute(f"SELECT a.id, a.nome, a.sito FROM aziende a LEFT JOIN controlli c ON c.azienda_id = a.id {filtro}",
                        a.id or ()).fetchall()
    with ThreadPoolExecutor(max_workers=8) as gruppo:
        esiti = list(gruppo.map(lambda r: controllo.controlla_sito(r["sito"]), righe))
    for r, esito in zip(righe, esiti):
        con.execute("INSERT OR REPLACE INTO controlli VALUES (?, ?, ?)", (r["id"], db.adesso(), json.dumps(esito, ensure_ascii=False)))
    con.commit()
    return {"controllate": [{"azienda_id": r["id"], "nome": r["nome"], "stato_sito": e["stato"], "errore": e.get("errore")}
                            for r, e in zip(righe, esiti)], **_ricalcola(con)}


def cmd_punteggio(con, a):
    return _ricalcola(con)


def cmd_recensioni(con, a):
    lette = {id_: len(fonti.leggi_recensioni(con, id_)) for id_ in a.id}
    return {"recensioni_lette": lette, **_ricalcola(con, a.id)}


def cmd_classifica(con, a):
    lente = a.lente or _lenti()[0]
    if lente not in _lenti():
        raise SystemExit(f"La lente {lente} non fa parte dello spazio {db.SPAZIO}: lenti disponibili, {', '.join(_lenti())}.")
    a.lente = lente
    righe = con.execute(
        "SELECT a.id, a.nome, a.stato, a.dominio, a.place_id, p.punti, p.classe, p.motivi FROM aziende a "
        "JOIN punteggi p ON p.azienda_id = a.id WHERE p.lente = ? AND a.stato IN ('nuovo', 'scelto') "
        "ORDER BY p.punti DESC", (a.lente,)).fetchall()
    righe = [r for r in righe if not db.escluso(con, r["dominio"], r["place_id"] or "")][:a.quanti]
    return {"lente": a.lente, "aziende": [{"azienda_id": r["id"], "nome": r["nome"], "punti": r["punti"], "classe": r["classe"],
                                           "motivi": [m for p, m in json.loads(r["motivi"]) if p > 0][:3]} for r in righe]}


def cmd_mostra(con, a):
    esito = report.mostra(con, a.id, _nome(a))
    altri = comune.trova(a.ctx.altri, esito["azienda"])
    if altri:
        esito["altri_pc"] = [{k: m[k] for k in ("da", "stato", "passo", "ultimo_contatto", "prossimo", "aggiornato")} for m in altri]
    return esito


def cmd_osserva(con, a):
    if a.lente not in _lenti():
        raise SystemExit(f"La lente {a.lente} non fa parte dello spazio {db.SPAZIO}: lenti disponibili, {', '.join(_lenti())}.")
    if not con.execute("SELECT 1 FROM aziende WHERE id = ?", (a.id,)).fetchone():
        raise SystemExit(f"Nessuna azienda con id {a.id}.")
    if not a.prova:
        raise SystemExit("Serve --prova: l'url, la misura o il file che dimostra il motivo. Senza prova non si scrive.")
    con.execute("INSERT INTO osservazioni (azienda_id, lente, punti, motivo, prova, data) VALUES (?, ?, ?, ?, ?, ?)",
                (a.id, a.lente, a.punti, a.motivo, a.prova, db.oggi()))
    con.commit()
    _ricalcola(con, [a.id])
    return {"azienda_id": a.id, "punteggi": report.mostra(con, a.id, _nome(a))["punteggi"]}


METODO_GIRO = [
    "Una zona e un settore alla volta; si va dal titolare nell'ora morta (bar e ristoranti: pomeriggio; gli altri si provano e si misurano).",
    "Si porta: tre motivi verificati con la prova, la bozza sul telefono da mostrare (non da lasciare), il caso più vicino in due righe, "
    "il QR con l'informativa breve quando sarà pronta (dati presi da internet: art. 14 GDPR).",
    "Se il titolare non c'è: nome e ora in cui trovarlo, e via; niente fogli a chi non decide.",
    "Se c'è: una domanda sul suo problema, poi la bozza; prezzo solo se lo chiede, come fascia; lo scopo è il secondo incontro con data.",
    "Se dice «mandatemelo su WhatsApp/email» è il consenso: si annota con --consenso. Senza, niente messaggi scritti.",
    "Al massimo 5 passaggi in tutto, poi si chiude. Metodo intero: formazione/vendita/acquisizione-dal-vivo/STRATEGIA.md.",
]


def _ultima_visita(con, azienda_id):
    r = con.execute("SELECT data, nota FROM contatti WHERE azienda_id = ? AND tipo = 'visita' ORDER BY id DESC LIMIT 1",
                    (azienda_id,)).fetchone()
    return f"{r['data']}: {r['nota']}" if r else None


def cmd_giro(con, a):
    """Le aziende da visitare in una zona: prima chi aspetta un ritorno, poi le migliori mai viste."""
    lente = a.lente or _lenti()[0]
    if lente not in _lenti():
        raise SystemExit(f"La lente {lente} non fa parte dello spazio {db.SPAZIO}: lenti disponibili, {', '.join(_lenti())}.")
    zona = (a.zona or "").strip().lower()
    righe = con.execute(
        "SELECT a.*, p.punti, p.classe, p.motivi FROM aziende a JOIN punteggi p ON p.azienda_id = a.id AND p.lente = ? "
        "WHERE a.stato IN ('nuovo', 'scelto', 'visitato') ORDER BY p.punti DESC", (lente,)).fetchall()
    oggi = db.oggi()
    ritorni, nuove = [], []
    for r in righe:
        g = json.loads(r["google"]) if r["google"] else {}
        indirizzo = g.get("indirizzo", "")
        if zona and zona not in " ".join((r["nome"], r["citta"] or "", r["note"] or "", indirizzo)).lower():
            continue
        if db.escluso(con, r["dominio"], r["place_id"] or "") or (r["stato"] != "visitato" and comune.trova(a.ctx.altri, r)):
            continue
        if crm.passaggi(r) >= crm.MAX_PASSAGGI:
            continue
        scheda = {"azienda_id": r["id"], "nome": r["nome"], "indirizzo": indirizzo or r["citta"], "settore": r["settore"],
                  "sito": r["sito"] or None, "stato": r["stato"], "passaggi": f"{crm.passaggi(r)}/{crm.MAX_PASSAGGI}",
                  "punti": r["punti"], "classe": r["classe"],
                  "motivi": [m for p, m in json.loads(r["motivi"]) if p > 0][:3],
                  "prove": [{"motivo": o["motivo"], "prova": o["prova"]} for o in con.execute(
                      "SELECT motivo, prova FROM osservazioni WHERE azienda_id = ? AND lente = ? AND punti > 0 ORDER BY punti DESC",
                      (r["id"], lente))],
                  "ultima_visita": _ultima_visita(con, r["id"]), "consenso": r["consenso"] or None}
        if r["stato"] == "visitato":
            if r["prossimo"] and r["prossimo"] <= oggi:
                ritorni.append(scheda)
        elif r["classe"] in (("A", "B", "C") if lente == "pulizie" else ("A", "B")):
            nuove.append(scheda)
    giro = ritorni + nuove[:max(0, a.quanti - len(ritorni))]
    return {"lente": lente, "zona": a.zona or "tutte", "oggi": oggi, "ritorni": len(ritorni), "giro": giro, "metodo": METODO_GIRO,
            "poi": "Prepara per ognuna il foglio e la bozza da mostrare; dopo ogni visita: "
                   + _comando(a, "visita <id> --esito assente|parlato|incontro|no --nota \"...\""),
            "nota": "" if giro else "Nessuna azienda da visitare qui: prova un'altra zona o trovane di nuove (cerca, importa, aggiungi)."}


def cmd_visita(con, a):
    azienda = con.execute("SELECT dominio, place_id FROM aziende WHERE id = ?", (a.id,)).fetchone()
    if not azienda:
        raise SystemExit(f"Nessuna azienda con id {a.id}.")
    if db.escluso(con, azienda["dominio"], azienda["place_id"] or ""):
        raise SystemExit("Ha chiesto di non essere contattata: niente visite. Usa «dimentica» per toglierla.")
    canali = [c.strip() for c in (a.consenso or "").split(",") if c.strip()]
    esito = crm.registra_visita(con, a.id, a.esito, a.nota, a.prossimo or "", canali)
    con.execute("UPDATE bozze SET stato = 'mandata' WHERE azienda_id = ? AND stato = 'da_approvare' AND canale = 'di persona'", (a.id,))
    con.commit()
    report.pagina(con)
    poi = {"assente": "Torna nell'ora che ti hanno detto (scrivila con --prossimo la prossima volta).",
           "parlato": "Annota cosa ha detto; al prossimo passaggio porta una cosa nuova, non lo stesso discorso.",
           "incontro": "Prepara la diagnosi del secondo incontro (agenzia-ai §3-4) e metti la data con --prossimo.",
           "no": "Chiusa. Se ha chiesto di non essere più contattata usa «dimentica»."}[a.esito]
    if esito["chiusa"]:
        poi = f"Chiusa: {crm.MAX_PASSAGGI} passaggi senza secondo incontro. Non si torna."
    return {"azienda_id": a.id, **esito, "poi": poi}


def cmd_consenso(con, a):
    canali = [c.strip() for c in a.canali.split(",") if c.strip()]
    if not canali:
        raise SystemExit("Indica i canali, es. --canali whatsapp,email")
    voce = crm.aggiungi_consenso(con, a.id, canali, a.come)
    con.commit()
    return {"azienda_id": a.id, "consenso": voce}


def cmd_bozza(con, a):
    azienda = con.execute("SELECT nome, citta, dominio, place_id, passo, visite, stato, consenso FROM aziende WHERE id = ?",
                          (a.id,)).fetchone()
    if not azienda:
        raise SystemExit(f"Nessuna azienda con id {a.id}.")
    if db.escluso(con, azienda["dominio"], azienda["place_id"] or ""):
        raise SystemExit("Ha chiesto di non essere contattata (su questo PC o su un altro): niente bozza. Usa «dimentica» per toglierla.")
    in_conversazione = azienda["stato"] in crm.STATI_IN_CONVERSAZIONE
    if a.canale in crm.CANALI_CON_CONSENSO and not in_conversazione and not crm.ha_consenso(azienda, a.canale):
        raise SystemExit(f"Su {a.canale} a freddo serve il consenso del titolare (Garante, provv. n. 351 del 14/05/2026, "
                         "anche per indirizzi aziendali). Prima la visita («giro») o una presentazione; quando dice sì, "
                         f"annotalo con «consenso {a.id} --canali {a.canale}». Oppure prepara la visita con --canale \"di persona\".")
    avviso = ("Regole del Garante sui messaggi a freddo su LinkedIn e Instagram non verificate: preferisci la visita o una presentazione."
              if a.canale in ("linkedin", "instagram") and not in_conversazione else "")
    altrove = comune.trova(a.ctx.altri, azienda)
    if altrove and not a.forza:
        m = altrove[0]
        raise SystemExit(f"La sta seguendo {m['da']}, stato {m['stato']}, dal {m['dal']}. "
                         "Se l'avete deciso insieme, rilancia con --forza.")
    if azienda["passo"] >= crm.MAX_MESSAGGI:
        raise SystemExit("Ha già ricevuto 3 messaggi: niente quarto messaggio.")
    if crm.passaggi(azienda) >= crm.MAX_PASSAGGI and not in_conversazione:
        raise SystemExit(f"Ha già avuto {crm.MAX_PASSAGGI} passaggi (visite e messaggi) senza risposta: si chiude.")
    testo = open(a.file, encoding="utf-8").read().strip() if a.file else (a.testo or "").strip()
    if not testo:
        raise SystemExit("Serve il testo: --testo \"...\" oppure --file bozza.txt")
    con.execute("UPDATE bozze SET stato = 'scartata' WHERE azienda_id = ? AND stato = 'da_approvare'", (a.id,))
    cur = con.execute("INSERT INTO bozze (azienda_id, canale, passo, testo, data) VALUES (?, ?, ?, ?, ?)",
                      (a.id, a.canale, azienda["passo"] + 1, testo, db.oggi()))
    con.execute("UPDATE aziende SET stato = 'scelto' WHERE id = ? AND stato = 'nuovo'", (a.id,))
    con.commit()
    report.pagina(con)
    if a.canale == "di persona":
        poi = (f"È il discorso per la visita: mostralo a {_nome(a)} con il foglio. Dopo la visita: "
               + _comando(a, f"visita {a.id} --esito assente|parlato|incontro|no"))
    else:
        poi = f"Mostra la bozza a {_nome(a)}. Quando dice che l'ha mandata: " + _comando(a, f"mandato {a.id} --bozza {cur.lastrowid}")
    esito = {"bozza_id": cur.lastrowid, "passo": azienda["passo"] + 1, "parole": len(testo.split()), "poi": poi}
    if avviso:
        esito["avviso"] = avviso
    return esito


def cmd_mandato(con, a):
    canale, nota = a.canale, a.nota
    if a.bozza:
        b = con.execute("SELECT * FROM bozze WHERE id = ? AND azienda_id = ?", (a.bozza, a.id)).fetchone()
        if not b:
            raise SystemExit(f"Nessuna bozza {a.bozza} per l'azienda {a.id}.")
        canale = b["canale"]
        con.execute("UPDATE bozze SET stato = 'mandata' WHERE id = ?", (a.bozza,))
        nota = f"bozza {a.bozza}. {nota}".strip()
    passo, prossimo = crm.registra_messaggio(con, a.id, canale or "linkedin", nota)
    report.pagina(con)
    return {"azienda_id": a.id, "messaggio": f"{passo}/{crm.MAX_MESSAGGI}", "prossimo_controllo": prossimo}


def cmd_segna(con, a):
    crm.registra(con, a.id, a.tipo, a.nota, a.canale, a.stato, a.prossimo or "")
    if a.tipo == "risposta":
        con.execute("UPDATE bozze SET stato = 'scartata' WHERE azienda_id = ? AND stato = 'da_approvare'", (a.id,))
        con.commit()
    report.pagina(con)
    return {"azienda_id": a.id, "registrato": a.tipo, "stato": a.stato}


def cmd_dimentica(con, a):
    if not db.dimentica(con, a.id):
        raise SystemExit("Id non trovato.")
    con.commit()
    report.pagina(con)
    return {"azienda_id": a.id, "cancellata_ed_esclusa": True}


def cmd_esporta(con, a):
    return {"righe": report.esporta_csv(con, a.file), "file": a.file}


def cmd_squadra(con, a):
    """Chi segue cosa, su tutti i PC dello spazio (compreso questo)."""
    mio = comune.costruisci_file(con, a.ctx.imp)
    scritto = comune.leggi_proprio(a.ctx.imp, a.ctx.spazio)
    persone = [(mio, True, scritto["aggiornato"] if scritto else None)] + [(x, False, x["aggiornato"]) for x in a.ctx.altri]
    uscita = []
    for dati, io, aggiornato in persone:
        per_stato = {}
        for x in dati["aziende"]:
            per_stato[x["stato"]] = per_stato.get(x["stato"], 0) + 1
        uscita.append({"pc": dati["pc"], "nome": comune.chi(dati), "io": io, "file_aggiornato": aggiornato,
                       "aziende_seguite": len(dati["aziende"]), "per_stato": per_stato,
                       "aziende": [{k: x[k] for k in ("nome", "stato", "passo", "prossimo")} for x in dati["aziende"]]})
    return {"cartella_comune": bool(a.ctx.imp.get("cartella_comune")), "squadra": uscita}


def cmd_imposta(a, imp):
    if a.nome is not None or a.nuovo_spazio is not None or a.cartella_comune is not None:
        imp = impostazioni.aggiorna(a.nome, a.nuovo_spazio, a.cartella_comune)
    return {"spazio": imp.get("spazio_predefinito") or None, "impostazioni": impostazioni.mostra(imp)}


# I comandi che cambiano qualcosa: a fine comando aggiornano il file di questo PC nella cartella comune.
SCRIVONO = {"aggiungi", "importa", "cerca", "prontopro", "sito", "bozza", "mandato", "segna", "dimentica", "osserva", "controlla",
            "visita", "consenso"}
# I comandi che inseriscono aziende: segnalano quelle già seguite da un altro PC.
INSERISCONO = {"aggiungi", "importa", "cerca", "prontopro"}


def main():
    p = argparse.ArgumentParser(prog="lf", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--spazio", choices=list(db.SPAZI), help="all2digital (siti e automazioni) o all2solve (pulizie); "
                   "se manca si usa lo spazio predefinito di «imposta»")
    # --spazio si accetta anche dopo il comando: senza default, così non cancella quello dato prima.
    padre = argparse.ArgumentParser(add_help=False)
    padre.add_argument("--spazio", choices=list(db.SPAZI), default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    s = p.add_subparsers(dest="comando", required=True)
    _aggiungi_parser = s.add_parser
    s.add_parser = lambda nome, **kw: _aggiungi_parser(nome, parents=[padre], **kw)

    c = _aggiungi_parser("imposta", help="impostazioni di questo PC: nome, spazio predefinito, cartella comune (senza argomenti le mostra)")
    c.add_argument("--nome", help="chi usa LeadForge su questo PC, es. Marta")
    c.add_argument("--spazio", dest="nuovo_spazio", choices=list(db.SPAZI), help="spazio predefinito")
    c.add_argument("--cartella-comune", dest="cartella_comune", help="cartella sincronizzata (Drive, OneDrive, Dropbox); \"\" per toglierla")
    c.set_defaults(f=cmd_imposta)

    _aggiungi_parser("aggiorna", help="forza il controllo degli aggiornamenti da GitHub").set_defaults(f=aggiorna.cmd_aggiorna)
    _aggiungi_parser("versione", help="versione, cartella, python e skill installata").set_defaults(f=aggiorna.cmd_versione)

    s.add_parser("squadra", help="chi segue cosa su tutti i PC dello spazio, con i conteggi per stato").set_defaults(f=cmd_squadra)

    c = s.add_parser("prossimi", help="la coda di lavoro: cosa fare adesso, con il comando da lanciare")
    c.add_argument("--quanti", type=int, default=5, help="migliori da proporre per lente")
    c.set_defaults(f=cmd_prossimi)

    c = s.add_parser("cerca", help="aziende da Google Places (API ufficiale, serve la chiave)")
    c.add_argument("testo", help="cosa cercare, es. «studio dentistico»")
    c.add_argument("--citta", default="Roma")
    c.add_argument("--settore", default="")
    c.add_argument("--pagine", type=int, default=1, help="1-3, ogni pagina è una chiamata e fino a 20 aziende")
    c.set_defaults(f=cmd_cerca)

    c = s.add_parser("prontopro", help="imprese iscritte a ProntoPro (sitemap pubblica, robots.txt rispettato, pausa 2 s)")
    c.add_argument("--area", default="roma", help="provincia come nell'indirizzo ProntoPro, es. roma, milano")
    c.add_argument("--servizi", default="", help="servizi ProntoPro separati da virgola (di default quelli delle imprese di pulizia)")
    c.add_argument("--max", type=int, default=30, help="imprese nuove al massimo (una scheda letta ciascuna)")
    c.add_argument("--settore", default="impresa di pulizie")
    c.set_defaults(f=cmd_prontopro)

    c = s.add_parser("sito", help="salva il sito trovato per un'azienda e lo controlla")
    c.add_argument("id", type=int)
    c.add_argument("url")
    c.set_defaults(f=cmd_sito)

    c = s.add_parser("importa", help="aziende da un CSV (colonne: nome, sito, settore, citta, note, fonte)")
    c.add_argument("file")
    c.set_defaults(f=cmd_importa)

    c = s.add_parser("aggiungi", help="un'azienda a mano, es. un contatto passato da un collega")
    c.add_argument("nome")
    c.add_argument("--sito", default="")
    c.add_argument("--settore", default="")
    c.add_argument("--citta", default="")
    c.add_argument("--note", default="", help="il segnale: perché proprio loro, adesso")
    c.add_argument("--chi", default="", help="chi ce l'ha passata o da dove arriva (un collega, instagram...)")
    c.set_defaults(f=cmd_aggiungi)

    c = s.add_parser("controlla", help="controlla i siti (di default solo quelli mai controllati) e ricalcola")
    c.add_argument("--id", type=int, nargs="*")
    c.add_argument("--tutti", action="store_true")
    c.set_defaults(f=cmd_controlla)

    s.add_parser("punteggio", help="ricalcola punteggi e riepilogo HTML").set_defaults(f=cmd_punteggio)

    c = s.add_parser("recensioni", help="testo delle recensioni Google (SKU a pagamento oltre la quota gratuita)")
    c.add_argument("id", type=int, nargs="+")
    c.set_defaults(f=cmd_recensioni)

    c = s.add_parser("classifica", help="le migliori ancora da contattare")
    c.add_argument("--lente", choices=punteggio.LENTI, help="una lente dello spazio (di default la prima)")
    c.add_argument("--quanti", type=int, default=15)
    c.set_defaults(f=cmd_classifica)

    c = s.add_parser("mostra", help="tutto su un'azienda: dati, controllo, punteggi, osservazioni, bozze, contatti")
    c.add_argument("id", type=int)
    c.set_defaults(f=cmd_mostra)

    c = s.add_parser("osserva", help="salva un motivo verificato dalla chat (con la prova) e ricalcola")
    c.add_argument("id", type=int)
    c.add_argument("--lente", choices=punteggio.LENTI, required=True)
    c.add_argument("--punti", type=int, required=True, help="da -20 a +20; negativo se il motivo abbassa l'interesse")
    c.add_argument("--motivo", required=True, help="frase che si può citare al cliente")
    c.add_argument("--prova", default="", help="url, misura o file")
    c.set_defaults(f=cmd_osserva)

    c = s.add_parser("giro", help="le aziende da visitare in una zona: chi aspetta un ritorno e le migliori mai viste, con prove e metodo")
    c.add_argument("--zona", default="", help="quartiere, via o città da cercare nell'indirizzo, es. Monteverde")
    c.add_argument("--lente", choices=punteggio.LENTI, help="una lente dello spazio (di default la prima)")
    c.add_argument("--quanti", type=int, default=8)
    c.set_defaults(f=cmd_giro)

    c = s.add_parser("visita", help="registra una visita di persona e com'è andata (conta nei 5 passaggi)")
    c.add_argument("id", type=int)
    c.add_argument("--esito", required=True, choices=tuple(crm.ESITI_VISITA),
                   help="assente: titolare non c'era; parlato: ci hai parlato; incontro: secondo incontro fissato; no: non interessa")
    c.add_argument("--nota", default="", help="cosa ha detto, quando trovarlo, cosa portare la prossima volta")
    c.add_argument("--prossimo", help="data AAAA-MM-GG del ritorno o del secondo incontro (di default fra 7 giorni)")
    c.add_argument("--consenso", default="", help="canali che il titolare ha accettato a voce, es. whatsapp,email")
    c.set_defaults(f=cmd_visita)

    c = s.add_parser("consenso", help="annota i canali scritti che il titolare ha accettato (serve per email e WhatsApp)")
    c.add_argument("id", type=int)
    c.add_argument("--canali", required=True, help="es. whatsapp,email")
    c.add_argument("--come", default="detto a voce", help="come l'ha dato: in visita, al telefono, presentato da...")
    c.set_defaults(f=cmd_consenso)

    c = s.add_parser("bozza", help="salva la bozza del prossimo contatto: il discorso per la visita o un messaggio (lo manda una persona a mano)")
    c.add_argument("id", type=int)
    c.add_argument("--canale", default="di persona", choices=("di persona", "whatsapp", "email", "telefono", "linkedin", "instagram"))
    c.add_argument("--testo")
    c.add_argument("--file", help="file di testo con la bozza, utile per i testi lunghi")
    c.add_argument("--forza", action="store_true", help="scrivi la bozza anche se un altro PC segue già l'azienda (da decidere insieme)")
    c.set_defaults(f=cmd_bozza)

    c = s.add_parser("mandato", help="registra un messaggio mandato a mano (max 3)")
    c.add_argument("id", type=int)
    c.add_argument("--bozza", type=int, help="id della bozza mandata")
    c.add_argument("--canale", default="")
    c.add_argument("--nota", default="")
    c.set_defaults(f=cmd_mandato)

    c = s.add_parser("segna", help="risposta, call o nota; cambia stato")
    c.add_argument("id", type=int)
    c.add_argument("tipo", choices=("risposta", "call", "nota"))
    c.add_argument("--stato", choices=crm.STATI)
    c.add_argument("--canale", default="")
    c.add_argument("--nota", default="")
    c.add_argument("--prossimo", help="data AAAA-MM-GG del prossimo passo")
    c.set_defaults(f=cmd_segna)

    c = s.add_parser("dimentica", help="cancella un'azienda e la esclude per sempre (richiesta di non contatto)")
    c.add_argument("id", type=int)
    c.set_defaults(f=cmd_dimentica)

    c = s.add_parser("esporta", help="CSV per Excel o da condividere")
    c.add_argument("file")
    c.set_defaults(f=cmd_esporta)

    a = p.parse_args()
    imp = impostazioni.leggi()
    if a.comando in ("aggiorna", "versione"):
        print(json.dumps(a.f(None, a), ensure_ascii=False, indent=1))
        return
    if a.comando == "imposta":
        print(json.dumps(cmd_imposta(a, imp), ensure_ascii=False, indent=1))
        return
    spazio = getattr(a, "spazio", None) or imp.get("spazio_predefinito")
    if spazio not in db.SPAZI:
        print(json.dumps({"errore": "Scegli lo spazio di lavoro: --spazio all2digital oppure --spazio all2solve "
                                    "(o fissalo con `lf.py imposta --spazio ...`)."}, ensure_ascii=False))
        sys.exit(1)
    con = db.apri(spazio)
    pulite = db.pulisci_dati_google(con)
    altri, avvisi = comune.leggi_altri(imp, spazio)
    esclusi_nuovi = comune.sincronizza_esclusi(con, altri)
    con.commit()
    a.ctx = SimpleNamespace(imp=imp, spazio=spazio, altri=altri, esplicito=bool(getattr(a, "spazio", None)))
    try:
        esito = a.f(con, a)
    except (SystemExit, OSError) as errore:
        print(json.dumps({"spazio": spazio, "errore": str(errore), **({"avviso_comune": " ".join(avvisi)} if avvisi else {})},
                         ensure_ascii=False))
        sys.exit(1)
    esito = {"spazio": spazio, **esito}
    if pulite:
        esito["dati_google_scaduti_svuotati"] = pulite
    if a.comando in INSERISCONO and altri:
        segnalate = _segna_gia_seguite(con, altri)
        if segnalate:
            esito["gia_seguite_da_altri"] = segnalate
    if esclusi_nuovi:
        presenti = [{"azienda_id": r["id"], "nome": r["nome"]} for r in con.execute("SELECT id, nome, dominio, place_id FROM aziende")
                    if db.escluso(con, r["dominio"], r["place_id"] or "")]
        if presenti:
            esito["avviso_esclusi"] = {"messaggio": "Hanno chiesto di non essere contattate (da un altro PC) ma sono ancora qui: "
                                                    "non scrivere loro e togline i dati con «dimentica».", "aziende": presenti}
    if a.comando in SCRIVONO:
        problema = comune.scrivi(con, imp, spazio)
        if problema:
            avvisi.append(problema)
    if avvisi:
        esito["avviso_comune"] = " ".join(dict.fromkeys(avvisi))
    print(json.dumps(esito, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
