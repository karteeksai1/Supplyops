"""Development-only demo accounts for the local sample organizations."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from supplyops_api.auth import hash_password
from supplyops_api.models import User


DEMO_USERS = (
    ("viewer@northstar.example", "Northstar Viewer", "ORG-DEMO", "viewer", "Demo-Viewer-Stage3!"),
    ("operator@northstar.example", "Northstar Operator", "ORG-DEMO", "operator", "Demo-Operator-Stage3!"),
    ("manager@northstar.example", "Northstar Manager", "ORG-DEMO", "manager", "Demo-Manager-Stage3!"),
    ("manager@bluebird.example", "Bluebird Manager", "ORG-OTHER", "manager", "Demo-Other-Stage3!"),
)


def ensure_demo_users(db: Session) -> None:
    for email, full_name, organization_id, role_name, password in DEMO_USERS:
        if db.scalar(select(User.user_id).where(User.email == email)) is None:
            db.add(
                User(
                    user_id=str(uuid4()),
                    organization_id=organization_id,
                    email=email,
                    full_name=full_name,
                    password_hash=hash_password(password),
                    role_name=role_name,
                    is_active=True,
                    created_at=datetime.now(timezone.utc).replace(tzinfo=None),
                )
            )
    db.commit()
