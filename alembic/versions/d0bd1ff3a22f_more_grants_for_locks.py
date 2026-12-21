"""more grants for locks

Revision ID: d0bd1ff3a22f
Revises: b8d4f6a2c901
Create Date: 2026-12-21 21:50:59.814380

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd0bd1ff3a22f'
down_revision: Union[str, Sequence[str], None] = 'b8d4f6a2c901'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROLE = "carsharing_app"

def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
    "GRANT UPDATE ON users TO carsharing_app;"
    "GRANT UPDATE ON passports, driver_licenses TO carsharing_app;"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
    "REVOKE UPDATE ON users TO carsharing_app;"
    "REVOKE UPDATE ON passports, driver_licenses TO carsharing_app;"
    )
