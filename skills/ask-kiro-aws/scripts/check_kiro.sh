#!/usr/bin/env bash
set -euo pipefail

KIRO_CLI="${HOME}/.local/bin/kiro-cli"
EXIT_OK=0
EXIT_NOT_INSTALLED=1
EXIT_AUTH_EXPIRED=2
EXIT_NO_PYTHON=3

check_binary() {
    if [[ ! -x "${KIRO_CLI}" ]]; then
        if command -v kiro-cli &>/dev/null; then
            KIRO_CLI="$(command -v kiro-cli)"
        else
            echo "ERROR: kiro-cli not found."
            echo ""
            echo "Install with:"
            echo "  curl -fsSL https://kiro.dev/install.sh | sh"
            echo ""
            echo "Or download from: https://kiro.dev"
            exit ${EXIT_NOT_INSTALLED}
        fi
    fi
    echo "OK: kiro-cli found at ${KIRO_CLI}"
}

check_auth() {
    if ! "${KIRO_CLI}" whoami &>/dev/null; then
        echo "ERROR: kiro-cli authentication expired or not configured."
        echo ""
        echo "Run:"
        echo "  kiro-cli login"
        echo ""
        echo "This will open a browser for AWS Builder ID authentication."
        exit ${EXIT_AUTH_EXPIRED}
    fi
    local user
    user=$("${KIRO_CLI}" whoami 2>/dev/null | head -1)
    echo "OK: Authenticated as ${user}"
}

check_python() {
    if ! command -v python3 &>/dev/null; then
        echo "ERROR: python3 not found in PATH."
        echo ""
        echo "Install Python 3.8+ via your system package manager."
        exit ${EXIT_NO_PYTHON}
    fi
    local version
    version=$(python3 --version 2>&1)
    echo "OK: ${version}"
}

echo "=== Kiro CLI Pre-flight Check ==="
echo ""
check_binary
check_auth
check_python
echo ""
echo "All checks passed. Ready to delegate to Kiro."
exit ${EXIT_OK}
