"""Retain issued rounds only, and add catalog metadata."""
from alembic import op
from flask import current_app
import sqlalchemy as sa

revision = "8a01c7a2ef11"
down_revision = "6a03ce4e1120"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("location", sa.Column("label", sa.String(160)))
    op.add_column("photo_asset", sa.Column("size_bytes", sa.Integer))
    op.add_column("game_session", sa.Column("round_limit", sa.Integer, nullable=False,
                                            server_default="5"))
    op.execute("""UPDATE game_session SET round_limit = (
        SELECT count(*) FROM round WHERE session_id = game_session.id)
        WHERE EXISTS (SELECT 1 FROM round WHERE session_id = game_session.id)""")
    # Old versions preallocated future, unissued rounds. Never remove an answer.
    op.execute("""DELETE FROM round WHERE number > (
        SELECT current FROM game_session WHERE game_session.id = round.session_id)
        AND NOT EXISTS (SELECT 1 FROM round_result WHERE round_id = round.id)""")
    conn = op.get_bind()
    root = current_app.config["MEDIA_ROOT"]
    for key, path in conn.execute(sa.text("SELECT id, path FROM photo_asset")).all():
        try:
            size = (root / path).stat().st_size
        except OSError:
            continue
        conn.execute(sa.text("UPDATE photo_asset SET size_bytes=:size WHERE id=:key"),
                     {"size": size, "key": key})


def downgrade():
    # Earlier releases cannot resume a session without its planned rounds.
    op.execute("UPDATE game_session SET state='CANCELLED' WHERE state='ACTIVE'")
    op.drop_column("game_session", "round_limit")
    op.drop_column("photo_asset", "size_bytes")
    op.drop_column("location", "label")
