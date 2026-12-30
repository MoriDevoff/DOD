"""Link players to their scores without converting guests into accounts."""
import sqlalchemy as sa
from alembic import op

revision = "6a03ce4e1120"
down_revision = "51a76d47b512"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("account", sa.Column("player_key", sa.String()))
    op.create_index("ix_account_player_key", "account", ["player_key"], unique=True)
    # SQLite accepts a nullable inline reference without rebuilding the table.
    op.execute("ALTER TABLE record ADD COLUMN account_id INTEGER REFERENCES account(id)")


def downgrade():
    op.drop_column("record", "account_id")
    op.drop_index("ix_account_player_key", table_name="account")
    op.drop_column("account", "player_key")
