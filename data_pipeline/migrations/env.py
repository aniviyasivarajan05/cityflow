from alembic import context
from sqlalchemy import Connection

from data_pipeline.storage.postgres import create_database_engine


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


# The load command passes its own connection. The Alembic command line has none.
provided = context.config.attributes.get("connection")
if provided is not None:
    run_migrations(provided)
else:
    with create_database_engine().connect() as connection:
        run_migrations(connection)
