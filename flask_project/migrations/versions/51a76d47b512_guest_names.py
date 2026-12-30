"""Reserve guest names without losing historical scores."""
from unicodedata import normalize

from alembic import op
import sqlalchemy as sa

revision = "51a76d47b512"
down_revision = "3ab72c8df511"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("record", sa.Column("guest_key", sa.String()))
    connection = op.get_bind()
    seen = set()
    rows = connection.execute(sa.text("SELECT id, mode, name FROM record ORDER BY id")).all()
    for identifier, mode, name in rows:
        key = normalize("NFC", name.strip().casefold())
        if key and (mode, key) not in seen:
            connection.execute(sa.text("UPDATE record SET guest_key=:key WHERE id=:id"),
                               dict(key=key, id=identifier))
            seen.add((mode, key))
    op.create_index("uq_guest_name", "record", ["mode", "guest_key"], unique=True)


def downgrade():
    op.drop_index("uq_guest_name", table_name="record")
    op.drop_column("record", "guest_key")
