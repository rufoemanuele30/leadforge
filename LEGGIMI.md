# LeadForge 2

**Lo usa una chat di Claude, non una persona:** chi lavora scrive «usa leadforge» e la chat apre la skill `leadforge`, che è il manuale d'uso. Ogni comando risponde in JSON e `prossimi` dice alla chat cosa fare adesso. Per le persone c'è `dati/report-<spazio>.html`, con in cima le bozze da mandare a mano.

**Installazione, uso e prova simulata per chi comincia:** apri `guida/index.html`. Per installare su un PC Windows basta incollare in PowerShell:

```
irm https://raw.githubusercontent.com/rufoemanuele30/leadforge/main/installa/installa.ps1 | iex
```

Da lì LeadForge si aggiorna da solo, compresa la skill di Claude.

Trova aziende da fonti lecite, ne controlla il sito, dà un punteggio «opportunità» con i motivi scritti, salva le verifiche fatte dalla chat (`osserva`, sempre con una prova), prepara il giro delle visite di persona (`giro`, `visita`) e le bozze (`bozza`), e tiene il conto dei contatti.

**Il primo contatto è la visita.** Email e WhatsApp promozionali a un'impresa, anche all'indirizzo aziendale, richiedono il consenso: il Garante l'ha ribadito con il provv. n. 351 del 14/05/2026. Per questo `bozza` li blocca finché il titolare non li ha accettati (`consenso`) o non ha risposto.

## Due spazi

Ogni spazio ha il suo archivio e il suo riepilogo; non si vedono tra loro.

| Spazio | Lenti | File |
|---|---|---|
| `all2digital` | **sito** (reputazione forte, sito debole), **automazioni** (molto lavoro che passa a mano) | `dati/all2digital.sqlite`, `dati/report-all2digital.html` |
| `all2solve` | **pulizie** (imprese di pulizia con squadre e lavoro ricorrente: condomini, uffici, case vacanza) | `dati/all2solve.sqlite`, `dati/report-all2solve.html` |

- Lo spazio si sceglie con `--spazio all2digital|all2solve`, prima o dopo il comando. Se manca si usa lo spazio predefinito di questo PC; se manca anche quello, il comando risponde con un errore che chiede di sceglierlo.
- Ogni risposta JSON contiene `"spazio"`. `classifica`, `prossimi` e `mostra` usano solo le lenti dello spazio.
- In `all2solve` il primo contatto chiede un'intervista di 15 minuti, non vende: `mostra` restituisce le regole giuste in `regole_messaggio`.
- `prontopro` vale solo in `all2solve`.

## Impostazioni di questo PC

`dati/impostazioni.json` (fuori da git) contiene:
- `nome`: chi usa LeadForge su questo PC, per esempio «Marta». Compare nei messaggi di `prossimi` e `bozza`;
- `spazio_predefinito`: `all2digital` o `all2solve`;
- `cartella_comune`: percorso della cartella condivisa (vuoto se si lavora da soli);
- `pc`: nome del file nella cartella comune, ricavato dal nome.

```
py -3 lf.py imposta                                   # mostra le impostazioni
py -3 lf.py imposta --nome Marta --spazio all2solve --cartella-comune "D:\Drive\LeadForge"
```

Senza nome tutto funziona lo stesso («chi usa LeadForge»), ma `prossimi` ricorda di impostarlo. Se si cambia il nome cambia anche il nome del file nella cartella comune: il vecchio file resta lì e si può cancellare a mano.

## Più PC sulla stessa cartella comune

Serve quando due persone lavorano sugli stessi spazi: due PC non scrivono alla stessa azienda, e chi chiede di non essere contattato è escluso ovunque.

La cartella è sincronizzata da Drive, OneDrive o Dropbox. **Ogni PC scrive solo il proprio file**, `<cartella_comune>/<spazio>/<pc>.json`, e non apre mai l'archivio SQLite in comune. Il file elenca le aziende seguite (stato diverso da `nuovo`, oppure con una bozza) e le impronte degli esclusi; viene riscritto a fine di ogni comando che cambia qualcosa. A ogni comando si leggono i file degli altri PC.

Le aziende si riconoscono per dominio, altrimenti `place_id`, altrimenti nome (senza forme societarie né accenti) più città.

- Gli esclusi degli altri PC entrano tra gli esclusi di questo.
- `prossimi` salta le aziende che un altro PC sta seguendo e le elenca in `seguite_da_altri`.
- `bozza <id>` si rifiuta se un altro PC segue l'azienda; `--forza` per i casi decisi insieme.
- `aggiungi`, `importa`, `cerca` e `prontopro` inseriscono comunque, ma scrivono «già seguita da X» nelle note e in `gia_seguite_da_altri`.
- `mostra` aggiunge `altri_pc` se l'azienda compare nei file degli altri.
- `squadra` elenca chi segue cosa su tutti i PC, con i conteggi per stato e la data dell'ultimo aggiornamento di ogni file.
- Se la cartella non esiste o non è scrivibile, o un file è illeggibile (sincronizzazione a metà), il comando non fallisce: aggiunge `avviso_comune` alla risposta.

## Requisiti
- Python 3.13, solo libreria standard: nessuna installazione. Su Windows di solito `py -3 lf.py ...`, oppure il percorso del `python.exe` del PC.
- I dati stanno nella cartella `dati` accanto a `lf.py`, fuori da git (archivi SQLite, impostazioni, riepiloghi HTML). Si sposta con la variabile `LEADFORGE_DATI`.
- «La cartella di LeadForge» è quella che contiene `lf.py`: i comandi si lanciano da lì.

