import argparse
import getpass
import sqlite3
import sys

from database import create_user, init_alerts_db, init_auth_db, init_db


def main():
    parser = argparse.ArgumentParser(description="Create a ServerOps user")
    parser.add_argument("username")
    parser.add_argument("--role", choices=["admin", "viewer"], default="viewer")
    args = parser.parse_args()

    password = getpass.getpass("Password (at least 12 characters): ")
    if password != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")

    init_db()
    init_alerts_db()
    init_auth_db()
    try:
        create_user(args.username, password, args.role)
    except ValueError as error:
        sys.exit(str(error))
    except sqlite3.IntegrityError:
        sys.exit(f"User '{args.username}' already exists.")
    print(f"Created {args.role} '{args.username}'.")


if __name__ == "__main__":
    main()