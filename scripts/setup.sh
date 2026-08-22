#!/usr/bin/env bash
# First-time setup: installs age + sops (via mise), generates an age keypair,
# updates .sops.yaml with your public key, and creates the encrypted secrets file.
set -euo pipefail

SECRETS_FILE="infra/sops/secrets.yaml"
SOPS_CONFIG=".sops.yaml"
AGE_KEY_FILE="${HOME}/.config/sops/age/keys.txt"

echo "=== FinOS first-time setup ==="
echo ""

# ── 1. Check required tools ──────────────────────────────────────────────────
for tool in docker age sops; do
    if ! command -v "$tool" &>/dev/null; then
        echo "Missing: $tool"
        echo ""
        echo "Install with mise (recommended):"
        echo "  mise use --global $tool@latest"
        echo ""
        echo "Or with Homebrew (macOS):"
        echo "  brew install $tool"
        exit 1
    fi
done

# ── 2. Generate age keypair ───────────────────────────────────────────────────
mkdir -p "$(dirname "$AGE_KEY_FILE")"

if [ -f "$AGE_KEY_FILE" ]; then
    echo "Age key already exists at $AGE_KEY_FILE"
else
    echo "Generating age keypair..."
    age-keygen -o "$AGE_KEY_FILE"
    chmod 600 "$AGE_KEY_FILE"
    echo "Saved to $AGE_KEY_FILE  (keep the private key safe — back it up!)"
fi

PUBLIC_KEY=$(grep "^# public key:" "$AGE_KEY_FILE" | awk '{print $NF}')
echo "Public key: $PUBLIC_KEY"
echo ""

# ── 3. Wire public key into .sops.yaml ───────────────────────────────────────
if grep -q "REPLACE_WITH_YOUR_AGE_PUBLIC_KEY" "$SOPS_CONFIG"; then
    # Use perl for in-place edit (works on both macOS and Linux)
    perl -i -pe "s|REPLACE_WITH_YOUR_AGE_PUBLIC_KEY|$PUBLIC_KEY|g" "$SOPS_CONFIG"
    echo "Updated $SOPS_CONFIG with your public key."
fi

# ── 4. Create encrypted secrets file ─────────────────────────────────────────
if [ -f "$SECRETS_FILE" ]; then
    echo "Secrets file already exists at $SECRETS_FILE — skipping creation."
    echo "Edit it with: make secrets-edit"
else
    echo "Creating encrypted secrets template..."

    # Write plaintext to a temp file, encrypt, then wipe
    TMPFILE=$(mktemp)
    trap "rm -f $TMPFILE" EXIT
    cat > "$TMPFILE" <<'YAML'
POSTGRES_PASSWORD: "changeme_strong_password"
REDIS_PASSWORD: "changeme_redis_password"
SECRET_KEY: "changeme_32_char_secret_key_replace_me"
ENCRYPTION_KEY: "changeme_pgcrypto_key_replace_me"
ANTHROPIC_API_KEY: ""
GOOGLE_SERVICE_ACCOUNT_JSON: ""
GOOGLE_SPREADSHEET_ID: ""
YAML

    SOPS_AGE_KEY_FILE="$AGE_KEY_FILE" sops --encrypt "$TMPFILE" > "$SECRETS_FILE"
    echo "Encrypted secrets written to $SECRETS_FILE"
fi

echo ""
echo "=== Setup complete ==="
echo ""
echo "Next steps:"
echo "  1. Edit secrets:         make secrets-edit"
echo "  2. Decrypt to .env:      make decrypt"
echo "  3. Start services:       make up"
echo "  4. Run DB migrations:    make migrate"
echo ""
echo "Reminder: back up $AGE_KEY_FILE — without it you cannot decrypt your secrets."
