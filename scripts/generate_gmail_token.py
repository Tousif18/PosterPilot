"""One-time interactive helper to mint a Gmail OAuth2 refresh token for Secret Manager.

Usage:
    1. Download your OAuth 2.0 Desktop App client JSON from Google Cloud Console
       (e.g., client_secret.json).
    2. Run:
         python scripts/generate_gmail_token.py --client-secrets client_secret.json --output gmail_oauth_secret.json
    3. Sign in with rishitaseal1@gmail.com and grant Gmail send permission.
    4. Upload gmail_oauth_secret.json to Google Secret Manager, then delete the local file.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

GMAIL_SEND_SCOPES = ["https://www.googleapis.com/auth/gmail.send"]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate a Gmail OAuth2 refresh token payload for Google Secret Manager."
    )
    parser.add_argument(
        "--client-secrets",
        required=True,
        help="Path to the OAuth client_secret_*.json downloaded from Google Cloud Console.",
    )
    parser.add_argument(
        "--output",
        default="gmail_oauth_secret.json",
        help="Where to write the Secret Manager JSON payload (default: gmail_oauth_secret.json).",
    )
    args = parser.parse_args()

    client_secrets_path = Path(args.client_secrets)
    if not client_secrets_path.is_file():
        raise SystemExit(f"Client secrets file not found: {client_secrets_path}")

    flow = InstalledAppFlow.from_client_secrets_file(
        str(client_secrets_path),
        scopes=GMAIL_SEND_SCOPES,
    )
    credentials = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
    )

    if not credentials.refresh_token:
        raise SystemExit(
            "Google did not return a refresh_token. "
            "Revoke prior access at https://myaccount.google.com/permissions and retry."
        )

    secret_payload = {
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri or "https://oauth2.googleapis.com/token",
    }

    output_path = Path(args.output)
    output_path.write_text(json.dumps(secret_payload, indent=2), encoding="utf-8")
    print(f"Saved Secret Manager payload to {output_path.resolve()}")
    print("Upload this file to Google Secret Manager, then delete it from your laptop.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
