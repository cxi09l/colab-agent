#!/usr/bin/env sh
set -eu

REPO_OWNER="lioxiow"
REPO_NAME="colab-agent"
FALLBACK_VERSION="0.1"
FALLBACK_WHEEL_URL="https://github.com/${REPO_OWNER}/${REPO_NAME}/releases/download/v${FALLBACK_VERSION}/colab_agent-${FALLBACK_VERSION}-py3-none-any.whl"

CLI_ONLY=0
WITH_COLAB=0
NO_SHORTCUT=0
EXPLICIT_SOURCE=""
EXPLICIT_VERSION=""

usage() {
    cat <<'EOF'
Colab Agent - All-in-One Installer (Linux / macOS)

Usage:
  ./install.sh [options]
  curl -fsSL https://raw.githubusercontent.com/lioxiow/colab-agent/main/install.sh | sh

Options:
  --cli-only          Install terminal CLI only (skip desktop UI extra)
  --with-colab        Also install google-colab-cli for managed Google Colab runtimes
  --no-shortcut       Skip creating a Linux .desktop application launcher
  --source <spec>     Install from a local path or custom package specifier
  --version <tag>     Install a specific GitHub release tag (e.g. v0.1)
  -h, --help          Show this help message
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --cli-only)
            CLI_ONLY=1
            ;;
        --with-colab)
            WITH_COLAB=1
            ;;
        --no-shortcut)
            NO_SHORTCUT=1
            ;;
        --source)
            shift
            [ $# -gt 0 ] || { echo "Error: --source requires an argument" >&2; exit 2; }
            EXPLICIT_SOURCE="$1"
            ;;
        --version)
            shift
            [ $# -gt 0 ] || { echo "Error: --version requires an argument" >&2; exit 2; }
            EXPLICIT_VERSION="$1"
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
    shift
done

step() {
    printf '\n==> %s\n' "$1"
}

info() {
    printf '    %s\n' "$1"
}

warn() {
    printf '    [!] %s\n' "$1"
}

fetch_text() {
    url="$1"
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --max-time 15 -H "User-Agent: colab-agent-installer" "$url"
    elif command -v wget >/dev/null 2>&1; then
        wget -qO- --timeout=15 --header="User-Agent: colab-agent-installer" "$url"
    else
        return 1
    fi
}

ensure_uv() {
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    if command -v uv >/dev/null 2>&1; then
        info "Found uv at $(command -v uv)"
        return 0
    fi
    info "Installing uv (official Astral installer)..."
    if command -v curl >/dev/null 2>&1; then
        curl -LsSf https://astral.sh/uv/install.sh | sh
    elif command -v wget >/dev/null 2>&1; then
        wget -qO- https://astral.sh/uv/install.sh | sh
    else
        echo "Error: neither curl nor wget is installed. Install curl or uv first." >&2
        exit 1
    fi
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    if ! command -v uv >/dev/null 2>&1; then
        echo "Error: uv installed but not found on PATH. Open a new shell and retry." >&2
        exit 1
    fi
}

resolve_spec() {
    extra=""
    if [ "$CLI_ONLY" -eq 0 ]; then
        extra="[desktop]"
    fi

    if [ -n "$EXPLICIT_SOURCE" ]; then
        if [ -d "$EXPLICIT_SOURCE" ] || [ -f "$EXPLICIT_SOURCE" ]; then
            printf '%s%s\n' "$EXPLICIT_SOURCE" "$extra"
        else
            printf '%s\n' "$EXPLICIT_SOURCE"
        fi
        return 0
    fi

    script_dir=""
    if [ -n "${0:-}" ] && [ -f "$0" ]; then
        script_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
    fi
    if [ -n "$script_dir" ] && [ -f "$script_dir/pyproject.toml" ] && grep -q 'name = "colab-agent"' "$script_dir/pyproject.toml" 2>/dev/null; then
        info "Detected local Colab Agent source checkout at $script_dir" >&2
        printf '%s%s\n' "$script_dir" "$extra"
        return 0
    fi

    wheel_url="$FALLBACK_WHEEL_URL"
    if [ -n "$EXPLICIT_VERSION" ]; then
        case "$EXPLICIT_VERSION" in
            v*) tag="$EXPLICIT_VERSION" ;;
            *) tag="v$EXPLICIT_VERSION" ;;
        esac
        api_url="https://api.github.com/repos/${REPO_OWNER}/${REPO_NAME}/releases/tags/${tag}"
    else
        api_url="https://api.github.com/repos/${REPO_OWNER}/${REPO_NAME}/releases/latest"
    fi

    if release_json="$(fetch_text "$api_url" 2>/dev/null)"; then
        resolved="$(printf '%s\n' "$release_json" | grep -oE 'https://[^"]+\.whl' | head -n 1 || true)"
        if [ -n "$resolved" ]; then
            wheel_url="$resolved"
        fi
    elif [ -n "$EXPLICIT_VERSION" ]; then
        echo "Error: could not resolve release '$EXPLICIT_VERSION' from GitHub." >&2
        exit 1
    else
        warn "Could not query latest GitHub release; falling back to v${FALLBACK_VERSION}." >&2
    fi

    printf 'colab-agent%s @ %s\n' "$extra" "$wheel_url"
}

