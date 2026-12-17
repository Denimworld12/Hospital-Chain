# MedChain hospital installer for Windows, native: one command sets up this laptop as one hospital, with no Docker
# and no Python needed.
#
#   $env:MEDCHAIN_HUB = "100.101.1.99"   # the organiser's hub (their Tailscale IP); asked for if unset
#   irm https://raw.githubusercontent.com/Denimworld12/Hospital-Chain/<release>/deploy/install/install-native.ps1 | iex
#
# The same steps and the same answers as install.ps1 (which runs the node in Docker Desktop instead, and stays the
# alternative): it assumes Tailscale is installed and this laptop is on the organiser's tailnet; checks that, the
# hub and disk space, and says how to fix what is missing; asks for the hospital's name and the join code; finds
# this laptop's Tailscale address itself; downloads this release's self-contained node for Windows
# (packaging/bundle/: it brings its own Python), checks it against the release's SHA256SUMS, enrolls with it, and
# starts the hospital in the background, with a shortcut in your Startup folder so it starts again when you sign
# in. Installing needs no administrator rights (the first time the hospital listens, Windows Defender Firewall may
# ask to allow it, and on a standard account allowing it needs an administrator's password). Windows has no
# restart after a crash: a stopped hospital starts again at the next sign-in, or when you run this again. Your keys
# are made on this laptop and stay here.
#
# Safe to run again: an enrolled laptop is not enrolled twice; it refreshes this laptop's address and facts,
# installs this release's node if it has not yet, and (re)starts the hospital. It never prints a secret.
#
# Optional settings (environment): MEDCHAIN_DIR (default $HOME\MedChain), MEDCHAIN_PORT (8000), MEDCHAIN_VERSION
# (the release to install; default this installer's), MEDCHAIN_BUNDLE (a downloaded bundle .zip, or an unpacked
# bundle folder, instead of downloading one), MEDCHAIN_SERVICE (auto or none: none starts it now but adds no
# Startup shortcut). MEDCHAIN_DISPLAY_NAME and MEDCHAIN_JOIN_CODE, if set, are used instead of asking.
# Works in Windows PowerShell 5.1 and PowerShell 7.
#
# Exit codes, as install-native.sh: 0 the hub placed the hospital ("Done"); 1 something failed (it says what, and
# what to do), including a hospital whose program stopped right after starting; 2 started, but not connected yet.
# It exits with that code when run as a file or as a one-off `powershell -Command`; pasted into an open window
# (irm ... | iex) it sets $LASTEXITCODE to it instead, so that window stays open.

