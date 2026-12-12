import argparse
from getpass import getpass

from sqlalchemy.exc import IntegrityError

from app.auth import (
    create_user,
    ensure_session_table,
    ensure_user_table,
    list_users,
    reset_user_password,
    set_user_active,
)
from app.database import engine


def confirmed_password():
    password = getpass("Password (minimum 12 characters): ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        raise ValueError("Passwords do not match.")
    return password


def main():
    parser = argparse.ArgumentParser(description="Provision PlayRena dashboard accounts in PostgreSQL.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create", help="Create a dashboard account")
    commands.add_parser("list", help="List dashboard accounts")
    reset = commands.add_parser("reset-password", help="Reset an account password")
    reset.add_argument("username")
    disable = commands.add_parser("disable", help="Disable an account")
    disable.add_argument("username")
    enable = commands.add_parser("enable", help="Re-enable an account")
    enable.add_argument("username")
    args = parser.parse_args()

    ensure_user_table()
    ensure_session_table()
    if args.command == "create":
        username = input("Username: ")
        try:
            print(f"Created dashboard account '{create_user(username, confirmed_password())}'.")
        except IntegrityError:
            raise SystemExit("That username already exists.")
    elif args.command == "list":
        for user in list_users():
            state = "active" if user["is_active"] else "disabled"
            print(f"{user['username']}\t{state}\t{user['created_at']}")
    elif args.command == "reset-password":
        if not reset_user_password(args.username, confirmed_password()):
            raise SystemExit("Dashboard account not found.")
        print(f"Password updated for '{args.username.strip().lower()}'.")
    elif args.command == "disable":
        if not set_user_active(args.username, False):
            raise SystemExit("Dashboard account not found.")
        print(f"Disabled '{args.username.strip().lower()}'.")
    elif args.command == "enable":
        if not set_user_active(args.username, True):
            raise SystemExit("Dashboard account not found.")
        print(f"Enabled '{args.username.strip().lower()}'.")
    engine.dispose()


if __name__ == "__main__":
    main()
