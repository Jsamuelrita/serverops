import argparse
import sqlite3
import sys

from database import (
    create_agent_token,
    init_db,
    init_tokens_db,
    list_agent_tokens,
    revoke_agent_token,
)


def main():
    parser = argparse.ArgumentParser(description="Manage ServerOps agent tokens")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="create a token for a server")
    create.add_argument("server_name")
    sub.add_parser("list", help="list tokens (hashes are never shown)")
    revoke = sub.add_parser("revoke", help="revoke a token by its id")
    revoke.add_argument("token_id", type=int)
    args = parser.parse_args()

    init_db()
    init_tokens_db()

    if args.command == "create":
        try:
            token = create_agent_token(args.server_name)
        except (ValueError, sqlite3.IntegrityError) as error:
            sys.exit(str(error))
        print(f"Token for '{args.server_name}' (shown once, copy it now):")
        print(token)
    elif args.command == "list":
        for t in list_agent_tokens():
            state = f"revoked {t['revoked_at']}" if t["revoked_at"] else "active"
            print(f"{t['id']}  {t['server_name']}  created {t['created_at']}  {state}")
    else:
        if revoke_agent_token(args.token_id):
            print(f"Revoked token {args.token_id}.")
        else:
            sys.exit("No active token with that id.")


if __name__ == "__main__":
    main()