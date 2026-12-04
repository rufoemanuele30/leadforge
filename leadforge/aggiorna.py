"""Aggiornamento automatico di LeadForge dal repo GitHub rufoemanuele30/leadforge (ramo main).

Regole:
- non stampa mai su stdout (i comandi rispondono solo JSON): i messaggi vanno su stderr;
- un aggiornamento mancato non fa mai fallire il comando: ogni errore si cattura e si resta sulla versione attuale;
- non tocca mai `dati/`: si sostituiscono solo il codice, la skill modello, l'installatore, il manuale e VERSIONE.
Solo libreria standard.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

REPO = "rufoemanuele30/leadforge"
APP = Path(__file__).resolve().parent.parent
DATI = APP / "dati"
VERSIONE = APP / "VERSIONE"
ULTIMO_CONTROLLO = DATI / ".ultimo_controllo"
INTERVALLO = 10 * 60  # secondi: 60 richieste l'ora è il limite dell'API GitHub senza login
DA_SOSTITUIRE = ("lf.py", "leadforge", "skill", "installa", "guida", "LEGGIMI.md", "VERSIONE")


def _url_versione() -> str:
    return os.environ.get("LEADFORGE_URL_VERSIONE", f"https://api.github.com/repos/{REPO}/commits/main")


def _url_zip() -> str:
    return os.environ.get("LEADFORGE_URL_ZIP", f"https://github.com/{REPO}/archive/refs/heads/main.zip")


def _msg(testo: str) -> None:
    try:
        print(f"[leadforge] {testo}", file=sys.stderr, flush=True)
    except Exception:
        pass


def versione_locale() -> str:
    try:
        return VERSIONE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def versione_online() -> str | None:
    try:
        richiesta = urllib.request.Request(_url_versione(), headers={"User-Agent": "leadforge"})
        with urllib.request.urlopen(richiesta, timeout=4) as r:
            sha = json.load(r)["sha"]
        return sha if isinstance(sha, str) and sha else None
    except Exception:
        return None


def _controllo_recente() -> bool:
    try:
        return time.time() - float(ULTIMO_CONTROLLO.read_text(encoding="utf-8").strip()) < INTERVALLO
    except (OSError, ValueError):
        return False


def _segna_controllo() -> None:
    try:
        DATI.mkdir(parents=True, exist_ok=True)
        ULTIMO_CONTROLLO.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass


def _scarica_e_sostituisci(sha: str) -> bool:
    """Scarica lo zip, lo verifica e sostituisce i file di codice. Se qualcosa va storto ripristina."""
    tmp = None
    fatti: list[tuple[Path, Path | None]] = []  # (destinazione, copia della vecchia)
    try:
        richiesta = urllib.request.Request(_url_zip(), headers={"User-Agent": "leadforge"})
        with urllib.request.urlopen(richiesta, timeout=60) as r:
            dati = r.read()
        tmp = Path(tempfile.mkdtemp(prefix=".aggiorna-", dir=APP))
        with zipfile.ZipFile(io.BytesIO(dati)) as z:
            z.extractall(tmp / "nuovo")
        radici = [p for p in (tmp / "nuovo").iterdir() if p.is_dir()]
        nuova = radici[0] if len(radici) == 1 else tmp / "nuovo"
        if not (nuova / "lf.py").is_file() or not (nuova / "leadforge").is_dir():
            raise RuntimeError("pacchetto scaricato non valido")
        (nuova / "VERSIONE").write_text(sha, encoding="utf-8")
        vecchio = tmp / "vecchio"
        vecchio.mkdir()
        for nome in DA_SOSTITUIRE:
            origine, destinazione = nuova / nome, APP / nome
            if not origine.exists():
                continue
            copia = None
            if destinazione.exists():
                copia = vecchio / nome
                shutil.move(str(destinazione), str(copia))
            fatti.append((destinazione, copia))
            shutil.move(str(origine), str(destinazione))
        return True
    except Exception as errore:
        _msg(f"aggiornamento non riuscito ({errore}): resto sulla versione attuale")
        for destinazione, copia in reversed(fatti):
            try:
                if destinazione.is_dir():
                    shutil.rmtree(destinazione, ignore_errors=True)
                elif destinazione.exists():
                    destinazione.unlink()
                if copia is not None:
                    shutil.move(str(copia), str(destinazione))
            except Exception:
                pass
        return False
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)


def percorso_skill() -> Path:
    return Path.home() / ".claude" / "skills" / "leadforge" / "SKILL.md"


def installa_skill() -> Path | None:
    """Scrive la skill per Claude partendo dal modello, con la cartella e il python di questo PC."""
    try:
        modello = (APP / "skill" / "SKILL.md.modello").read_text(encoding="utf-8")
        testo = modello.replace("{{CARTELLA}}", str(APP)).replace("{{PYTHON}}", sys.executable)
        destinazione = percorso_skill()
        destinazione.parent.mkdir(parents=True, exist_ok=True)
        destinazione.write_text(testo, encoding="utf-8")
        return destinazione
    except Exception as errore:
        _msg(f"skill non installata ({errore})")
        return None


def _aggiorna(forza: bool) -> str | None:
    if not forza:
        if (APP / ".git").exists() or os.environ.get("LEADFORGE_NO_AGGIORNA") or _controllo_recente():
            return None
    try:
        online = versione_online()
        _segna_controllo()
        if not online or online == versione_locale():
            return None
        if not _scarica_e_sostituisci(online):
            return None
        installa_skill()
        _msg(f"aggiornato alla versione {online[:7]}")
        return online[:7]
    except Exception as errore:
        _msg(f"controllo aggiornamenti non riuscito ({errore})")
        return None


def aggiorna_se_serve() -> str | None:
    """Da chiamare all'inizio di lf.py. Restituisce lo sha corto nuovo se ha aggiornato, altrimenti None."""
    return _aggiorna(forza=False)


def rilancia() -> None:
    """Rilancia lo stesso comando con il codice appena aggiornato ed esce con lo stesso codice."""
    env = dict(os.environ, LEADFORGE_NO_AGGIORNA="1")
    esito = subprocess.run([sys.executable, os.path.abspath(sys.argv[0]), *sys.argv[1:]], env=env)
    sys.exit(esito.returncode)


def cmd_aggiorna(con, a):
    """Forza il controllo, ignorando i 10 minuti (non la copia di sviluppo con .git)."""
    prima = versione_locale()
    if (APP / ".git").exists():
        return {"aggiornato": False, "motivo": "copia di sviluppo (c'è .git): non si aggiorna da sola",
                "versione": prima[:7] or None}
    nuova = _aggiorna(forza=True)
    ora = versione_locale()
    return {"aggiornato": bool(nuova), "versione": ora[:7] or None,
            "motivo": "versione nuova installata" if nuova else "già aggiornato, oppure GitHub non raggiungibile"}


def cmd_versione(con, a):
    sha = versione_locale()
    skill = percorso_skill()
    return {"versione": sha[:7] or None, "cartella": str(APP), "python": sys.executable,
            "skill_installata": str(skill) if skill.is_file() else None,
            "copia_di_sviluppo": (APP / ".git").exists()}
