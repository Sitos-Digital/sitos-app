from __future__ import annotations

import argparse

from app.notifications import WebhookGateway, dispatch_pending
from app.repository import PostgresRepository
from app.settings import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Envia notificacoes comerciais pendentes.")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    settings = Settings.from_env()
    repository = PostgresRepository(settings.database_url)
    result = dispatch_pending(repository, settings, WebhookGateway(settings), args.limit)
    print(result)


if __name__ == "__main__":
    main()
