# Installatore di LeadForge per Windows.
# Si lancia con:  irm https://raw.githubusercontent.com/rufoemanuele30/leadforge/main/installa/installa.ps1 | iex
# oppure con un doppio clic su "Installa LeadForge.bat".
# Il testo e' volutamente senza lettere accentate, cosi' si legge bene in qualsiasi console.
#
# Per le prove (non servono a chi usa il programma):
#   LEADFORGE_CARTELLA, LEADFORGE_URL_ZIP, LEADFORGE_URL_VERSIONE,
#   LEADFORGE_NOME, LEADFORGE_CARTELLA_COMUNE (anche vuota = salta la domanda), LEADFORGE_SENZA_DOMANDE

function Installa-LeadForge {
    $ErrorActionPreference = 'Stop'
    $repo = 'rufoemanuele30/leadforge'
    $urlZip = if ($env:LEADFORGE_URL_ZIP) { $env:LEADFORGE_URL_ZIP } else { "https://github.com/$repo/archive/refs/heads/main.zip" }
    $urlVersione = if ($env:LEADFORGE_URL_VERSIONE) { $env:LEADFORGE_URL_VERSIONE } else { "https://api.github.com/repos/$repo/commits/main" }
    $cartella = if ($env:LEADFORGE_CARTELLA) { $env:LEADFORGE_CARTELLA } else { Join-Path $env:USERPROFILE 'LeadForge' }
    $senzaDomande = [bool]$env:LEADFORGE_SENZA_DOMANDE
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }

    Write-Host ''
    Write-Host '=== Installazione di LeadForge ===' -ForegroundColor Cyan
    Write-Host ''

    # ---------- 1. Python ----------
    function Trova-Python {
        $candidati = @(@('py', '-3'), @('python'))
        foreach ($c in $candidati) {
            try {
                $exe = $c[0]
                $resto = @()
                if ($c.Count -gt 1) { $resto = $c[1..($c.Count - 1)] }
                $righe = & $exe @resto -c "import sys; print(sys.executable if sys.version_info >= (3, 10) else '')" 2>$null
                $percorso = ($righe | Select-Object -Last 1)
                if ($percorso -and (Test-Path -LiteralPath "$percorso")) { return "$percorso" }
            } catch { }
        }
        $comuni = Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA 'Programs\Python') -Filter python.exe -Recurse -Depth 1 -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending
        foreach ($p in $comuni) {
            try {
                $ok = & $p.FullName -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
                if ($ok -eq 'True') { return $p.FullName }
            } catch { }
        }
        return $null
    }

    Write-Host '1/5  Cerco Python...'
    $python = Trova-Python
    if (-not $python) {
        Write-Host ''
        Write-Host 'Python (versione 3.10 o piu recente) non e installato su questo computer.' -ForegroundColor Yellow
        Write-Host 'LeadForge ne ha bisogno per funzionare. Posso installarlo io, e gratis: ci vuole circa un minuto.'
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host ''
            Write-Host 'Non riesco a installarlo in automatico. Scaricalo da https://www.python.org/downloads/ ,' -ForegroundColor Red
            Write-Host 'durante l''installazione spunta "Add python.exe to PATH", poi rilancia questo programma.' -ForegroundColor Red
            return
        }
        $risposta = if ($senzaDomande) { 'n' } else { Read-Host 'Lo installo adesso? Scrivi s e premi Invio (qualsiasi altra risposta annulla)' }
        if ($risposta -ne 's') {
            Write-Host 'Va bene, non installo niente. Quando vuoi rilancia questo programma.'
            return
        }
        Write-Host 'Installo Python (se Windows chiede il permesso, rispondi Si)...'
        & winget install -e --id Python.Python.3.13 --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
        $python = Trova-Python
        if (-not $python) {
            Write-Host ''
            Write-Host 'Python e stato installato ma non lo trovo ancora. Chiudi questa finestra, riaprila e rilancia il programma.' -ForegroundColor Yellow
            return
        }
    }
    Write-Host "     Trovato: $python" -ForegroundColor Green

    # ---------- 2. Scarico il programma ----------
    Write-Host ''
    Write-Host "2/5  Scarico LeadForge in $cartella ..."
    $lavoro = Join-Path ([IO.Path]::GetTempPath()) ('leadforge-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $lavoro | Out-Null
    try {
        $zip = Join-Path $lavoro 'leadforge.zip'
        try {
            Invoke-WebRequest -Uri $urlZip -OutFile $zip -UseBasicParsing -Headers @{ 'User-Agent' = 'leadforge' }
        } catch {
            Write-Host 'Non riesco a scaricare LeadForge. Controlla che il computer sia connesso a internet e riprova.' -ForegroundColor Red
            Write-Host "(dettaglio: $($_.Exception.Message))"
            return
        }
        $estratto = Join-Path $lavoro 'estratto'
        Expand-Archive -LiteralPath $zip -DestinationPath $estratto -Force
        $radici = @(Get-ChildItem -LiteralPath $estratto -Directory)
        $nuova = if ($radici.Count -eq 1) { $radici[0].FullName } else { $estratto }
        if (-not (Test-Path -LiteralPath (Join-Path $nuova 'lf.py'))) {
            Write-Host 'Il pacchetto scaricato non e valido (manca lf.py). Riprova piu tardi.' -ForegroundColor Red
            return
        }
        New-Item -ItemType Directory -Path $cartella -Force | Out-Null
        foreach ($nome in @('leadforge', 'skill', 'installa', 'guida')) {
            $vecchia = Join-Path $cartella $nome
            if (Test-Path -LiteralPath $vecchia) { Remove-Item -LiteralPath $vecchia -Recurse -Force }
        }
        foreach ($nome in @('lf.py', 'leadforge', 'skill', 'installa', 'guida', 'LEGGIMI.md')) {
            $origine = Join-Path $nuova $nome
            if (Test-Path -LiteralPath $origine) { Copy-Item -LiteralPath $origine -Destination $cartella -Recurse -Force }
        }
        New-Item -ItemType Directory -Path (Join-Path $cartella 'dati') -Force | Out-Null
        try {
            $sha = (Invoke-RestMethod -Uri $urlVersione -UseBasicParsing -Headers @{ 'User-Agent' = 'leadforge' } -TimeoutSec 10).sha
            if ($sha) { [IO.File]::WriteAllText((Join-Path $cartella 'VERSIONE'), $sha) }
        } catch {
            Write-Host '     (non riesco a leggere il numero di versione: non e un problema, lo scrivera il primo aggiornamento)'
        }
    } finally {
        Remove-Item -LiteralPath $lavoro -Recurse -Force -ErrorAction SilentlyContinue
    }
    Write-Host '     Scaricato.' -ForegroundColor Green

    # ---------- 3. Skill per Claude ----------
    Write-Host ''
    Write-Host '3/5  Collego LeadForge a Claude...'
    $righe = & $python -c "import sys; sys.path.insert(0, sys.argv[1]); from leadforge import aggiorna; p = aggiorna.installa_skill(); print(p if p else '')" $cartella
    $skill = ($righe | Select-Object -Last 1)
    if (-not $skill -or -not (Test-Path -LiteralPath "$skill")) {
        Write-Host 'Non sono riuscito a collegare LeadForge a Claude. Riprova, e se non funziona scrivi a chi ti ha dato il programma.' -ForegroundColor Red
        return
    }
    Write-Host "     Fatto ($skill)" -ForegroundColor Green

    # ---------- 4. Nome e cartella in comune ----------
    Write-Host ''
    Write-Host '4/5  Due domande per cominciare.'
    $nome = $env:LEADFORGE_NOME
    if (-not $nome -and -not $senzaDomande) { $nome = Read-Host 'Come ti chiami? (il nome serve per capire chi segue quale azienda)' }
    $comune = ''
    if ($null -ne $env:LEADFORGE_CARTELLA_COMUNE) {
        $comune = $env:LEADFORGE_CARTELLA_COMUNE
    } elseif (-not $senzaDomande) {
        Write-Host ''
        Write-Host 'Se lavori insieme ad altre persone serve una cartella in comune, sincronizzata con Google Drive, OneDrive o Dropbox:'
        Write-Host 'ogni computer ci scrive il suo file, cosi si vede chi segue cosa. Se non ce l''hai ancora, creala (tasto destro,'
        Write-Host 'Nuovo, Cartella, per esempio "LeadForge" dentro Google Drive, OneDrive o Dropbox) e condividila con gli altri.'
        for ($i = 0; $i -lt 3; $i++) {
            $comune = Read-Host 'Percorso della cartella in comune (esempio D:\Drive\LeadForge). Premi Invio per saltare'
            $comune = "$comune".Trim().Trim('"')
            if (-not $comune -or (Test-Path -LiteralPath $comune -PathType Container)) { break }
            Write-Host "Non trovo la cartella: $comune . Controlla il percorso o premi Invio per saltare (si puo fare dopo, dalla chat)." -ForegroundColor Yellow
            $comune = ''
        }
    }
    $argomenti = @('imposta')
    if ($nome) { $argomenti += @('--nome', $nome) }
    if ($comune) { $argomenti += @('--cartella-comune', $comune) }
    if ($argomenti.Count -gt 1) {
        & $python (Join-Path $cartella 'lf.py') @argomenti | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'Non sono riuscito a salvare il nome o la cartella. Nessun problema: te li chiedera Claude al primo avvio.' -ForegroundColor Yellow
        } else {
            Write-Host '     Salvato.' -ForegroundColor Green
        }
    }

    # ---------- 5. Fine ----------
    Write-Host ''
    Write-Host '5/5  Fatto.' -ForegroundColor Green
    Write-Host ''
    Write-Host 'Apri Claude, scheda Code, scegli una cartella qualsiasi e scrivi:  usa leadforge' -ForegroundColor Cyan
    Write-Host ''
    Write-Host 'LeadForge si aggiorna da solo: non dovrai reinstallarlo.'
}

try {
    Installa-LeadForge
} catch {
    Write-Host ''
    Write-Host 'Qualcosa e andato storto durante l''installazione:' -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Red
    Write-Host 'Riprova; se succede ancora, copia questo messaggio e mandalo a chi ti ha dato il programma.'
}
