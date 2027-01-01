<#
Ce que le paquet ne peut pas contenir : le pilote de la carte graphique, WSL, puis Docker Desktop. Posés avant Hermes OS par l'installeur
(HermesOS.iss), ou plus tard par « État de l'installation ». Lancé en administrateur : Windows demande l'accord, une seule fois.
Python, Node, Git et les bibliothèques Visual C++ sont déjà dans le paquet.

    outils.ps1 -Sortie <fichier> [-Langue fr|en] [-Compte DOMAINE\nom] [-Manque 'Pilote WSL Docker']
Une ligne par outil dans <fichier> : ok|wsl, redemarrer|wsl, echec|docker|raison
#>
param([Parameter(Mandatory)][string]$Sortie, [string]$Langue = 'fr', [string]$Compte = '', [string]$Manque = '')
# L'installeur est un programme 32 bits : le PowerShell qu'il lance l'est aussi, et Windows y cache wsl.exe, nvidia-smi.exe et le dossier de Docker. Tout
# passait en essai direct, et échouait depuis le .exe (2027-01-01).
if ($env:PROCESSOR_ARCHITEW6432) {
    $suite = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Sortie', $Sortie, '-Langue', $Langue)
    if ($Compte) { $suite += '-Compte', $Compte }
    if ($Manque) { $suite += '-Manque', $Manque }
    & "$env:SystemRoot\Sysnative\WindowsPowerShell\v1.0\powershell.exe" @suite
    exit $LASTEXITCODE
}
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # la barre de PowerShell 5.1 divise le débit par dix
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$lignes = New-Object System.Collections.Generic.List[string]
function T([string]$fr, [string]$en) { if ($Langue -eq 'fr') { $fr } else { $en } }
function Dire([string]$texte) { Write-Host "  $texte" }
$Host.UI.RawUI.WindowTitle = T 'Hermes OS : outils nécessaires' 'Hermes OS: required tools'

# ── Le pilote de la carte graphique, celui que Microsoft a vérifié pour elle ──
# Windows Update sert les trois marques, sans page à trouver ni version à choisir. Il apporte Vulkan ; CUDA et ROCm sont dans nos moteurs.
if ($Manque -match 'Pilote') {
    try {
        Dire (T 'Pilote de la carte graphique : recherche chez Microsoft, 1 à 3 minutes…' 'Graphics card driver: asking Microsoft, 1 to 3 minutes…')
        $session = New-Object -ComObject Microsoft.Update.Session
        $lot = New-Object -ComObject Microsoft.Update.UpdateColl
        foreach ($u in $session.CreateUpdateSearcher().Search("IsInstalled=0 and Type='Driver' and IsHidden=0").Updates) {
            if ($u.DriverClass -ne 'Display') { continue }
            if (-not $u.EulaAccepted) { $u.AcceptEula() }
            [void]$lot.Add($u)
        }
        if ($lot.Count -eq 0) { $lignes.Add('introuvable|pilote') }
        else {
            Dire (T 'Pilote de la carte graphique : installation, 2 à 10 minutes. L''écran peut clignoter.' 'Graphics card driver: installing, 2 to 10 minutes. The screen may flicker.')
            $d = $session.CreateUpdateDownloader(); $d.Updates = $lot; [void]$d.Download()
            $i = $session.CreateUpdateInstaller(); $i.Updates = $lot; $r = $i.Install()
            if ($r.ResultCode -notin 2, 3) { throw "Windows Update, code $($r.ResultCode)" }
            $lignes.Add($(if ($r.RebootRequired) { 'redemarrer|pilote' } else { 'ok|pilote' }))
        }
    } catch { $lignes.Add("echec|pilote|$($_.Exception.Message -replace '[\r\n|]+', ' ')") }
}

# ── WSL, la partie Linux de Windows ──
try {
    & cmd.exe /c "wsl.exe --status >nul 2>&1"
    # WSL répond aussi sans la machine virtuelle de Windows, et Docker ne démarre pas sans elle (2027-01-01).
    if ($LASTEXITCODE -eq 0 -and (Get-CimInstance Win32_OptionalFeature -Filter "Name='VirtualMachinePlatform'").InstallState -eq 1) { $lignes.Add('ok|wsl') }
    else {
        Dire (T 'WSL, la partie Linux de Windows : 1 à 3 minutes…' 'WSL, the Linux part of Windows: 1 to 3 minutes…')
        & wsl.exe --install --no-distribution  # sans `| Out-Host` : relue par PowerShell, sa sortie perdait ses accents
        if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne 3010) {
            # Un Windows 10 dont `wsl --install` ne connaît pas l'option : les deux fonctions, une par une.
            foreach ($f in 'Microsoft-Windows-Subsystem-Linux', 'VirtualMachinePlatform') {
                & dism.exe /online /enable-feature "/featurename:$f" /all /norestart | Out-Null
                if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne 3010) { throw "$f, code $LASTEXITCODE" }
            }
        }
        $lignes.Add('redemarrer|wsl')
    }
} catch { $lignes.Add("echec|wsl|$($_.Exception.Message -replace '[\r\n|]+', ' ')") }

# ── Docker Desktop, chez son éditeur ──
$bureau = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
try {
    if (Test-Path $bureau) { $lignes.Add('ok|docker') }
    else {
        $recu = Join-Path $env:TEMP "hermes-docker-$PID.exe"
        Dire (T 'Docker Desktop : téléchargement, environ 600 Mo…' 'Docker Desktop: downloading, about 600 MB…')
        (New-Object Net.WebClient).DownloadFile('https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe', $recu)
        # Il va tourner en administrateur : sa signature se vérifie d'abord.
        $s = Get-AuthenticodeSignature $recu
        if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'O="?Docker,? Inc') { throw (T 'signature de Docker invalide' 'invalid Docker signature') }
        Dire (T 'Docker Desktop : installation, 2 à 5 minutes…' 'Docker Desktop: installing, 2 to 5 minutes…')
        $p = Start-Process $recu -ArgumentList 'install', '--quiet', '--accept-license', '--backend=wsl-2' -Wait -PassThru
        if (-not (Test-Path $bureau)) { throw "Docker Desktop, code $($p.ExitCode)" }
        if ($Compte) { try { Add-LocalGroupMember -Group 'docker-users' -Member $Compte } catch { } }  # déjà membre, le plus souvent
        $lignes.Add('redemarrer|docker')
    }
} catch { $lignes.Add("echec|docker|$($_.Exception.Message -replace '[\r\n|]+', ' ')") }
finally { if ($recu) { Remove-Item $recu -Force -ErrorAction SilentlyContinue } }

[IO.File]::WriteAllLines($Sortie, $lignes, (New-Object Text.UTF8Encoding $true))
exit 0