printf '==============================================\n'
printf '       Colab Agent - All-in-One Installer     \n'
printf '==============================================\n'

step "1/5 Checking package manager (uv)"
ensure_uv

step "2/5 Installing Colab Agent"
PACKAGE_SPEC="$(resolve_spec)"
info "Package spec: $PACKAGE_SPEC"
uv tool install --force --python 3.12 "$PACKAGE_SPEC"

step "3/5 Updating shell PATH and initializing configuration"
uv tool update-shell || true
TOOL_BIN_DIR="$(uv tool dir --bin)"
export PATH="${TOOL_BIN_DIR}:${PATH}"

CONFIG_FILE="$HOME/.colab-agent/config.toml"
if [ -f "$CONFIG_FILE" ]; then
    info "Existing configuration preserved at $CONFIG_FILE"
else
    colab-agent init
    info "Created private configuration and tunnel key at $CONFIG_FILE"
fi

step "4/5 Running environment diagnostics (colab-agent doctor)"
colab-agent doctor

step "5/5 Optional components and desktop integration"
if [ "$WITH_COLAB" -eq 1 ]; then
    info "Installing google-colab-cli..."
    uv tool install --force google-colab-cli
    info "Run 'colab sessions' to sign in with your Google account."
fi

if [ "$CLI_ONLY" -eq 0 ] && [ "$NO_SHORTCUT" -eq 0 ] && [ "$(uname -s)" = "Linux" ]; then
    DESKTOP_BIN="${TOOL_BIN_DIR}/colab-agent-desktop"
    if [ -x "$DESKTOP_BIN" ]; then
        APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
        mkdir -p "$APP_DIR"
        cat > "$APP_DIR/colab-agent.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Colab Agent
Comment=Desktop coding assistant for local Ollama and Google Colab
Exec=${DESKTOP_BIN}
Terminal=false
Categories=Development;IDE;
EOF
        info "Created application launcher at $APP_DIR/colab-agent.desktop"
    fi
fi

if command -v ollama >/dev/null 2>&1; then
    info "Local Ollama detected at $(command -v ollama)"
else
    warn "Ollama not detected. To run local models, install Ollama from https://ollama.com/download"
fi

printf '\nInstallation complete!\n'
if [ "$CLI_ONLY" -eq 0 ]; then
    printf '  Desktop app : colab-agent-desktop\n'
fi
printf '  Terminal CLI: colab-agent --help\n'
printf '  Note: Open a new shell if commands are not immediately on PATH.\n\n'