## Comandi
Tutti accettano `--spazio` (vedi sopra).

| Comando | A cosa serve |
|---|---|
| `imposta [--nome X] [--spazio S] [--cartella-comune P]` | impostazioni di questo PC; senza argomenti le mostra |
| `prossimi` | coda di lavoro con azione, motivo e comando da lanciare |
| `squadra` | chi segue cosa su tutti i PC dello spazio |
| `importa file.csv`, `aggiungi "Nome" ...`, `cerca "testo" --citta ...` | aziende nuove |
| `prontopro --area roma --max 30` | solo `all2solve`: imprese di pulizia iscritte a ProntoPro (sitemap pubblica, poi una scheda per impresa; prova anche a indovinare il sito dal nome) |
| `sito <id> <url>` | salva il sito trovato a mano (o conferma quello indovinato) e lo controlla |
| `controlla` | controlla i siti nuovi e ricalcola |
| `recensioni <id>` | testo delle recensioni Google |
| `classifica [--lente L]` | le migliori ancora da contattare (lente di default: la prima dello spazio) |
| `mostra <id>` | tutto su un'azienda |
| `osserva <id> --lente --punti --motivo --prova` | motivo verificato dalla chat |
| `giro [--zona Z] [--lente L]` | le aziende da visitare: prima i ritorni in scadenza, poi le migliori mai viste, con prove e metodo |
| `visita <id> --esito assente\|parlato\|incontro\|no [--consenso whatsapp,email]` | registra una visita di persona (visite e messaggi: al massimo 5 passaggi) |
| `consenso <id> --canali whatsapp,email --come "..."` | annota i canali scritti accettati dal titolare |
| `bozza <id> [--canale] --file [--forza]` | il discorso per la visita (default «di persona») o un messaggio; email e WhatsApp solo con il consenso |
| `mandato <id> --bozza <n>` | registra quello che è stato mandato a mano (al massimo 3) |
| `segna <id> risposta\|call\|nota --stato ...` | risposte e passaggi di stato; in `all2solve` c'è lo stato `intervista` |
| `dimentica <id>` | richiesta di non contatto |
| `esporta file.csv` | per Excel o da condividere |

`py -3 lf.py <comando> --help` mostra le opzioni.

## Regole sui dati
- **Fonti ammesse:**
  - API ufficiale Google Places;
  - CSV;
  - inserimento a mano;
  - lettura automatica di siti pubblici (`leadforge/pubblico.py`, oggi ProntoPro). Lo scraping ha tre limiti scritti nel codice: si legge solo ciò che il robots.txt permette, una richiesta ogni 2 secondi, stop al primo blocco (403, 429, CAPTCHA), che non si aggira.
  - Al 14/11/2026 i robots.txt di Instagram, LinkedIn, Facebook, Google Maps e delle ricerche di PagineGialle vietano la lettura: da lì i contatti arrivano a mano (la persona incolla i profili, la chat li mette con `aggiungi`).
- **Contenuti Google** (voto, recensioni, telefono, indirizzo): a ogni avvio si svuotano quelli più vecchi di 30 giorni. Restano nome, sito e `place_id`, che i termini permettono di conservare. Per riaverli si rilancia `cerca` o `recensioni`.
  - Va riletto il capitolo «caching» delle Places API Policies prima di usarlo in grande.
- **Dati personali:** si tengono solo dati aziendali, niente schede di persone.
- **Richieste di non contatto:** chi lo chiede si toglie con `dimentica`. L'impronta del dominio resta tra gli esclusi, e con la cartella comune vale su tutti i PC.
- **Messaggi:** li manda sempre una persona. LeadForge non manda niente.

## Chiave Google
1. Si crea un progetto su console.cloud.google.com, si attiva «Places API (New)» e la fatturazione, e si crea una chiave limitata alla sola Places API.
2. La si salva in `dati/places_key.txt` (oppure nella variabile `GOOGLE_PLACES_KEY`). Claude non la digita e non la legge a schermo.
3. **Costi nel 2026, da ricontrollare sulla pagina prezzi:**
   - la ricerca con voto e recensioni è SKU Enterprise: 1.000 chiamate gratis al mese, ogni chiamata fino a 20 aziende;
   - le recensioni sono SKU Enterprise + Atmosphere, con 1.000 chiamate gratis al mese.

   Conviene mettere un limite di spesa sul progetto.

## Come si estende
| Cosa | Dove | Come |
|---|---|---|
| Una fonte nuova | `leadforge/fonti.py` (API e file) o `leadforge/pubblico.py` (siti letti in automatico, sempre con `leggi_pagina`) | una funzione che chiama `db.aggiungi_azienda` |
| Un servizio ProntoPro | `SERVIZI_PULIZIE` in `leadforge/pubblico.py` | lo slug esatto, come nell'indirizzo del profilo |
| Un segnale del sito | `FIRME` in `leadforge/controllo.py` | si aggiunge alla lista |
| Un motivo di punteggio | `leadforge/punteggio.py` | ogni motivo è `(punti, frase da poter citare)` |
| Una lente nuova | `LENTI` in `leadforge/punteggio.py` e `SPAZI` in `leadforge/db.py` | per esempio per un terzo servizio |
| Frasi delle recensioni | `SEGNALI_RECENSIONI` e `SEGNALI_RECENSIONI_PULIZIE` in `leadforge/punteggio.py` | liste da arricchire con recensioni vere |

## Prova
Per non toccare l'archivio vero, si imposta `LEADFORGE_DATI` su una cartella temporanea. Per simulare due PC si usano due cartelle dati diverse e una cartella comune condivisa.
