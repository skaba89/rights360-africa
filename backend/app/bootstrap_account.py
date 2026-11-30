import argparse
import getpass
from uuid import uuid4
from sqlalchemy import text
from app.auth import hasher
from app.db import get_engine


def _validate_email(email: str) -> str:
    """Normalize + validate an email. Returns the cleaned (stripped, lowercased)
    email. Raises ValueError if empty, longer than 254 chars, or missing '@'.
    """
    cleaned = email.strip().lower()
    if not cleaned or len(cleaned) > 254 or "@" not in cleaned:
        raise ValueError("Invalid email")
    return cleaned


def _validate_password_length(password: str) -> None:
    """Raise ValueError if the password is not between 12 and 256 characters."""
    if not 12 <= len(password) <= 256:
        raise ValueError("Password invalid or confirmation mismatch")


def _validate_password_match(password: str, confirm: str) -> None:
    """Raise ValueError if the password and confirmation do not match."""
    if password != confirm:
        raise ValueError("Password invalid or confirmation mismatch")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    parser.add_argument("--organization", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    try:
        email = _validate_email(args.email)
    except ValueError as e:
        parser.error(str(e))
    password = getpass.getpass("Password (12-256 characters): ")
    try:
        _validate_password_length(password)
    except ValueError as e:
        parser.error(str(e))
    confirm = getpass.getpass("Confirm password: ")
    try:
        _validate_password_match(password, confirm)
    except ValueError as e:
        parser.error(str(e))
    with get_engine(migration=True).begin() as conn:
        org = conn.execute(text("INSERT INTO organizations(id,slug,name) VALUES (:id,:slug,:name) ON CONFLICT (slug) DO NOTHING RETURNING id"), {"id":uuid4(),"slug":args.organization,"name":args.name}).scalar_one_or_none()
        if org is None:
            raise RuntimeError("Organization already exists; bootstrap does not alter existing organizations")
        account = uuid4()
        conn.execute(text("INSERT INTO accounts(id,email,password_hash) VALUES (:id,:email,:hash)"), {"id":account,"email":email,"hash":hasher.hash(password)})
        conn.execute(text("INSERT INTO memberships(account_id,organization_id,role) VALUES (:account,:org,'admin')"), {"account":account,"org":org})
    print("Organization ID:", org)

if __name__ == "__main__":
    main()
