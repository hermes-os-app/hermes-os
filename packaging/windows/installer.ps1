<#
Hermes OS sous Windows : trouve Python, puis passe la main à `python -m installer`.

    powershell -ExecutionPolicy Bypass -File packaging\windows\installer.ps1 [installer|verifier|reparer|modeles|mettre-a-jour|desinstaller] [options]

SIMULÉ, NON DÉMONTRÉ : écrit sans machine Windows. Tout le travail est dans le paquet Python `installer`, testé ailleurs ;
ici, seulement ce qui doit se faire avant que Python soit trouvé. Rien n'est téléchargé, aucun droit d'administration
n'est demandé : ce qui manque s'affiche avec la commande à lancer.
#>
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Reste)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$racine = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $Reste) { $Reste = @('installer') }

# `python` seul peut être l'alias du Microsoft Store : présent dans le PATH, il n'exécute rien. On juge la réponse,
# pas la présence.
$python = $null
foreach ($essai in @(@('py', '-3'), @('python'), @('python3'))) {
    if (-not (Get-Command $essai[0] -ErrorAction SilentlyContinue)) { continue }
    $avant = @($essai | Select-Object -Skip 1)
    try { $reponse = & $essai[0] @avant -c 'import sys; print((3, 12) <= sys.version_info < (3, 15))' 2>$null } catch { continue }
    if ("$reponse".Trim() -eq 'True') { $python = $essai; break }
}
if (-not $python) {
    if ((Get-UICulture).TwoLetterISOLanguageName -eq 'fr') { Write-Host 'Python 3.12, 3.13 ou 3.14 est introuvable. À installer d''abord, puis relancer ce script :' }
    else { Write-Host 'Python 3.12, 3.13 or 3.14 was not found. Install it first, then run this script again:' }
    Write-Host '    winget install --exact --id Python.Python.3.13'
    exit 1
}

$avant = @($python | Select-Object -Skip 1)
Push-Location $racine
try {
    & $python[0] @avant -m installer @Reste
    $code = $LASTEXITCODE
}
finally { Pop-Location }
exit $code
