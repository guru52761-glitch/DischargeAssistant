"""Admin command line.

    python -m app.cli create-admin --email you@hospital.org --name "Your Name"
    python -m app.cli seed-demo

`create-admin` prompts for the password (never pass passwords on the command line).
"""

from __future__ import annotations

import argparse
import getpass
import sys
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.encryption import get_encryptor
from app.core.security import hash_password, validate_password_strength
from app.db.base import Base
from app.db.models.enums import ConsentType, UserRole
from app.db.models.identity import Consent, User
from app.db.session import SessionLocal, engine


def create_admin(email: str, name: str) -> int:
    Base.metadata.create_all(bind=engine)
    email = email.strip().lower()
    password = getpass.getpass("New platform admin password: ")
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match.", file=sys.stderr)
        return 1
    err = validate_password_strength(password)
    if err:
        print(err, file=sys.stderr)
        return 1
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        existing = db.scalar(select(User).where(User.email == email))
        if existing:
            if existing.role != UserRole.PLATFORM_ADMIN:
                print("That email belongs to a non-admin account.", file=sys.stderr)
                return 1
            existing.password_hash = hash_password(password)
            db.commit()
            print("Platform admin password updated.")
            return 0
        user = User(
            email=email,
            password_hash=hash_password(password),
            full_name=get_encryptor().encrypt_text(name) or "",
            role=UserRole.PLATFORM_ADMIN,
            email_verified_at=now,
        )
        db.add(user)
        db.flush()
        db.add(Consent(user_id=user.id, consent_type=ConsentType.TERMS, version="v1", granted_at=now))
        db.commit()
    print(f"Platform admin created: {email}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_admin = sub.add_parser("create-admin", help="Create (or reset) a platform admin account")
    p_admin.add_argument("--email", required=True)
    p_admin.add_argument("--name", default="Platform Admin")
    sub.add_parser("seed-demo", help="Create demo accounts and a synthetic sample document")
    sub.add_parser("reset-demo", help="Reset ONLY the 4 @example.com demo accounts (password + MFA) and add missing demo data")
    args = parser.parse_args(argv)
    if args.cmd == "create-admin":
        return create_admin(args.email, args.name)
    if args.cmd in ("seed-demo", "reset-demo"):
        from app.seed import DEMO_ACCOUNTS, demo_password, seed

        seed(reset_demo_credentials=args.cmd == "reset-demo")
        print("Demo accounts:", ", ".join(a["email"] for a in DEMO_ACCOUNTS), "| password:", demo_password())
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