function Install-MedChainNative($Outcome) {
    $InstallerVersion = "1.2.0"
    $Version = if ($env:MEDCHAIN_VERSION) { $env:MEDCHAIN_VERSION } else { "v$InstallerVersion" }
    $Releases = if ($env:MEDCHAIN_RELEASES) { $env:MEDCHAIN_RELEASES } else { "https://github.com/Denimworld12/Hospital-Chain/releases/download" }
    $Dir = if ($env:MEDCHAIN_DIR) { $env:MEDCHAIN_DIR } else { Join-Path $HOME "MedChain" }
    $Port = if ($env:MEDCHAIN_PORT) { [int]$env:MEDCHAIN_PORT } else { 8000 }
    $DirectoryPort = 8100
    $NeedGB = 3
    $Target = "windows-x64"
    $ShortcutName = "MedChain hospital.lnk"

    function Say($text) { Write-Host $text }
    function Ok($text) { Write-Host "  [ok] $text" -ForegroundColor Green }
    function Problem($what, $fix, $after = "Fix that, then run the same command again. Nothing has been changed on this laptop.") {
        $Outcome.Code = 1
        # a half-done download goes, and a folder this run created and left empty goes again, so "nothing has been
        # changed" stays true
        if ($work -and (Test-Path $work)) { Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue }
        if ($createdDir -and (Test-Path $programs) -and -not (Get-ChildItem -Force $programs)) { Remove-Item $programs }
        if ($createdDir -and (Test-Path $Dir) -and -not (Get-ChildItem -Force $Dir)) { Remove-Item $Dir }
        Write-Host ""
        Write-Host "  [!] $what" -ForegroundColor Red
        Write-Host "      What to do: $fix" -ForegroundColor Yellow
        Write-Host ""
        Write-Host "  $after" -ForegroundColor Yellow
    }
    function Read-Name {
        $typed = Read-Host "Your hospital's name, as the dashboard should show it (2 to 60 characters)"
        if ($null -eq $typed) { return $null }  # no one to ask (no input at all)
        return [string]$typed
    }
    function Test-Name($text) { return ($text.Trim() -match '^[^\x00-\x1f\x7f]{2,60}$') }
    # node/enroll.py's normalize_code: 20 letters and digits from its alphabet, any dashes or spaces dropped
    function Test-JoinCode($text) {
        $raw = ($text -replace '[^A-Za-z0-9]', '').ToUpperInvariant()
        return ($raw.Length -eq 20 -and $raw -cmatch '^[ABCDEFGHJKMNPQRSTVWXYZ23456789]+$')
    }
    # Windows PowerShell 5.1 downloads with TLS 1.0 unless told otherwise; GitHub needs 1.2
    function Get-Url($url, $outFile) {
        $oldProtocols = [Net.ServicePointManager]::SecurityProtocol
        $oldProgress = $ProgressPreference
        try {
            [Net.ServicePointManager]::SecurityProtocol = $oldProtocols -bor [Net.SecurityProtocolType]::Tls12
            $ProgressPreference = "SilentlyContinue"  # 5.1's progress bar slows a large download many times over
            Invoke-WebRequest -Uri $url -OutFile $outFile -UseBasicParsing
            return $true
        } catch {
            return $false
        } finally {
            [Net.ServicePointManager]::SecurityProtocol = $oldProtocols
            $ProgressPreference = $oldProgress
        }
    }

    Say ""
    Say "MedChain hospital installer $InstallerVersion (native)"
    Say "-------------------------------------------"

    # ---- 1. This laptop: the MedChain program for Windows on x64 ---------------------------------
    $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    if ($arch -ne "AMD64") {
        Problem "This laptop's processor ($arch) has no MedChain program yet (there is one for 64-bit Intel and AMD)." "Use the Docker installer (install.ps1) instead."
        return
    }
    Ok "This laptop takes the $Target MedChain program"

    # ---- 2. Tailscale, logged in ---------------------------------------------------------------
    $ts = Get-Command tailscale -ErrorAction SilentlyContinue
    $tsExe = if ($ts) { $ts.Source } else { [IO.Path]::Combine([string]$env:ProgramFiles, "Tailscale", "tailscale.exe") }
    if (-not (Test-Path $tsExe)) {
        Problem "Tailscale is not installed." "Install it from https://tailscale.com/download , sign in, and accept the organiser's invite."
        return
    }
    $statusJson = & $tsExe status --json 2>$null | Out-String
    $status = $null
    try { $status = $statusJson | ConvertFrom-Json } catch { }
    if (-not $status -or $status.BackendState -ne "Running") {
        $state = if ($status) { $status.BackendState } else { "not answering" }
        Problem "Tailscale is not connected (state: $state)." "Click the Tailscale icon in the system tray (bottom right, near the clock), choose 'Log in' or 'Connect', and make sure you accepted the organiser's invite."
        return
    }
    $tsIp = @($status.Self.TailscaleIPs | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' })[0]
    $tsName = ([string]$status.Self.DNSName).TrimEnd(".")
    if (-not $tsIp) {
        Problem "Tailscale is connected but this laptop has no Tailscale IPv4 address." "Open the Tailscale admin console or ask the organiser; then run this again."
        return
    }
    $device = if ($tsName) { $tsName } else { [string]$status.Self.HostName }
    Ok "Tailscale is connected: this laptop is $tsIp ($device)"

    # ---- 3. The hub, reachable over the tailnet ------------------------------------------------
    $hub = $env:MEDCHAIN_HUB
    if (-not $hub) { $hub = (Read-Host "The organiser's hub address (their Tailscale IP, e.g. 100.101.1.99)").Trim() }
    if (-not $hub) {
        Problem "No hub address given." "Ask the organiser for their hub address (a 100.x.y.z Tailscale IP)."
        return
    }
    $hubHost = $hub; $hubPort = $DirectoryPort
    if ($hub -match '^(.+):(\d+)$') { $hubHost = $Matches[1]; $hubPort = [int]$Matches[2] }
    # the hub's /health, as install.ps1 asks it: its certificate is the network's own, so it is not checked here;
    # enrollment proves the hub's key later
    $health = ""
    $healthUrl = "https://${hubHost}:${hubPort}/health"
    try {
        if ($PSVersionTable.PSVersion.Major -ge 6) {
            $health = [string](Invoke-WebRequest -Uri $healthUrl -UseBasicParsing -TimeoutSec 6 -SkipCertificateCheck).Content
        } else {
            # Windows PowerShell 5.1: no -SkipCertificateCheck; switch the check off for this one call, and allow TLS 1.2.
            # The callback is compiled C#: a PowerShell scriptblock has no runspace on the TLS thread and fails the call.
            if (-not ('MedChainAcceptAnyCert' -as [type])) {
                Add-Type -TypeDefinition @'
using System.Net.Security;
public static class MedChainAcceptAnyCert {
    public static readonly RemoteCertificateValidationCallback Callback = (sender, cert, chain, errors) => true;
}
'@
            }
            $oldCheck = [Net.ServicePointManager]::ServerCertificateValidationCallback
            $oldProtocols = [Net.ServicePointManager]::SecurityProtocol
            try {
                [Net.ServicePointManager]::ServerCertificateValidationCallback = [MedChainAcceptAnyCert]::Callback
                [Net.ServicePointManager]::SecurityProtocol = $oldProtocols -bor [Net.SecurityProtocolType]::Tls12
                $health = [string](Invoke-WebRequest -Uri $healthUrl -UseBasicParsing -TimeoutSec 6).Content
            } finally {
                [Net.ServicePointManager]::ServerCertificateValidationCallback = $oldCheck
                [Net.ServicePointManager]::SecurityProtocol = $oldProtocols
            }
        }
    } catch { }
    if ($health -notmatch '"directory"') {
        Problem "The organiser's hub at ${hubHost}:${hubPort} does not answer." "Check the address with the organiser, check that their hub is running, and that their laptop shows as connected in your Tailscale menu. A work VPN can block Tailscale: disconnect it."
        return
    }
    Ok "The hub at ${hubHost}:${hubPort} answers"
    $codeLasts = "a limited time"
    if ($health -match '"code_ttl_minutes":\s*(\d+)') {
        $ttl = [int]$Matches[1]
        if ($ttl -ge 60 -and $ttl % 60 -eq 0) {
            $codeLasts = "$($ttl / 60) hour" + $(if ($ttl -gt 60) { "s" } else { "" })
        } else {
            $codeLasts = "$ttl minute" + $(if ($ttl -gt 1) { "s" } else { "" })
        }
    }

    # ---- 4. Disk space ----------------------------------------------------------------------------
    $root = [System.IO.Path]::GetPathRoot([System.IO.Path]::GetFullPath($Dir))
    $drive = New-Object System.IO.DriveInfo($root)
    $freeGB = [math]::Round($drive.AvailableFreeSpace / 1GB, 1)
    if ($freeGB -lt $NeedGB) {
        Problem "Only $freeGB GB free on $root; the hospital needs about $NeedGB GB." "Free some space (empty the Recycle Bin, remove large downloads), or set `$env:MEDCHAIN_DIR to a folder on another drive."
        return
    }
    Ok "$freeGB GB free on $root"

    # ---- 5. Enrolled already? If not: the hospital's name and the join code, checked before the download ----
    $envFile = Join-Path $Dir ".env"
    $id = $null
    if (Test-Path $envFile) {
        $idLine = Select-String -Path $envFile -Pattern '^NODE_ID=(.+)$' | Select-Object -First 1
        if ($idLine -and (Test-Path ([IO.Path]::Combine($Dir, "pki", $idLine.Matches[0].Groups[1].Value, "tls.crt")))) {
            $id = $idLine.Matches[0].Groups[1].Value
        }
    }
    $rerun = [bool]$id
    if ($rerun) {
        Ok "This laptop is already enrolled ($id); keeping its keys"
    } else {
        Say ""
        Say "Enrolling this laptop. The organiser gives you a join code (it works once, for $codeLasts after they make it)."
        $unattended = [bool]$env:MEDCHAIN_DISPLAY_NAME
        $name = if ($env:MEDCHAIN_DISPLAY_NAME) { [string]$env:MEDCHAIN_DISPLAY_NAME } else { "" }
        $joinCode = if ($env:MEDCHAIN_JOIN_CODE) { [string]$env:MEDCHAIN_JOIN_CODE } else { "" }
        if ($unattended -and -not (Test-Name $name)) {
            Problem "The hospital name in `$env:MEDCHAIN_DISPLAY_NAME must be 2 to 60 characters." "Set `$env:MEDCHAIN_DISPLAY_NAME to the hospital's name, then run the same command again."
            return
        }
        while (-not (Test-Name $name)) {
            $name = Read-Name
            if ($null -eq $name) {
                Problem "No hospital name given." "Run it in a PowerShell window and type the name, or set `$env:MEDCHAIN_DISPLAY_NAME."
                return
            }
        }
        if (-not $joinCode -and $unattended) {
            Problem "No join code given." "Set `$env:MEDCHAIN_JOIN_CODE to the code the organiser gave you, then run the same command again."
            return
        }
        if (-not $joinCode) {
            $secure = Read-Host "The join code (like ABCD-EFGH-JKMN-PQRS-TVWX; hidden as you type)" -AsSecureString
            if ($null -eq $secure -or $secure.Length -eq 0) {
                Problem "No join code given." "Ask the organiser for a join code and type it when asked, or set `$env:MEDCHAIN_JOIN_CODE."
                return
            }
            $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
            try { $joinCode = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
            finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
        }
        if (-not (Test-JoinCode $joinCode)) {
            Problem "That is not a join code: a join code is 20 letters and digits in groups of four, like ABCD-EFGH-JKMN-PQRS-TVWX." "Check it with the organiser (or ask for a new one), then run the same command again."
            return
        }
    }

    # ---- 6. The MedChain program for this laptop ----------------------------------------------------
    $createdDir = -not (Test-Path $Dir)
    New-Item -ItemType Directory -Force -Path $Dir | Out-Null
    $archive = "medchain-node-$Version-$Target.zip"
    $programs = Join-Path $Dir "p"
    $program = [IO.Path]::Combine($programs, $Version, "medchain-node")
    $bundle = $env:MEDCHAIN_BUNDLE
    $oldReleases = @()
    if ($bundle -and (Test-Path $bundle -PathType Container)) {
        if (-not (Test-Path (Join-Path $bundle "medchain-node.cmd"))) {
            Problem "$bundle is not a MedChain program folder (it has no medchain-node.cmd)." "Set `$env:MEDCHAIN_BUNDLE to the unpacked folder, or to the downloaded $archive."
            return
        }
        $program = $bundle
        Ok "Using the MedChain program in $program"
    } elseif (-not $bundle -and (Test-Path (Join-Path $program "medchain-node.cmd")) -and (Test-Path ([IO.Path]::Combine($program, "app", "BUNDLE.json")))) {
        Ok "The MedChain program $Version is already on this laptop"
    } else {
        if (-not $bundle) {
            if ($Releases -notmatch '^https://') {
                Problem "MEDCHAIN_RELEASES is ${Releases}: the MedChain program is downloaded only over https." "Set `$env:MEDCHAIN_RELEASES to an https:// address, or remove it."
                return
            }
        }
        New-Item -ItemType Directory -Force -Path $programs | Out-Null
        $work = Join-Path $programs (".d" + [Guid]::NewGuid().ToString("N").Substring(0, 8))
        New-Item -ItemType Directory -Force -Path $work | Out-Null
        try {
            $zip = Join-Path $work "bundle.zip"
            $sums = Join-Path $work "SHA256SUMS"
            if ($bundle) {
                if (-not (Test-Path $bundle -PathType Leaf)) {
                    Problem "`$env:MEDCHAIN_BUNDLE names $bundle, which does not exist." "Set it to the downloaded $archive, or remove it to download it."
                    return
                }
                Copy-Item $bundle $zip
                $archive = Split-Path $bundle -Leaf
                $besideSums = Join-Path (Split-Path $bundle -Parent) "SHA256SUMS"
                if (Test-Path $besideSums) { Copy-Item $besideSums $sums }
            } else {
                Say ""
                Say "Downloading the MedChain program ($Version, $Target)..."
                if (-not (Get-Url "$Releases/$Version/$archive" $zip)) {
                    Problem "Could not download the MedChain program ($Releases/$Version/$archive)." "Check the internet connection. If the address is not found, release $Version has no MedChain program for Windows: ask the organiser, or use the Docker installer (install.ps1)."
                    return
                }
                if (-not (Get-Url "$Releases/$Version/SHA256SUMS" $sums)) {
                    Problem "Could not download the release's checksums ($Releases/$Version/SHA256SUMS)." "Check the internet connection, then run the same command again."
                    return
                }
            }
            # the archive must be exactly the one the release lists
            if (Test-Path $sums) {
                $want = $null
                foreach ($l in Get-Content $sums) {
                    if ($l -match '^([0-9a-fA-F]{64})\s+\*?(.+)$' -and $Matches[2].Trim() -eq $archive) { $want = $Matches[1].ToLowerInvariant(); break }
                }
                if (-not $want) {
                    Problem "The release's SHA256SUMS does not list $archive." "Ask the organiser; do not use this download."
                    return
                }
                $sha = [Security.Cryptography.SHA256]::Create()
                $stream = [IO.File]::OpenRead($zip)
                try { $have = ([BitConverter]::ToString($sha.ComputeHash($stream)) -replace '-', '').ToLowerInvariant() }
                finally { $stream.Dispose(); $sha.Dispose() }
                if ($have -ne $want) {
                    Problem "The downloaded MedChain program does not match the release's checksum: it is damaged or not the real one." "Run the same command again. If it says this again, tell the organiser; do not use this download."
                    return
                }
                Ok "The download matches the release's checksum"
            } else {
                Say "  (no SHA256SUMS beside $bundle`: it is not checked)"
            }
            # Windows PowerShell 5.1 cannot write a path over 259 characters unless Windows long paths are on: the longest
            # file in the archive, under this folder, must fit (the work folder and the final one are the longer prefix)
            $longPaths = (Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -ErrorAction SilentlyContinue).LongPathsEnabled
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            $archiveFile = [IO.Compression.ZipFile]::OpenRead($zip)
            try { $longest = ($archiveFile.Entries | ForEach-Object { $_.FullName.Length } | Measure-Object -Maximum).Maximum }
            finally { $archiveFile.Dispose() }
            $prefix = [math]::Max(([IO.Path]::Combine($work, "unpacked")).Length, ([IO.Path]::Combine($programs, $Version)).Length)
            if ($longPaths -ne 1 -and ($prefix + 1 + $longest) -gt 259) {
                Problem "$Dir is too long a folder: Windows would not accept the longest file name inside the MedChain program ($($prefix + 1 + $longest) characters, and Windows allows 259)." "Set `$env:MEDCHAIN_DIR to a shorter folder, for example C:\MedChain, then run the same command again."
                return
            }
            $unpacked = Join-Path $work "unpacked"
            try {
                if (Test-Path $unpacked) { Remove-Item -Recurse -Force $unpacked }
                [IO.Compression.ZipFile]::ExtractToDirectory($zip, $unpacked)
            } catch {
                Problem "The MedChain program could not be unpacked ($($_.Exception.Message))." "Check the free space on $root, then run the same command again."
                return
            }
            if (-not (Test-Path ([IO.Path]::Combine($unpacked, "medchain-node", "medchain-node.cmd")))) {
                Problem "The download is not a MedChain program (it has no medchain-node.cmd)." "Ask the organiser; do not use this download."
                return
            }
            $newCmd = [IO.Path]::Combine($unpacked, "medchain-node", "medchain-node.cmd")
            & $newCmd version *> $null
            if ($LASTEXITCODE -ne 0) {
                Problem "The MedChain program does not run on this laptop." "Send the organiser what this prints: & `"$newCmd`" version . Meanwhile the Docker installer (install.ps1) works." "Nothing has been changed on this laptop; the hospital's previous program is still in place."
                return
            }
            # the releases already here stay until this one is running (step 10); one that fails puts the hospital back on one of them
            $oldReleases = @(Get-ChildItem -Directory $programs | Where-Object { $_.Name -ne $Version -and -not $_.Name.StartsWith(".") } | ForEach-Object { $_.FullName })
            $versionDir = Join-Path $programs $Version
            if (Test-Path $versionDir) {
                # a running hospital holds its program's files open: stop it before this release replaces its own copy
                $same = Join-Path $program "medchain-node.cmd"
                if (Test-Path $same) { & $same stop --kit $Dir *> $null }
                Remove-Item -Recurse -Force $versionDir
            }
            New-Item -ItemType Directory -Force -Path $versionDir | Out-Null
            Move-Item (Join-Path $unpacked "medchain-node") $program
        } finally {
            Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
        }
        Ok "The MedChain program $Version is in $program"
    }
    $node = Join-Path $program "medchain-node.cmd"
    & $node version *> $null
    if ($LASTEXITCODE -ne 0) {
        Problem "The MedChain program does not run on this laptop." "Send the organiser what this prints: & `"$node`" version . Meanwhile the Docker installer (install.ps1) works."
        return
    }

    # ---- 7. This computer's facts, for the dashboard's proof of origin --------------------------
    $os = if (Get-Command Get-CimInstance -ErrorAction SilentlyContinue) { Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue }
    $env:MEDCHAIN_HOST_NAME = if ($env:COMPUTERNAME) { $env:COMPUTERNAME } else { [Environment]::MachineName }
    $env:MEDCHAIN_HOST_OS = if ($os) { "$($os.Caption) $($os.Version)" } else { [Environment]::OSVersion.VersionString }
    $env:MEDCHAIN_HOST_BOOTED_AT = if ($os) { [string][int64](([DateTimeOffset]$os.LastBootUpTime).ToUnixTimeSeconds()) } else { "" }
    $env:MEDCHAIN_TAILSCALE_DEVICE = $device

    # ---- 8. Enroll (once), or refresh an enrolled laptop's settings -----------------------------------
    if ($rerun) {
        $keep = Get-Content $envFile | Where-Object { $_ -notmatch '^(NODE_PORT|ADVERTISE_ADDR|MEDCHAIN_HOST_NAME|MEDCHAIN_HOST_OS|MEDCHAIN_HOST_BOOTED_AT|MEDCHAIN_TAILSCALE_DEVICE)=' }
        $portLine = Select-String -Path $envFile -Pattern '^NODE_PORT=(\d+)$' | Select-Object -First 1
        $nodePort = if ($env:MEDCHAIN_PORT) { $Port } elseif ($portLine) { $portLine.Matches[0].Groups[1].Value } else { 8000 }
        $Port = $nodePort
        $lines = @($keep) + @("NODE_PORT=$nodePort", "ADVERTISE_ADDR=${tsIp}:$nodePort", "MEDCHAIN_HOST_NAME=$env:MEDCHAIN_HOST_NAME",
            "MEDCHAIN_HOST_OS=$env:MEDCHAIN_HOST_OS", "MEDCHAIN_HOST_BOOTED_AT=$env:MEDCHAIN_HOST_BOOTED_AT",
            "MEDCHAIN_TAILSCALE_DEVICE=$env:MEDCHAIN_TAILSCALE_DEVICE")
        [System.IO.File]::WriteAllLines($envFile, $lines)  # no BOM
    } else {
        $enrolled = $false
        for ($try = 1; $try -le 3; $try++) {
            while (-not (Test-Name $name)) {
                $name = Read-Name
                if ($null -eq $name) {
                    Problem "No hospital name given." "Run it in a PowerShell window and type the name, or set `$env:MEDCHAIN_DISPLAY_NAME."
                    return
                }
            }
            $env:MEDCHAIN_JOIN_CODE = $joinCode
            $env:MEDCHAIN_DISPLAY_NAME = $name.Trim()
            $enroll = @("enroll", "--kit", $Dir, "--hub", "${hubHost}:${hubPort}", "--advertise", $tsIp, "--port", "$Port")
            if ($tsName) { $enroll += @("--also", $tsName) }
            & $node @enroll
            $code = $LASTEXITCODE
            Remove-Item Env:MEDCHAIN_JOIN_CODE -ErrorAction SilentlyContinue
            if ($code -eq 0) { $enrolled = $true; $joinCode = ""; break }
            if ($code -eq 3) {
                if ($unattended) {
                    Problem "That name is taken." "Set `$env:MEDCHAIN_DISPLAY_NAME to a name no other hospital uses, then run the same command again (the same join code still works)."
                    return
                }
                Say "That name is taken: choose another one (the same join code still works)."; $name = ""; continue
            }
            Problem "Enrollment failed (the reason is just above)." "If the code expired, was used or was mistyped, ask the organiser for a new join code, then run the same command again."
            return
        }
        if (-not $enrolled) {
            Problem "No free name after three tries." "Pick a name no other hospital uses, then run the same command again."
            return
        }
        $id = (Select-String -Path $envFile -Pattern '^NODE_ID=(.+)$' | Select-Object -First 1).Matches[0].Groups[1].Value
    }

    # ---- 9. Start (or restart) the hospital, in the background -----------------------------------------
    # the node checks in with the hub only when it starts: a running one is restarted, so step 10 sees the hub's answer of now
    $logs = Join-Path $Dir "logs"
    New-Item -ItemType Directory -Force -Path $logs | Out-Null
    $log = Join-Path $logs "node.log"
    # a hospital this laptop ran with the Docker installer holds the same keys and port: it stops before this one starts
    $dockerExe = Get-Command docker -ErrorAction SilentlyContinue
    $nodeYml = [IO.Path]::Combine($Dir, "deploy", "node.yml")
    if ($dockerExe -and (Test-Path $nodeYml)) {
        & docker info *> $null
        if ($LASTEXITCODE -ne 0) {
            # its container (restart: unless-stopped) would come back next to this one when Docker starts
            Say "  [!] Docker is not running, so a hospital this laptop ran in Docker could not be checked. If it ran one,"
            Say "      run this once Docker is up: docker compose --project-directory `"$Dir`" -f `"$nodeYml`" down"
        }
        $inDocker = @(& docker compose --project-directory $Dir -f $nodeYml ps -q 2>$null | Where-Object { "$_".Trim() })
        if ($inDocker.Count -gt 0) {
            Say "This laptop runs the hospital in Docker: stopping that one, so the native program replaces it..."
            & docker compose --project-directory $Dir -f $nodeYml down *> $null
            if ($LASTEXITCODE -ne 0) {
                Problem "The hospital's Docker container could not be stopped." "Run: docker compose --project-directory `"$Dir`" -f `"$nodeYml`" down , then run the same command again." "This laptop is enrolled; its keys are in $Dir."
                return
            }
        }
    }
    $service = if ($env:MEDCHAIN_SERVICE) { $env:MEDCHAIN_SERVICE } else { "auto" }
    $startupDir = [Environment]::GetFolderPath("Startup")  # empty where there is none (not Windows)
    $startup = if ($startupDir) { Join-Path $startupDir $ShortcutName } else { $null }
    function Start-Hospital($prog) {
        $cmd = Join-Path $prog "medchain-node.cmd"
        & $cmd stop --kit $Dir *> $null
        # pythonw: the bundle's Python without a console window (what medchain-node.cmd runs, minus the window); all
        # it says goes to the log
        $kitArgs = "start --kit `"$Dir`" --log `"$log`""
        $pythonw = [IO.Path]::Combine($prog, "runtime", "pythonw.exe")
        if (Test-Path $pythonw) { $startExe = $pythonw; $startArgs = "-I -m node.native $kitArgs" }
        else { $startExe = $cmd; $startArgs = $kitArgs }
        # no window (Windows PowerShell 5.1 runs only on Windows; PowerShell 7 elsewhere has no window styles)
        $hidden = @{}
        if ($PSVersionTable.PSVersion.Major -lt 6 -or $IsWindows) { $hidden = @{ WindowStyle = "Hidden" } }
        try {
            Start-Process -FilePath $startExe -ArgumentList $startArgs -WorkingDirectory $Dir @hidden | Out-Null
        } catch {
            Problem "Windows could not start the hospital ($($_.Exception.Message))." "Run the same command again. If it says this again, send the organiser this message." "This laptop is enrolled; its keys are in $Dir."
            return $null
        }
        $where = "It does not start by itself when you sign in: run the same command again then."
        if ($service -ne "none" -and $startup) {
            # started again when you sign in: a shortcut in your own Startup folder (no administrator rights, no service)
            try {
                $shell = New-Object -ComObject WScript.Shell
                $link = $shell.CreateShortcut($startup)
                $link.TargetPath = $startExe
                $link.Arguments = $startArgs
                $link.WorkingDirectory = $Dir
                $link.WindowStyle = 7  # minimised (pythonw has no window anyway)
                $link.Description = "MedChain hospital node ($Dir)"
                $link.Save()
                $where = "It starts by itself when you sign in (a crash is not restarted until then)."
            } catch {
                Say "  (could not add it to your Startup folder: run the same command again after a restart)"
            }
        }
        return $where
    }
    $where = Start-Hospital $program
    if (-not $where) { return }

    # ---- 10. Did the hub let it in? -------------------------------------------------------------------
    $tries = if ($env:MEDCHAIN_REGISTER_TRIES) { [int]$env:MEDCHAIN_REGISTER_TRIES } else { 20 }
    Say ""
    Say "Waiting for the hub to place this hospital (up to $($tries * 3)s)..."
    $registered = $false
    $line = ""
    for ($i = 1; $i -le $tries; $i++) {
        $line = [string](@(& $node registered --kit $Dir 2>$null) | Where-Object { "$_".Trim() } | Select-Object -Last 1)
        $code = $LASTEXITCODE
        if ($code -eq 0) { $registered = $true; break }
        if ($code -eq 3) {
            & $node stop --kit $Dir *> $null  # it would only retry, refused, forever
            if ($startup) { Remove-Item $startup -ErrorAction SilentlyContinue }
            $why = $line -replace '^the hub refuses this hospital: ', ''
            Problem "The organiser removed this laptop from the network: the hub refuses its keys ($why)." "Delete the folder $Dir, ask the organiser for a new join code, then run the same command again." "This laptop's hospital has been stopped; nothing else was changed."
            return
        }
        Start-Sleep -Seconds 3
    }
    if (-not $registered) {
        & $node running --kit $Dir *> $null
        if ($LASTEXITCODE -ne 0) {
            Say ""
            Say "  The hospital's last 20 log lines:"
            & $node logs --kit $Dir -n 20 2>&1 | ForEach-Object { Say "    $_" }
            $previous = $oldReleases | Where-Object {
                $c = Join-Path $_ "medchain-node\medchain-node.cmd"
                if (-not (Test-Path $c)) { $false } else { & $c version *> $null; $LASTEXITCODE -eq 0 }
            } | Select-Object -First 1
            if ($previous) {
                $previousProgram = Join-Path $previous "medchain-node"
                & $node stop --kit $Dir *> $null
                Remove-Item -Recurse -Force (Split-Path $program -Parent) -ErrorAction SilentlyContinue
                [void](Start-Hospital $previousProgram)
                Problem "The new MedChain program ($Version) started, then stopped: the hospital is back on its previous program ($(Split-Path $previous -Leaf))." "Send the log lines above to the organiser. Running the same command again tries $Version again." "This laptop is enrolled; its keys are in $Dir."
                return
            }
            Problem "The hospital started, then stopped: its program is not running (its last log lines are just above)." "Send those lines to the organiser. Running the same command again (no new join code needed) fixes a one-off hiccup." "This laptop is enrolled; its keys are in $Dir."
            return
        }
        $Outcome.Code = 2
        $says = if ($line) { $line } else { "nothing (it did not answer)" }
        Say ""
        Write-Host "Started, but not connected yet: the hub has not placed hospital $id." -ForegroundColor Yellow
        Say "  The hospital says: $says"
        Say "  - It keeps trying by itself. If this lasts, send that line to the organiser and check the hub address with them."
        Say "  - Run the same command again to check (no new join code needed)."
    } else {
        Say ""
        Write-Host "Done. This laptop is running hospital $id." -ForegroundColor Green
        Say "  - The organiser sees this laptop's name and live numbers on the dashboard's Nodes page within a minute."
    }
    foreach ($old in $oldReleases) { Remove-Item -Recurse -Force $old -ErrorAction SilentlyContinue }
    Say "  - The first time it runs, Windows Defender Firewall may ask whether Python may use the network: tick 'Private networks' and Allow. On a standard account that needs an administrator's password; without it the hub and the other hospitals cannot reach this laptop."
    Say "  - Keep the laptop plugged in and awake, with Tailscale running. $where"
    Say "  - Your hospital's files and keys are in $Dir (don't share that folder)."
    Say ""
    Say "  Watch it:  & `"$node`" logs --kit `"$Dir`" -f"
    Say "  Leave:     & `"$node`" leave --kit `"$Dir`""
    Say "  Stop:      & `"$node`" stop --kit `"$Dir`""
}

$medchainOutcome = @{ Code = 0 }  # 1 failed, 2 started but not connected yet
Install-MedChainNative $medchainOutcome
if ($medchainOutcome.Code -ne 0) {
    # exit (so a caller sees the outcome) unless this runs in a window someone keeps using: `exit` would close it
    $cli = @([Environment]::GetCommandLineArgs() | Select-Object -Skip 1)
    $oneShot = @($cli | Where-Object { $_ -match '^[-/]{1,2}(c|com\w*|e|ec|enc\w*|f|fi\w*|noni\w*)$' }).Count -gt 0
    $keepOpen = @($cli | Where-Object { $_ -match '^[-/]{1,2}noe\w*$' }).Count -gt 0
    if ($PSCommandPath -or ($oneShot -and -not $keepOpen)) { exit $medchainOutcome.Code }
    $global:LASTEXITCODE = $medchainOutcome.Code
}
