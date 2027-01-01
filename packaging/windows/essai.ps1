<#
Le parcours d'une personne qui reçoit le .exe : l'installer, ouvrir le cockpit, s'en servir, redémarrer, réparer, désinstaller.
Chaque point est vérifié sur la machine, pas sur un code de retour. Lancé par `.github/workflows/windows.yml`.
#>
# `Interdits` : les noms qui ne doivent pas être dans le paquet, lus dans `prive/personnel.json`. Vide : le contrôle est sauté.
param([Parameter(Mandatory)][string]$Exe, [Parameter(Mandatory)][string]$Sortie, [string]$Interdits = '')

# Pas 'Stop' : PowerShell y prend pour une erreur fatale la première ligne qu'un programme écrit sur sa sortie d'erreur, même un
# avertissement de pip ou `llama-server --version` (essai n° 8). Chaque point est jugé par `Controler`, `throw` arrête quand même.
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force $Sortie | Out-Null
$app = "$env:LOCALAPPDATA\Programs\HermesOS"
$donnees = "$env:LOCALAPPDATA\HermesOS"
$echecs = @()

# La machine de GitHub a déjà Python, Node et Git ; celle d'un utilisateur, non. Retirés du PATH de l'utilisateur et du système
# le temps de l'essai, sinon une dépendance oubliée dans le paquet passerait inaperçue.
$propre = "$env:SystemRoot\system32;$env:SystemRoot;$env:SystemRoot\System32\Wbem;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
foreach ($portee in 'Machine', 'User') { [Environment]::SetEnvironmentVariable('PATH', $propre, $portee) }
$env:PATH = $propre
Get-ChildItem env: | Where-Object Name -match '^(PYTHON|Python|NODE|npm_|PIP|pythonLocation|JAVA|CONDA)' | ForEach-Object { Remove-Item "env:$($_.Name)" }

