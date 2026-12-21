"""The public contact form of the marketing site."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db
from ..errors import problem_responses
from ..rate_limit import contact_limit, limiter

router = APIRouter(tags=["contact"])

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Company = Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=4000)]


class ContactRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "name": "Ada Example",
                    "email": "ada@example.com",
                    "company": "Example Marketplace",
                    "message": "We would like to see the platform on our own data.",
                    "website": "",
                }
            ]
        },
    )
    name: Name
    email: EmailStr
    company: Company | None = None
    message: Message
    website: str = Field(
        default="",
        max_length=200,
        description="Honeypot. Real users leave it empty; a filled value is discarded silently.",
    )


class ContactReceipt(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"status": "received"}]})
    status: str = "received"


@router.post(
    "/public/contact",
    response_model=ContactReceipt,
    status_code=201,
    summary="Send a contact request",
    responses=problem_responses(422, 429),
)
@limiter.limit(contact_limit)
async def send_contact_request(
    request: Request, body: ContactRequest, session: AsyncSession = Depends(get_db)
) -> ContactReceipt:
    """Unauthenticated and rate limited per address. A request whose honeypot field is filled
    gets the same answer as a real one and is not stored, so a bot learns nothing."""
    if not body.website:
        await session.execute(
            text(
                "INSERT INTO app.contact_requests (name, email, company, message) "
                "VALUES (:name, :email, :company, :message)"
            ),
            {
                "name": body.name,
                "email": str(body.email).lower(),
                "company": body.company or None,
                "message": body.message,
            },
        )
        await session.commit()
    return ContactReceipt()
