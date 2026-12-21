<#
.SYNOPSIS
    All-in-one installer for Colab Agent on Windows.
.DESCRIPTION
    Installs uv (if missing), provisions Python 3.12 automatically via uv,
    installs Colab Agent (desktop + CLI), initializes personal configuration,
    creates Desktop and Start Menu shortcuts, and verifies the environment.
.EXAMPLE
    .\install.ps1
.EXAMPLE
    .\install.ps1 -WithColab -Launch
.EXAMPLE
    irm https://raw.githubusercontent.com/lioxiow/colab-agent/main/install.ps1 | iex
#>
[CmdletBinding()]
param(
    [string]$Source = "",
    [string]$Version = "",
    [switch]$CliOnly,
    [switch]$WithColab,
    [switch]$NoShortcuts,
    [switch]$Launch,
    [switch]$NonInteractive
)

$ErrorActionPreference = "Stop"

try {
    if (([int][Net.ServicePointManager]::SecurityProtocol -band [int][Net.SecurityProtocolType]::Tls12) -eq 0) {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    }
} catch {
    # Ignore on platforms where ServicePointManager is managed automatically.
}

$RepoOwner = "lioxiow"
$RepoName = "colab-agent"
$FallbackVersion = "0.1"
$FallbackWheelUrl = "https://github.com/$RepoOwner/$RepoName/releases/download/v$FallbackVersion/colab_agent-$FallbackVersion-py3-none-any.whl"

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Info {
    param([string]$Message)
    Write-Host "    $Message" -ForegroundColor Gray
}

function Write-Ok {
    param([string]$Message)
    Write-Host "    [OK] $Message" -ForegroundColor Green
}

function Write-Warn {
    param([string]$Message)
    Write-Host "    [!] $Message" -ForegroundColor Yellow
}

function Add-PathIfPresent {
    param([string]$Dir)
    if ($Dir -and (Test-Path -LiteralPath $Dir)) {
        $entries = $env:PATH -split ";"
        if ($entries -notcontains $Dir) {
            $env:PATH = "$Dir;$env:PATH"
        }
    }
}

function Ensure-Uv {
    Add-PathIfPresent (Join-Path $env:USERPROFILE ".local\bin")
    Add-PathIfPresent (Join-Path $env:USERPROFILE ".cargo\bin")

    $existing = Get-Command uv -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Ok "Found uv at $($existing.Source)"
        return $existing.Source
    }

    Write-Info "Installing uv (official Astral installer)..."
    $uvScript = Invoke-RestMethod -Uri "https://astral.sh/uv/install.ps1" -TimeoutSec 30
    & ([ScriptBlock]::Create($uvScript))

    Add-PathIfPresent (Join-Path $env:USERPROFILE ".local\bin")
    Add-PathIfPresent (Join-Path $env:USERPROFILE ".cargo\bin")

    $installed = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $installed) {
        throw "uv was installed but could not be found on PATH. Open a new terminal and re-run the installer."
    }
    Write-Ok "Installed uv at $($installed.Source)"
    return $installed.Source
}

function Resolve-PackageSpec {
    param(
        [string]$ExplicitSource,
        [string]$ExplicitVersion,
        [bool]$IsCliOnly
    )

    $extra = if ($IsCliOnly) { "" } else { "[desktop]" }

    if ($ExplicitSource) {
        if (Test-Path -LiteralPath $ExplicitSource) {
            return "$ExplicitSource$extra"
        }
        return $ExplicitSource
    }

    if ($PSScriptRoot) {
        $pyproject = Join-Path $PSScriptRoot "pyproject.toml"
        if (Test-Path -LiteralPath $pyproject) {
            $raw = Get-Content -LiteralPath $pyproject -Raw -ErrorAction SilentlyContinue
            if ($raw -match 'name\s*=\s*"colab-agent"') {
                Write-Info "Detected local Colab Agent source checkout at $PSScriptRoot"
                return "$PSScriptRoot$extra"
            }
        }
    }

    $wheelUrl = $FallbackWheelUrl
    $apiUrl = if ($ExplicitVersion) {
        $tag = if ($ExplicitVersion.StartsWith("v")) { $ExplicitVersion } else { "v$ExplicitVersion" }
        "https://api.github.com/repos/$RepoOwner/$RepoName/releases/tags/$tag"
    } else {
        "https://api.github.com/repos/$RepoOwner/$RepoName/releases/latest"
    }

    try {
        $headers = @{ "User-Agent" = "colab-agent-installer" }
        $release = Invoke-RestMethod -Uri $apiUrl -Headers $headers -TimeoutSec 10
        $asset = $release.assets | Where-Object { $_.name -like "*.whl" } | Select-Object -First 1
        if ($asset -and $asset.browser_download_url) {
            $wheelUrl = $asset.browser_download_url
            Write-Info "Resolved release wheel: $($asset.name)"
        }
    } catch {
        if ($ExplicitVersion) {
            throw "Could not resolve release '$ExplicitVersion' from GitHub: $($_.Exception.Message)"
        }
        Write-Warn "Could not query latest GitHub release; falling back to v$FallbackVersion."
    }

    return "colab-agent$extra @ $wheelUrl"
}

