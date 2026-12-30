"""Administrative accounts and location photo history."""
from alembic import op
import sqlalchemy as sa

revision = "3ab72c8df511"
down_revision = "c9bc662f9da0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "account",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("username", sa.String(80), unique=True, nullable=False),
        sa.Column("password_hash", sa.String, nullable=False),
        sa.Column("role", sa.String, nullable=False),
        sa.Column("session_hash", sa.String(64)),
        sa.Column("expires_at", sa.DateTime),
    )
    op.create_table(
        "location_photo",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("location_id", sa.Integer, sa.ForeignKey("location.id"), nullable=False),
        sa.Column("photo_id", sa.Integer, sa.ForeignKey("photo_asset.id"), nullable=False),
    )
    op.execute("INSERT INTO location_photo (location_id, photo_id) SELECT id, photo_id FROM location")
    op.create_table(
        "moved_source",
        sa.Column("mode", sa.String, primary_key=True),
        sa.Column("legacy_id", sa.Integer, primary_key=True),
        sa.Column("location_id", sa.Integer, sa.ForeignKey("location.id"), unique=True, nullable=False),
    )


def downgrade():
    op.drop_table("moved_source")
    op.drop_table("location_photo")
    op.drop_table("account")
