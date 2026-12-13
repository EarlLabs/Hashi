#!/usr/bin/env python3
"""hashi — writes the control plane's route contract to spec/contract/openapi.json.

WHAT: builds the FastAPI application in this process, asks it for its OpenAPI
      schema and writes that schema, key-sorted, to the committed contract file.
      Nothing is served and nothing is connected to: the app is constructed, never
      started, so no database, no network and no lifespan task runs.

WHY:  aikit's spec check (``bin/spec check``) compares every endpoint a scenario
      diagram names against this file — ``POST /users/{user_id}/links`` drawn in
      a scenario must exist in the code. Without a contract that comparison does
      not happen at all, and a diagram can name a route nobody built.

WHY generated and not served. ``create_app`` turns ``openapi_url`` off on
      purpose: a public schema of the panel is free reconnaissance from inside
      Russia. ``app.openapi()`` still builds the same schema in-process, so the
      contract comes from the code without the running service ever exposing it.
      The file holds nothing the repository's route code does not already say.

WHY throwaway settings. ``Settings`` refuses to construct without a database URL,
      a secret key and a well-formed password hash. The values below satisfy the
      validators and are never used for anything: the engine is created lazily
      and is disposed before exit without having opened a connection. Every
      router is mounted unconditionally, so these values cannot change the schema.

HOW:  ``make spec-contract`` (or ``.venv/bin/python scripts/spec/openapi.py``).
      Run it after a change to the routes, and commit the file with that change:
      its diff is the change to the contract.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
CONTRACT = REPO / "spec" / "contract" / "openapi.json"

sys.path.insert(0, str(REPO))

from control.app.crypto import hash_password  # noqa: E402
from control.app.main import create_app  # noqa: E402
from control.app.settings import Settings  # noqa: E402


def main() -> int:
    settings = Settings(
        secret_key="contract-generation-only-not-a-secret-0000000000",
        database_url="postgresql+asyncpg://contract:contract@127.0.0.1:1/contract",
        operator_password_hash=hash_password("contract-generation-only"),
        public_host="contract.invalid",
    )
    app = create_app(settings)
    try:
        schema = app.openapi()
    finally:
        asyncio.run(app.state.database.dispose())

    CONTRACT.parent.mkdir(parents=True, exist_ok=True)
    CONTRACT.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", "utf-8")
    print(f"{CONTRACT.relative_to(REPO)}: {len(schema.get('paths', {}))} path(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
