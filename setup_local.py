"""Create private settings outside version control. Never print secrets to logs."""

import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet

path = Path(__file__).resolve().parent / ".env"
if not path.exists():
    with path.open("x", encoding="utf-8") as f:
        f.write("DASHBOARD_PASSWORD=" + secrets.token_urlsafe(18) + "\n")
        f.write("SECRET_KEY=" + secrets.token_urlsafe(42) + "\n")
        f.write("DATA_KEY=" + Fernet.generate_key().decode() + "\n")
        f.write("CRON_SECRET=" + secrets.token_urlsafe(36) + "\n")
    os.chmod(path, 0o600)
    print("Created .env. Keep it private and backed up.")
print("Use the DASHBOARD_PASSWORD value from .env to sign in.")