function Controler([string]$nom, [scriptblock]$test) {
    try { $ok = [bool](& $test) } catch { $ok = $false; $detail = " : $_" }
    if ($ok) { Write-Host "OK     $nom" } else { Write-Host "ECHEC  $nom$detail"; $script:echecs += $nom }
}
function Repond([string]$adresse, [int]$secondes = 240) {
    $fin = (Get-Date).AddSeconds($secondes)
    while ((Get-Date) -lt $fin) {
        try { if ((Invoke-WebRequest $adresse -UseBasicParsing -TimeoutSec 15).StatusCode -eq 200) { return $true } } catch { }
        Start-Sleep 3
    }
    return $false
}
# Comme si un second disque avait été choisi. Les guillemets autour de `/options` comptent : sans eux Windows coupe au premier
# espace et `--modeles` se perd (2026-12-27).
$modeles = 'C:\Essai\HermesOS-modeles'
function LancerInstallation {
    # Une question invisible a tenu cet essai 58 minutes le 2026-12-23 : au-delà de 35 minutes, c'est un échec, avec son journal.
    $p = Start-Process $Exe -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "`"/options=--sans-ouvrir --modeles $modeles`"" -PassThru
    if (-not $p.WaitForExit(35 * 60 * 1000)) {
        Garder
        Get-Content "$app\installation.log" -Encoding UTF8 -Tail 60 -ErrorAction SilentlyContinue
        throw "l'installation ne se termine pas"
    }
}
function Garder {
    Copy-Item "$app\installation.log", "$env:TEMP\Setup Log*.txt", "$donnees\logs\*.log", "$env:USERPROFILE\.hermes\logs\install.log" $Sortie -ErrorAction SilentlyContinue
}

try {
    Write-Host '=== Contrôle du PC'
    & "$PSScriptRoot\controle.ps1" -Sortie "$env:TEMP\controle.txt"
    $points = Get-Content "$env:TEMP\controle.txt" -Encoding UTF8
    $points | ForEach-Object { Write-Host "  $_" }
    Controler 'chaque point est lu' { ($points | Where-Object { $_ -match '^(ok|alerte|bloque)\|' }).Count -ge 4 }
    Controler 'rien ne bloque sur un PC neuf' { -not ($points -match '^bloque') }

    Write-Host '=== Installer'
    $t = Get-Date
    LancerInstallation
    Write-Host ("durée : {0:N1} min" -f ((Get-Date) - $t).TotalMinutes)
    Garder
    if (Test-Path "$app\installation.log") { Get-Content "$app\installation.log" -Encoding UTF8 -Tail 160 }

    Controler 'le cockpit livré n''est pas reconstruit' { -not (Select-String "$app\installation.log" -Pattern 'npm ci', 'next build' -SimpleMatch) }

    Write-Host '=== Utiliser'
    Controler 'le cockpit répond' { Repond 'http://127.0.0.1:3000/dashboard' }
    if ($echecs) {
        # Le reste échouerait pour la même raison : le journal ci-dessus la donne, inutile de payer vingt minutes de machine.
        Get-ScheduledTask -TaskPath '\HermesOS\' -ErrorAction SilentlyContinue | Get-ScheduledTaskInfo | Format-List | Out-Host
        # `-Encoding` n'existe pas pour PowerShell quand le chemin ne mène à rien : il s'arrêtait là au lieu de conclure.
        Get-ChildItem "$donnees\logs" -Filter 'service-*.log' -ErrorAction SilentlyContinue | ForEach-Object { Get-Content $_.FullName -Tail 60 -Encoding UTF8 }
        throw "le cockpit n'a pas répondu"
    }
    Controler 'le backend répond' { Repond 'http://127.0.0.1:8000/health' 60 }
    Controler 'le cockpit s''affiche dans Edge' {
        # Une page peut répondre 200 et rester blanche : on garde ce que le navigateur a dessiné, et on lit son texte.
        # Edge sans fenêtre est resté quarante minutes sur la page sans rien rendre (2026-12-27) : une limite, et un second essai
        # avec un profil neuf. Seuls les programmes de ce profil sont fermés.
        $edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
        foreach ($sorte in 'png', 'html') {
            foreach ($tour in 1, 2) {
                $profil = "$env:TEMP\edge-$sorte-$tour"
                $quoi = if ($sorte -eq 'png') { "--screenshot=$Sortie\cockpit.png" } else { '--dump-dom' }
                $p = Start-Process $edge -PassThru -RedirectStandardOutput "$Sortie\edge.txt" -ArgumentList '--headless=new', '--disable-gpu',
                    '--no-first-run', "--user-data-dir=$profil", '--window-size=1440,900', '--virtual-time-budget=25000', $quoi, 'http://127.0.0.1:3000/dashboard'
                $rendu = $p.WaitForExit(90000)
                if (-not $rendu) {
                    Write-Host "       Edge ($sorte, essai $tour) : rien en 90 s, fermé"
                    Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" | Where-Object { $_.CommandLine -like "*$profil*" } |
                        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
                    Start-Sleep 2
                }
                if ($sorte -eq 'html') { Copy-Item "$Sortie\edge.txt" "$Sortie\cockpit.html" -Force }
                if ($rendu) { break }
            }
        }
        (Test-Path "$Sortie\cockpit.png") -and (Get-Content "$Sortie\cockpit.html" -Raw -Encoding UTF8) -match 'Dialogue'
    }
    foreach ($route in 'models', 'projects', 'security/autonomy', 'system/runtime-services', 'verification/runners', 'sauvegardes', 'factory/travaux') {
        Controler "API $route" {
            try { $c = (Invoke-WebRequest "http://127.0.0.1:3000/api/v1/$route" -UseBasicParsing -TimeoutSec 60).StatusCode } catch { $c = [int]$_.Exception.Response.StatusCode }
            Write-Host "       $route -> $c"; $c -and $c -lt 500
        }
    }
    Controler 'Hermes Agent est à sa place' { Test-Path "$env:USERPROFILE\.hermes\hermes-agent\cli.py" }
    Controler 'le moteur se lance' { & "$donnees\llama.cpp\llama-server.exe" --version 2>&1 | Out-Host; $LASTEXITCODE -eq 0 }
    Controler 'les raccourcis existent' { (Get-ChildItem "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Hermes OS").Count -ge 5 }
    Controler 'le raccourci ouvre Hermes OS dans sa propre fenêtre' {
        Start-Process "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Hermes OS\Hermes OS.lnk"
        $fin = (Get-Date).AddSeconds(90)
        do {
            Start-Sleep 3
            $sienne = @(Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" | Where-Object { $_.CommandLine -like '*HermesOS\fenetre*' } | ForEach-Object ProcessId)
            $titre = Get-Process -Id $sienne -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle } | Select-Object -First 1 -ExpandProperty MainWindowTitle
        } until ($titre -like 'Hermes OS*' -or (Get-Date) -gt $fin)
        Write-Host "fenêtre : $titre"
        $titre -like 'Hermes OS*' -and $titre -notlike '*Edge*'
    }
    if ($Interdits) { Controler 'rien de personnel' {
        $vus = Get-ChildItem $app -Recurse -File -Include *.py, *.yaml, *.md, *.js, *.json -ErrorAction SilentlyContinue |
            Where-Object FullName -notmatch 'node_modules|\\outils\\|\\\.venv\\' | Select-String -Pattern $Interdits -List |
            # L'adresse des versions signées porte le nom du PC qui les publie : elle ne peut pas ne pas y être.
            Where-Object { -not ($_.Path -eq "$app\paquet.json" -and $_.Line -match '^\s*"source":') }
        $vus | Select-Object -First 5 | Out-Host; -not $vus
    } }

    Write-Host '=== Diagnostic'
    $env:PYTHONUTF8 = '1'
    Push-Location $app
    & "$app\.venv\Scripts\python.exe" -m backend.diagnostic 2>&1 | Tee-Object "$Sortie\diagnostic.txt"
    Pop-Location

    Write-Host '=== L''agent, avec un faux modèle'
    Push-Location $app
    & "$app\.venv\Scripts\python.exe" "packaging\windows\essai_agent.py" 2>&1 | ForEach-Object { "$_" } | Tee-Object "$Sortie\agent.txt"
    Controler 'l''agent répond' { $LASTEXITCODE -eq 0 }
    Pop-Location

    Write-Host '=== Strata, sans son modèle'
    Push-Location $app
    & "$app\.venv\Scripts\python.exe" "packaging\windows\strata_qwen4.py" controler 2>&1 | Tee-Object "$Sortie\strata.txt"
    Controler 'Strata s''installe et se lance' { $LASTEXITCODE -eq 0 }
    Pop-Location

    Write-Host '=== Le Studio, sans ses modèles'
    Push-Location $app
    & "$app\.venv\Scripts\python.exe" -u -m installer.studio_windows --sans-modeles 2>&1 | Tee-Object "$Sortie\studio.txt"
    Controler 'le Studio s''installe' { $LASTEXITCODE -eq 0 }
    # Pas de carte NVIDIA ici : ComfyUI tourne sur le processeur, ce qui suffit pour savoir si chaque nœud se charge.
    Add-Content "$donnees\config\studio.env" 'HERMES_COMFYUI_ARGS=--cpu'
    schtasks /run /tn '\HermesOS\comfyui' | Out-Host
    Controler 'ComfyUI répond' { Repond 'http://127.0.0.1:8188/object_info' 300 }
    & "$app\.venv\Scripts\python.exe" -m installer.studio_windows --verifier 2>&1 | Tee-Object "$Sortie\studio-noeuds.txt"
    Controler 'ComfyUI connaît chaque nœud de la chaîne' { $LASTEXITCODE -eq 0 }
    Get-Content "$donnees\logs\service-comfyui.log" -Tail 60 -Encoding UTF8 -ErrorAction SilentlyContinue
    schtasks /end /tn '\HermesOS\comfyui' | Out-Host
    Controler 'arrêter le Studio l''arrête' { Start-Sleep 5; -not (Get-NetTCPConnection -LocalPort 8188 -State Listen -ErrorAction SilentlyContinue) }
    Pop-Location

    Write-Host '=== Redémarrer les tâches, comme à une ouverture de session'
    foreach ($s in 'backend', 'frontend') { Stop-ScheduledTask -TaskPath '\HermesOS\' -TaskName $s }
    Start-Sleep 5
    Controler 'arrêter la tâche arrête le backend' { -not (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) }
    Controler 'arrêter la tâche arrête le cockpit' { -not (Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue) }
    foreach ($s in 'backend', 'frontend') { Start-ScheduledTask -TaskPath '\HermesOS\' -TaskName $s }
    Controler 'le cockpit revient' { Repond 'http://127.0.0.1:3000/dashboard' }

    Write-Host '=== État de l''installation'
    Controler 'le backend revient' { Repond 'http://127.0.0.1:8000/health' }
    # Les ports publics des petits modèles restent fermés tant que leurs fichiers manquent : c'est le relais lui-même qu'on regarde.
    Controler 'le relais des petits modèles tourne' { (Get-Item "$donnees\petits-services.json" -ErrorAction Stop).LastWriteTime -gt (Get-Date).AddMinutes(-2) }
    Controler 'la page d''état répond, rien n''est téléchargé sans choix' {
        # Le Studio vient d'être installé par cet essai, sur ce même disque : lui seul a le droit d'y être.
        $etat = Invoke-RestMethod 'http://127.0.0.1:3000/api/v1/installation' -TimeoutSec 60
        $etat -and -not (Test-Path "$donnees\modeles\*.gguf") -and -not (Get-ChildItem $modeles -Recurse -File | Where-Object FullName -notlike "$modeles\studio\*")
    }
    Write-Host '=== « Commencer léger », pour de vrai : le petit modèle et la voix, demandés comme depuis le cockpit'
    # L'essai n'installait aucun modèle : personne n'a vu que rien n'était téléchargé sur un PC neuf (2026-12-27).
    Invoke-RestMethod 'http://127.0.0.1:3000/api/v1/installation/installer' -Method Post -ContentType 'application/json' -Body '{"lot": "base"}' -TimeoutSec 60 | Out-Null
    $fin = (Get-Date).AddMinutes(15)
    do {
        Start-Sleep 5
        $etat = Invoke-RestMethod 'http://127.0.0.1:3000/api/v1/installation' -TimeoutSec 60
        $reste = @('base', 'ecoute', 'parole' | Where-Object { $id = $_; ($etat.elements | Where-Object id -eq $id).etat -notin 'pret', 'echec' })
    } until (-not $reste -or (Get-Date) -gt $fin)
    foreach ($id in 'base', 'ecoute', 'parole') {
        $e = $etat.elements | Where-Object id -eq $id
        Write-Host "       $id : $($e.etat), $($e.detail)"
        Controler "$id est installé et répond" { $e.etat -eq 'pret' }
    }
    Controler 'le petit modèle est sur le disque choisi' { Test-Path "$modeles\GGUF\*.gguf" }
    Write-Host '=== La voix, pour de vrai, sur le disque choisi'
    Push-Location $app
    & "$app\.venv\Scripts\python.exe" -u -m installer.petits_modeles voix 2>&1 | Select-Object -Last 6 | Out-Host
    & "$app\.venv\Scripts\python.exe" -X utf8 -c "import installer, asyncio; from backend.installation import essais; print(asyncio.run(essais.voix()))" 2>&1 | Tee-Object "$Sortie\voix.txt" | Select-Object -Last 4 | Out-Host
    Controler 'une phrase dite est réentendue' { (Get-Content "$Sortie\voix.txt" -Raw) -match 'correctement' }
    Controler 'la voix est sur le disque choisi' { Test-Path "$modeles\PocketTTS\synthese\languages\french\model.safetensors" }
    Write-Host '=== Rapport, sans environnement Python'
    & "$app\outils\python\python.exe" -X utf8 -m installer.rapport "$Sortie\rapport.txt" | Out-Host
    Controler 'le rapport contient le journal, pas le nom du compte' { $c = Get-Content "$Sortie\rapport.txt" -Raw -Encoding UTF8; $c -match 'ETAPE 4' -and $c -notmatch [regex]::Escape($env:USERNAME + '\') }
    Controler 'un .exe reçu dit sa version' {
        New-Item "$env:USERPROFILE\Downloads" -ItemType Directory -Force | Out-Null
        Copy-Item $Exe "$env:USERPROFILE\Downloads\HermesOS-Installation.exe" -Force
        $dit = & "$app\.venv\Scripts\python.exe" -X utf8 -c "from pathlib import Path; from backend.maj import exe; print(list(exe._versions([Path.home() / 'Downloads' / 'HermesOS-Installation.exe']).values()), exe.fiche_installee()['version'], exe.recue())"
        Write-Host "       $dit"; $v = (Get-Content "$app\paquet.json" -Raw | ConvertFrom-Json).version; $dit -eq "['$v'] $v None"
    }
    Pop-Location

    Controler 'aucune erreur propre à Windows dans le journal' {
        $vues = Select-String "$donnees\logs\service-backend.log" -Pattern 'DLL load', "module 'os' has no", 'ModuleNotFoundError', 'NotImplementedError' -Encoding UTF8 | Select-Object -First 5
        $vues | ForEach-Object { Write-Host "       $($_.Line.Trim())" }; -not $vues
    }

    Write-Host '=== Installer par-dessus'
    Add-Content "$app\.env" 'REGLAGE_DE_L_UTILISATEUR=garde'
    LancerInstallation
    Garder
    Controler 'le cockpit répond après la mise à jour' { Repond 'http://127.0.0.1:3000/dashboard' }
    Controler 'les réglages sont conservés' { (Get-Content "$app\.env" -Raw) -match 'REGLAGE_DE_L_UTILISATEUR=garde' }

    Write-Host '=== Mise à jour automatique : une version qui échoue rend l''ancienne'
    # `where.exe` tient lieu d'installeur cassé : il se lance, ne pose rien et rend une erreur. Le reste est le vrai chemin.
    $travail = "$donnees\maj"; $prog = "$travail\programme"
    New-Item -ItemType Directory -Force $prog | Out-Null
    Copy-Item "$app\outils\python" "$prog\python" -Recurse -Force
    Copy-Item "$app\installer" "$prog\installer" -Recurse -Force
    Copy-Item "$env:SystemRoot\System32\where.exe" "$travail\casse.exe" -Force
    $ordre = @{ op = 'essai'; app = $app; donnees = $donnees; exe = "$travail\casse.exe"; version = '9999.1.1.1'; travail = $travail
        suivi = "$travail\suivi.json"; sha256 = (Get-FileHash "$travail\casse.exe").Hash.ToLower() } | ConvertTo-Json
    [IO.File]::WriteAllText("$travail\ordre.json", $ordre)
    $avant = Get-Content "$app\paquet.json" -Raw
    Push-Location $prog
    & "$prog\python\python.exe" -X utf8 -m installer.maj_windows "$travail\ordre.json"
    Pop-Location
    $suivi = Get-Content "$travail\suivi.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $suivi.journal | ForEach-Object { Write-Host "  $($_.message)" }
    Write-Host "  $($suivi.message)"
    Controler 'la mise à jour cassée est dite en échec' { $suivi.fini -and -not $suivi.ok }
    Controler 'l''ancienne version est remise' { (Get-Content "$app\paquet.json" -Raw) -eq $avant }
    Controler 'l''ancienne version répond' { Repond 'http://127.0.0.1:3000/dashboard' }

    Write-Host '=== Désinstaller'
    Start-Process "$app\unins000.exe" -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES' -Wait
    Start-Sleep 10
    Controler 'les tâches sont retirées' { -not (Get-ScheduledTask -TaskPath '\HermesOS\' -ErrorAction SilentlyContinue) }
    Controler 'sa fenêtre est fermée' { -not (Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" | Where-Object { $_.CommandLine -like '*HermesOS\fenetre*' }) }
    Controler 'plus rien n''écoute' { -not (Get-NetTCPConnection -LocalPort 3000, 8000 -State Listen -ErrorAction SilentlyContinue) }
    Controler 'le dossier est retiré' { -not (Test-Path "$app\backend") }
    Controler 'les données sont conservées' { Test-Path "$donnees\db" }
}
finally { Garder }

if ($echecs) { Write-Host "`n$($echecs.Count) échec(s) : $($echecs -join ' ; ')"; exit 1 }
Write-Host "`nTout est bon."
exit 0  # sinon le code du dernier programme lancé, qui peut être celui d'un échec provoqué exprès
