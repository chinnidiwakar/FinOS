"""
One-time Gmail OAuth authorization flow.

Run this script once locally to obtain a refresh token, then store it in:
  - .env (local dev): GMAIL_REFRESH_TOKEN=...
  - VPS: infra/sops/<secret>.yaml (encrypted)

Prerequisites:
  1. Go to https://console.cloud.google.com
  2. Create a project (or use an existing one)
  3. Enable the Gmail API
  4. Create OAuth 2.0 credentials → Desktop app type
  5. Download the client secret JSON or note the Client ID and Secret

Usage:
  pip install google-auth-oauthlib   # dev dependency only — not needed at runtime
  python scripts/gmail_authorize.py --client-id <ID> --client-secret <SECRET>

  Or set env vars GMAIL_CLIENT_ID / GMAIL_CLIENT_SECRET and run without flags.
"""

import argparse
import os
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description="Obtain Gmail OAuth refresh token for FinOS")
    parser.add_argument("--client-id",     default=os.environ.get("GMAIL_CLIENT_ID", ""))
    parser.add_argument("--client-secret", default=os.environ.get("GMAIL_CLIENT_SECRET", ""))
    args = parser.parse_args()

    if not args.client_id or not args.client_secret:
        print("ERROR: provide --client-id and --client-secret (or set GMAIL_CLIENT_ID/GMAIL_CLIENT_SECRET)")
        sys.exit(1)

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("ERROR: google-auth-oauthlib not installed.")
        print("  Run: pip install google-auth-oauthlib")
        sys.exit(1)

    client_config = {
        "installed": {
            "client_id":     args.client_id,
            "client_secret": args.client_secret,
            "redirect_uris": ["urn:ietf:wg:oauth:2.0:oob", "http://localhost"],
            "auth_uri":      "https://accounts.google.com/o/oauth2/auth",
            "token_uri":     "https://oauth2.googleapis.com/token",
        }
    }

    flow = InstalledAppFlow.from_client_config(
        client_config,
        scopes=["https://www.googleapis.com/auth/gmail.modify"],
    )
    creds = flow.run_local_server(port=0)

    print("\n=== Gmail OAuth complete ===")
    print(f"GMAIL_CLIENT_ID={args.client_id}")
    print(f"GMAIL_CLIENT_SECRET={args.client_secret}")
    print(f"GMAIL_REFRESH_TOKEN={creds.refresh_token}")
    print("GMAIL_USER=<your gmail address>")
    print("\nAdd these to .env (local) or infra/sops/<secret>.yaml (VPS).")
    print("The refresh token does not expire as long as the app is in use.")


if __name__ == "__main__":
    main()
