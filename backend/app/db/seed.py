import hashlib
import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.db.models import Document, User, UserRole
from app.repositories.audit_repository import AuditRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.user_repository import UserRepository
from app.services.ingestion_service import ExtractedPage, IngestionService

logger = logging.getLogger(__name__)


async def seed_initial_data(session: AsyncSession) -> None:
    """Idempotently seed default roles, demo users, and starter approved help docs."""
    user_repo = UserRepository(session)
    user_role = await user_repo.ensure_role(
        "user", ["chat:use", "create_ticket"]
    )
    admin_role = await user_repo.ensure_role(
        "admin", ["chat:use", "create_ticket", "documents:manage", "conversations:manage"]
    )

    demo_accounts = [
        ("user@example.com", "Demo User", "DemoPass123!", user_role),
        ("bob@example.com", "Bob Reviewer", "DemoPass123!", user_role),
        ("admin@example.com", "System Admin", "AdminPass123!", admin_role),
    ]

    admin_user_id = None
    for email, full_name, raw_pw, role in demo_accounts:
        existing = await user_repo.get_by_email(email)
        if existing is None:
            usr = User(
                email=email,
                full_name=full_name,
                hashed_password=hash_password(raw_pw),
                status="active",
            )
            session.add(usr)
            await session.flush()
            session.add(UserRole(user_id=usr.id, role_id=role.id))
            await session.flush()
            existing = usr
        if email == "admin@example.com":
            admin_user_id = existing.id

    doc_count_res = await session.execute(select(func.count(Document.id)))
    if int(doc_count_res.scalar_one()) == 0:
        ingestion = IngestionService(
            doc_repo=DocumentRepository(session),
            audit_repo=AuditRepository(session),
        )
        await ingestion.ingest_pages(
            title="User Guide",
            filename="user_guide.pdf",
            content_type="application/pdf",
            pages=[
                ExtractedPage(
                    page=1,
                    section="Dashboard Overview",
                    text=(
                        "The Dashboard gives you an overview of recent activity, pending items, "
                        "and quick actions. Use the left application menu to switch between "
                        "Dashboard, My Requests, Reports, Help Center, and Settings."
                    ),
                ),
                ExtractedPage(
                    page=2,
                    section="Reports",
                    text=(
                        "Where to find reports: Open the Reports page from the main navigation menu, "
                        "choose the report you need from the table, and select Download to export "
                        "the PDF or CSV file. If a report fails to download, contact support or ask "
                        "the assistant to create a support ticket after you confirm."
                    ),
                ),
                ExtractedPage(
                    page=3,
                    section="My Requests",
                    text=(
                        "How to submit a service request: Navigate to My Requests, click New Request, "
                        "select the request category, fill in the summary and business justification, "
                        "and click Submit. Request statuses include Pending Review, In Progress, Approved, "
                        "and Completed."
                    ),
                ),
            ],
            access_scope=["user", "admin"],
            checksum=hashlib.sha256(b"seed-user-guide-v1").hexdigest(),
            uploaded_by=admin_user_id,
        )

        await ingestion.ingest_pages(
            title="Admin Security Policy",
            filename="admin_security_policy.pdf",
            content_type="application/pdf",
            pages=[
                ExtractedPage(
                    page=1,
                    section="Key Rotation & Audit",
                    text=(
                        "Restricted Admin Policy: AI provider API keys and JWT signing secrets must be "
                        "stored exclusively in the backend secret manager and rotated every 90 days. "
                        "Admins must review audit logs weekly in the admin security console."
                    ),
                )
            ],
            access_scope=["admin"],
            checksum=hashlib.sha256(b"seed-admin-policy-v1").hexdigest(),
            uploaded_by=admin_user_id,
        )
        logger.info("seeded_initial_documents_and_users")

    await session.commit()
