# Hermes OS sur Windows, en une ligne (PowerShell, sans droits d'administrateur) :
#
#     irm https://raw.githubusercontent.com/hermes-os-app/hermes-os/main/install.ps1 | iex
#
# Il reçoit le même HermesOS-Installation.exe que la page des versions, vérifie son empreinte, puis l'installe sans page à cliquer.
# Un second chemin d'installation aurait ses propres pannes : il n'y en a qu'un. Windows demande son accord une fois s'il manque
# WSL, Docker Desktop ou le pilote de la carte graphique.
#
# Choisir plus que le petit modèle de départ : $env:HERMES_OS_FORMULE = 'essentiel'   (base, essentiel, complet, studio)
& {
    $ErrorActionPreference = 'Stop'
    $fr = (Get-UICulture).TwoLetterISOLanguageName -eq 'fr'
    function Dire($francais, $anglais) { if ($fr) { Write-Host $francais } else { Write-Host $anglais } }

    $formule = if ($env:HERMES_OS_FORMULE) { $env:HERMES_OS_FORMULE } else { 'base' }
    if ($formule -notin 'base', 'essentiel', 'complet', 'studio') {
        Dire "HERMES_OS_FORMULE doit valoir base, essentiel, complet ou studio." "HERMES_OS_FORMULE must be base, essentiel, complet or studio."
        return
    }
    $source = if ($env:HERMES_OS_SOURCE) { $env:HERMES_OS_SOURCE } else { 'https://github.com/hermes-os-app/hermes-os/releases/latest/download' }
    $dossier = Join-Path $env:TEMP ('hermes-os-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $dossier | Out-Null
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $fiche = Join-Path $dossier 'derniere.json'
        $exe = Join-Path $dossier 'HermesOS-Installation.exe'
        # curl.exe est dans Windows depuis 2018 ; Invoke-WebRequest, dans PowerShell 5.1, est des dizaines de fois plus lent sur un gros fichier.
        & curl.exe -fsSL --retry 3 -o $fiche "$source/derniere.json"
        if ($LASTEXITCODE) { throw $(if ($fr) { "la dernière version ne se trouve pas ($source)" } else { "the latest version cannot be found ($source)" }) }
        $version = Get-Content $fiche -Raw -Encoding UTF8 | ConvertFrom-Json
        Dire "Hermes OS $($version.version) : téléchargement de $([math]::Round($version.taille / 1MB)) Mo" "Hermes OS $($version.version): downloading $([math]::Round($version.taille / 1MB)) MB"
        & curl.exe -fL --retry 3 -# -o $exe "$source/HermesOS-Installation.exe"
        if ($LASTEXITCODE) { throw $(if ($fr) { 'le téléchargement a été coupé' } else { 'the download was interrupted' }) }
        if ((Get-FileHash $exe -Algorithm SHA256).Hash -ne $version.sha256) {
            throw $(if ($fr) { "le fichier reçu n'est pas celui qui a été publié : rien n'a été lancé" } else { 'the file received is not the one that was published: nothing was run' })
        }
        Dire "Installation. Ne ferme pas cette fenêtre ; Hermes OS s'ouvrira à la fin." "Installing. Keep this window open; Hermes OS opens when it is done."
        $fini = Start-Process $exe -ArgumentList '/SILENT', '/outils=1', "/formule=$formule" -PassThru -Wait
        if ($fini.ExitCode) { throw $(if ($fr) { "l'installeur s'est arrêté (code $($fini.ExitCode))" } else { "the installer stopped (code $($fini.ExitCode))" }) }
        Dire "Hermes OS est installé. Il est sur le bureau et dans le menu Démarrer." "Hermes OS is installed. It is on the desktop and in the Start menu."
    }
    catch {
        Dire "Hermes OS n'a pas pu s'installer : $($_.Exception.Message)" "Hermes OS could not be installed: $($_.Exception.Message)"
    }
    finally { Remove-Item $dossier -Recurse -Force -ErrorAction SilentlyContinue }
}
