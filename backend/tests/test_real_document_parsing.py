import io

import pytest
from docx import Document as DocxDocument
from httpx import AsyncClient

from app.core.config import Settings
from app.db.models import User
from tests.conftest import FakeAIService, auth_headers_for


def _build_real_docx_bytes() -> bytes:
    doc = DocxDocument()
    doc.add_heading("Billing & Invoices", level=1)
    doc.add_paragraph(
        "To download your monthly invoice, open Settings and select Billing History."
    )
    doc.add_heading("Refund Policy", level=1)
    doc.add_paragraph(
        "Refund requests must be submitted within 14 calendar days of the charge."
    )
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _build_minimal_pdf_bytes(text_lines: list[str]) -> bytes:
    """Create a valid single-page PDF 1.4 document with extractable Helvetica text."""
    escaped = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in text_lines]
    text_ops = "\n".join(f"({ln}) Tj T*" for ln in escaped)
    stream_data = f"BT\n/F1 12 Tf\n14 TL\n72 720 Td\n{text_ops}\nET".encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
            + stream_data
            + b"\nendstream\nendobj\n"
        ),
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(pdf)


@pytest.mark.asyncio
async def test_ingest_real_docx_and_retrieve_citations(
    client: AsyncClient,
    seeded_users: dict[str, User],
    test_settings: Settings,
    fake_ai: FakeAIService,
):
    admin_headers = auth_headers_for(seeded_users["admin"], ["admin"], test_settings)
    user_headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)

    docx_bytes = _build_real_docx_bytes()
    ingest_resp = await client.post(
        "/api/v1/documents/ingest",
        headers=admin_headers,
        data={"title": "Billing Handbook", "access_scope": "user,admin"},
        files={
            "file": (
                "billing_handbook.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert ingest_resp.status_code == 200
    ingest_data = ingest_resp.json()
    assert ingest_data["chunks_created"] >= 2
    assert ingest_data["document"]["version"] == 1

    fake_ai.reply = "Open Settings and select Billing History to download your monthly invoice."
    chat_resp = await client.post(
        "/api/v1/chat/messages",
        headers=user_headers,
        json={"message": "How do I download my monthly invoice from Billing History?"},
    )
    assert chat_resp.status_code == 200
    sources = chat_resp.json()["sources"]
    assert any(
        s["document_title"] == "Billing Handbook" and s["section"] == "Billing & Invoices"
        for s in sources
    )


@pytest.mark.asyncio
async def test_ingest_real_pdf_with_role_restriction(
    client: AsyncClient,
    seeded_users: dict[str, User],
    test_settings: Settings,
    fake_ai: FakeAIService,
):
    admin_headers = auth_headers_for(seeded_users["admin"], ["admin"], test_settings)
    user_headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)

    pdf_bytes = _build_minimal_pdf_bytes(
        [
            "Internal Escalation Runbook",
            "On-call incident hotline extension is 9911 for production outages.",
        ]
    )
    ingest_resp = await client.post(
        "/api/v1/documents/ingest",
        headers=admin_headers,
        data={"title": "Escalation Runbook", "access_scope": "admin"},
        files={"file": ("escalation_runbook.pdf", pdf_bytes, "application/pdf")},
    )
    assert ingest_resp.status_code == 200
    assert ingest_resp.json()["chunks_created"] >= 1

    # Regular user cannot retrieve admin-only PDF chunks
    user_chat = await client.post(
        "/api/v1/chat/messages",
        headers=user_headers,
        json={"message": "What is the on-call incident hotline extension?"},
    )
    assert user_chat.status_code == 200
    assert all(
        s["document_title"] != "Escalation Runbook" for s in user_chat.json()["sources"]
    )

    # Admin user retrieves the PDF chunk with page=1 citation
    admin_chat = await client.post(
        "/api/v1/chat/messages",
        headers=admin_headers,
        json={"message": "What is the on-call incident hotline extension?"},
    )
    assert admin_chat.status_code == 200
    assert any(
        s["document_title"] == "Escalation Runbook" and s["page"] == 1
        for s in admin_chat.json()["sources"]
    )
