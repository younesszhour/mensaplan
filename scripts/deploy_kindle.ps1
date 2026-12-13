[CmdletBinding()]
param(
    [string]$TargetDir = "D:\extensions\mensaplan",
    [switch]$SyncImages
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$KindleSrc = Join-Path $RepoRoot "kindle"
$ImageBaseUrl = "https://raw.githubusercontent.com/younesszhour/mensaplan/images"

if (-not (Test-Path $KindleSrc)) {
    throw "Quellverzeichnis nicht gefunden: $KindleSrc"
}

$DriveRoot = [System.IO.Path]::GetPathRoot($TargetDir)
if (-not (Test-Path $DriveRoot)) {
    throw "Kindle-Laufwerk nicht verbunden ($DriveRoot). Bitte Kindle per USB anschließen."
}

New-Item -ItemType Directory -Force -Path $TargetDir, (Join-Path $TargetDir "bin"), (Join-Path $TargetDir "images") | Out-Null

# 1. Alle Textdateien aus kindle/ garantiert als UTF-8 ohne BOM mit Unix-LF schreiben
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$FilesToDeploy = Get-ChildItem -Path $KindleSrc -Recurse -File

foreach ($File in $FilesToDeploy) {
    $RelPath = $File.FullName.Substring($KindleSrc.Length).TrimStart('\', '/')
    $DestPath = Join-Path $TargetDir $RelPath
    $DestParent = Split-Path -Parent $DestPath
    if (-not (Test-Path $DestParent)) {
        New-Item -ItemType Directory -Force -Path $DestParent | Out-Null
    }

    $RawText = [System.IO.File]::ReadAllText($File.FullName, $Utf8NoBom)
    $LfText = $RawText.Replace("`r`n", "`n").Replace("`r", "`n")
    [System.IO.File]::WriteAllText($DestPath, $LfText, $Utf8NoBom)

    # Verifikation: 0 CR-Bytes erlaubt
    $Bytes = [System.IO.File]::ReadAllBytes($DestPath)
    if ($Bytes -contains [byte]13) {
        throw "CRLF-Prüfung fehlgeschlagen für: $DestPath"
    }
    Write-Host "Deployed (LF verifiziert): $RelPath"
}

# 2. Altlasten auf dem Kindle bereinigen (macOS AppleDouble '._*' & alte fehlerhafte ntpd-PID-Datei 'pool.ntp.org')
$JunkFiles = @()
$JunkFiles += Get-ChildItem -Path $TargetDir -Recurse -Force -File | Where-Object { $_.Name -like "._*" }
$StrayNtpPid = Join-Path $TargetDir "pool.ntp.org"
if (Test-Path $StrayNtpPid) {
    $JunkFiles += Get-Item -Force $StrayNtpPid
}

foreach ($Junk in $JunkFiles) {
    Remove-Item -Force $Junk.FullName
    Write-Host "Bereinigt: $($Junk.FullName)"
}

# 3. Optional: Aktuelle Wochenbilder direkt vom 'images'-Branch vorab auf den Kindle laden
if ($SyncImages) {
    $ImgDir = Join-Path $TargetDir "images"
    $Images = @("montag.png", "dienstag.png", "mittwoch.png", "donnerstag.png", "freitag.png", "samstag.png", "wochenende.png", "abendmensa.png")
    $Ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    foreach ($Img in $Images) {
        $Url = "${ImageBaseUrl}/${Img}?t=${Ts}"
        $OutFile = Join-Path $ImgDir $Img
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $OutFile -TimeoutSec 30
        $Len = (Get-Item $OutFile).Length
        if ($Len -lt 1024) {
            throw "Heruntergeladenes Bild unplausibel klein ($Len Bytes): $Img"
        }
        Write-Host "Bild synchronisiert: $Img ($Len Bytes)"
    }
}

Write-Host "`nKindle-Deployment nach '$TargetDir' erfolgreich abgeschlossen."