function New-WindowsShortcut {
    param(
        [string]$ShortcutPath,
        [string]$TargetPath,
        [string]$IconPath,
        [string]$Description
    )
    $parent = Split-Path -Path $ShortcutPath -Parent
    if ($parent -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($ShortcutPath)
    $shortcut.TargetPath = $TargetPath
    $shortcut.WorkingDirectory = $env:USERPROFILE
    $shortcut.Description = $Description
    if ($IconPath -and (Test-Path -LiteralPath $IconPath)) {
        $shortcut.IconLocation = "$IconPath,0"
    }
    $shortcut.Save()
}

Write-Host "==============================================" -ForegroundColor Magenta
Write-Host "       Colab Agent - All-in-One Installer     " -ForegroundColor Magenta
Write-Host "==============================================" -ForegroundColor Magenta

Write-Step "1/5 Checking package manager (uv)"
$uvExe = Ensure-Uv

Write-Step "2/5 Installing Colab Agent"
$spec = Resolve-PackageSpec -ExplicitSource $Source -ExplicitVersion $Version -IsCliOnly:$CliOnly
Write-Info "Package spec: $spec"
& $uvExe tool install --force --python 3.12 $spec
if ($LASTEXITCODE -ne 0) {
    throw "uv tool install failed with exit code $LASTEXITCODE."
}
Write-Ok "Colab Agent installed successfully."

Write-Step "3/5 Updating shell PATH and initializing configuration"
& $uvExe tool update-shell
$toolBinDir = (& $uvExe tool dir --bin).Trim()
Add-PathIfPresent $toolBinDir

$cliExe = Join-Path $toolBinDir "colab-agent.exe"
$desktopExe = Join-Path $toolBinDir "colab-agent-desktop.exe"
if (-not (Test-Path -LiteralPath $cliExe)) {
    $foundCli = Get-Command colab-agent -ErrorAction SilentlyContinue
    if ($foundCli) { $cliExe = $foundCli.Source }
}

$configPath = Join-Path $env:USERPROFILE ".colab-agent\config.toml"
if (Test-Path -LiteralPath $configPath) {
    Write-Ok "Existing configuration preserved at $configPath"
} else {
    & $cliExe init
    if ($LASTEXITCODE -ne 0) {
        throw "colab-agent init failed with exit code $LASTEXITCODE."
    }
    Write-Ok "Created private configuration and tunnel key at $configPath"
}

Write-Step "4/5 Running environment diagnostics (colab-agent doctor)"
& $cliExe doctor

Write-Step "5/5 Creating shortcuts and checking optional tools"
if (-not $CliOnly -and -not $NoShortcuts -and (Test-Path -LiteralPath $desktopExe)) {
    $toolRoot = (& $uvExe tool dir).Trim()
    $iconCandidates = @(
        (Join-Path $toolRoot "colab-agent\Lib\site-packages\colab_agent\desktop\agent.ico")
    )
    if ($PSScriptRoot) {
        $iconCandidates += (Join-Path $PSScriptRoot "src\colab_agent\desktop\agent.ico")
    }
    $iconPath = $iconCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1

    try {
        $desktopDir = [Environment]::GetFolderPath("Desktop")
        if ($desktopDir) {
            New-WindowsShortcut `
                -ShortcutPath (Join-Path $desktopDir "Colab Agent.lnk") `
                -TargetPath $desktopExe `
                -IconPath $iconPath `
                -Description "Colab Agent Desktop"
            Write-Ok "Desktop shortcut created."
        }
        $startMenuDir = Join-Path ([Environment]::GetFolderPath("Programs")) "Colab Agent"
        New-WindowsShortcut `
            -ShortcutPath (Join-Path $startMenuDir "Colab Agent.lnk") `
            -TargetPath $desktopExe `
            -IconPath $iconPath `
            -Description "Colab Agent Desktop"
        Write-Ok "Start Menu shortcut created."
    } catch {
        Write-Warn "Could not create shortcuts: $($_.Exception.Message)"
    }
} elseif ($CliOnly) {
    Write-Info "CLI-only installation selected; skipping desktop shortcuts."
}

$ollamaCmd = Get-Command ollama -ErrorAction SilentlyContinue
if ($ollamaCmd) {
    Write-Ok "Local Ollama detected at $($ollamaCmd.Source)"
} else {
    Write-Warn "Ollama not detected. To run local models, install Ollama from https://ollama.com/download"
}

if ($WithColab) {
    $wslCmd = Get-Command wsl -ErrorAction SilentlyContinue
    if ($wslCmd) {
        Write-Info "Installing google-colab-cli inside WSL2..."
        & wsl.exe -- sh -lc 'command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | sh; export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"; uv tool install --force google-colab-cli'
        if ($LASTEXITCODE -eq 0) {
            Write-Ok "google-colab-cli installed in WSL2. Run 'wsl colab sessions' to sign in."
        } else {
            Write-Warn "Could not install google-colab-cli in WSL2 automatically. See README.md -> Connect Colab."
        }
    } else {
        Write-Warn "WSL2 is not available. Managed Google Colab on Windows requires WSL2."
    }
}

Write-Host ""
Write-Host "Installation complete!" -ForegroundColor Green
Write-Host "  Desktop app : colab-agent-desktop  (or use the Desktop / Start Menu shortcut)"
Write-Host "  Terminal CLI: colab-agent --help"
Write-Host "  Note: Open a new terminal if 'colab-agent' is not immediately recognized."
Write-Host ""

if (-not $CliOnly -and (Test-Path -LiteralPath $desktopExe)) {
    $shouldLaunch = $Launch.IsPresent
    if (-not $shouldLaunch -and -not $NonInteractive -and [Environment]::UserInteractive) {
        try {
            $answer = Read-Host "Launch Colab Agent Desktop now? [Y/n]"
            $shouldLaunch = ($answer -eq "" -or $answer -match "^[YyOo]")
        } catch {
            $shouldLaunch = $false
        }
    }
    if ($shouldLaunch) {
        Write-Info "Launching Colab Agent Desktop..."
        Start-Process -FilePath $desktopExe
    }
}
