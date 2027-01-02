"""
Statement upload endpoint.
Parses the uploaded file in-process and ingests directly — bypassing the Redis
queue. This is intentional for v1 (interactive upload via browser); the parser
worker + queue path is for automated/background ingestion.
"""

import logging
import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, UploadFile

from api.core.deps import DB, PersonID
from api.repos.holdings import get_holding
from api.schemas.transactions import UploadResult
from api.services import statement_vault as vault
from api.services.statement_ingest import ingest_statement_file

logger = logging.getLogger(__name__)
MAX_UPLOAD_BYTES = 20 * 1024 * 1024   # 20 MB
ALLOWED_EXTENSIONS = {".pdf", ".csv", ".xlsx", ".txt"}


def _bank_key_for_holding(holding) -> str:
    """Map a holding's institution to the bank key the password generator uses."""
    inst = (holding.institution or "").lower()
    for key in ("sbi card", "sbi", "hdfc", "icici", "axis", "kotak", "idbi", "federal", "uco", "yes"):
        if key in inst:
            return key
    return "unknown"


def _is_encrypted(path: Path) -> bool:
    """True if the PDF needs a password (used to give a clearer error than
    'no parser matched' for a locked file)."""
    try:
        import pypdf
        return pypdf.PdfReader(str(path)).is_encrypted
    except Exception:
        return False


async def _password_candidates(db, person_id, holding, typed: str | None) -> list[str | None]:
    """Ordered passwords to try for an encrypted PDF on the manual-upload path.

    A typed password always wins. Otherwise derive from vault DOB + the card's
    last4 in holding metadata — this is what makes a protected statement open
    without the user re-entering a password. Returns [None] for the common
    unencrypted case (try no password first).
    """
    from api.models.persons import Person
    from api.repos.statement_secrets import get_dob, get_override
    from api.services.statement_password import candidate_passwords, holding_password_extras

    meta = holding.metadata_ or {}
    last4 = str(meta.get("last4") or "").strip()
    if not last4:
        account_number = str(meta.get("account_number") or "").strip()
        last4 = account_number[-4:] if len(account_number) >= 4 else ""
    last4 = last4 or None
    dob = await get_dob(db, person_id)
    override = await get_override(db, person_id, holding.id)
    person = await db.get(Person, person_id)
    person_name = person.name if person else ""
    bank = _bank_key_for_holding(holding)

    ordered: list[str | None] = []
    seen: set[str] = set()

    def add(pw: str | None) -> None:
        if pw and pw not in seen:
            seen.add(pw)
            ordered.append(pw)

    add(typed)
    for pw in candidate_passwords(
        bank=bank,
        person_name=person_name,
        dob=dob,
        last4=last4,
        override=override,
        extras=holding_password_extras(bank, meta),
    ):
        add(pw)

    # Longest-filename-digit fallback last — only if nothing else was derivable.
    if not ordered:
        ordered.append(None)
    return ordered


router = APIRouter()


@router.post("/upload", response_model=UploadResult)
async def upload_statement(
    file: UploadFile,
    holding_id: UUID,
    db: DB,
    person_id: PersonID,
    password: str | None = Form(default=None),
    use_ai: bool = Form(default=False),
):
    holding = await get_holding(db, holding_id, person_id)
    if holding is None:
        raise HTTPException(status_code=404, detail="Holding not found")

    # Validate extension
    suffix = Path(file.filename or "file").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail=f"File type '{suffix}' not supported. Allowed: {ALLOWED_EXTENSIONS}")

    # Read with size limit
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 20 MB)")

    doc, _created = await vault.store_statement_document(
        db,
        person_id,
        file.filename,
        content,
        source="upload",
        holding_id=holding.id,
        content_type=file.content_type,
    )

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        # Detect parser name for the response before delegating. Password-protected
        # PDFs are tried with a typed password first, then with passwords derived
        # from this person's vault DOB + the card's last4 — so an SBI Card / HDFC /
        # ICICI statement unlocks without the user re-typing anything.
        from api.services.parser_registry import find_parser

        candidates = await _password_candidates(
            db, person_id, holding, password or None
        ) if suffix == ".pdf" else [password or None]

        parser = None
        working_password: str | None = None
        for pw in candidates:
            parser = find_parser(tmp_path, password=pw, holding_type=holding.holding_type)
            if parser is not None:
                working_password = pw
                break

        if parser is None:
            other = find_parser(tmp_path, password=password or None)
            if other is not None and other.account_type and other.account_type != holding.holding_type:
                message = (
                    f"'{file.filename}' is a {other.account_type.replace('_', ' ')} statement, "
                    f"but you selected '{holding.nickname}' ({holding.holding_type.replace('_', ' ')})."
                )
                await vault.update_document_outcome(db, doc, status="failed", error=message[:500])
                raise HTTPException(status_code=422, detail=message)

            if use_ai and suffix == ".pdf":
                from api.services.categorization import LLMSkipped
                from api.services.statement_ai import ingest_statement_with_ai

                try:
                    inserted, skipped, _summary = await ingest_statement_with_ai(
                        db,
                        holding.id,
                        person_id,
                        file.filename or "statement.pdf",
                        tmp_path,
                        candidates,
                        source_ref=f"ai_pdf:{doc.id}",
                    )
                except LLMSkipped as exc:
                    await vault.update_document_outcome(
                        db, doc, status="unsupported", error=str(exc)[:500]
                    )
                    raise HTTPException(status_code=422, detail=str(exc))
                except ValueError as exc:
                    await vault.update_document_outcome(
                        db, doc, status="unsupported", error=str(exc)[:500]
                    )
                    raise HTTPException(status_code=422, detail=str(exc))
                await vault.update_document_outcome(
                    db,
                    doc,
                    status="needs_review",
                    parser_name="ai_extraction",
                    parser_label="AI extraction (review required)",
                    inserted=inserted,
                    skipped=skipped,
                    error=None,
                    holding_id=holding.id,
                )
                return UploadResult(
                    filename=file.filename or "",
                    parser="ai_extraction",
                    parser_label="AI extraction (review required)",
                    inserted=inserted,
                    skipped=skipped,
                    document_id=str(doc.id),
                    vault_status="needs_review",
                )

            encrypted = suffix == ".pdf" and _is_encrypted(tmp_path)
            if encrypted:
                bank_key = _bank_key_for_holding(holding)
                bank_hint = (
                    " IDBI Bank statements use your Customer ID as the password."
                    if bank_key == "idbi" else ""
                )
                message = (
                    f"'{file.filename}' is password-protected and couldn't be unlocked. "
                    "Set your date of birth in Settings (and make sure the account's "
                    "last-4 is correct), or type the password on the upload form."
                    + bank_hint
                )
                await vault.update_document_outcome(db, doc, status="failed", error=message[:500])
                raise HTTPException(status_code=422, detail=message)
            message = (
                f"No parser matched '{file.filename}'. Supported: Axis PDF/CSV, "
                "HDFC Savings TXT (Delimited or Text), Axis CC XLSX, HDFC CC CSV, "
                "SBI Card PDF (PULSE / Cashback), SBI/UCO/Kotak/IDBI savings PDF."
            )
            await vault.update_document_outcome(db, doc, status="unsupported", error=message[:500])
            raise HTTPException(status_code=422, detail=message)
        parser_name = type(parser).__name__
        parser_label = type(parser).display_label

        try:
            inserted, skipped = await ingest_statement_file(
                db, holding_id, person_id, tmp_path, password=working_password
            )
        except ValueError as e:
            await vault.update_document_outcome(db, doc, status="failed", error=str(e)[:500])
            raise HTTPException(status_code=422, detail=str(e))

        # Learn the working unlock password for IDBI (Customer ID is not
        # derivable) so future email statements unlock automatically.
        if working_password and _bank_key_for_holding(holding) == "idbi":
            try:
                from api.repos.statement_secrets import get_override, set_override
                existing = await get_override(db, person_id, holding.id)
                if existing.get("password") != working_password:
                    await set_override(db, person_id, holding.id, password=working_password)
                    await db.commit()
            except Exception:
                logger.exception("statements: could not persist IDBI statement password (non-fatal)")

        period: str | None = None
        try:
            summary = parser.statement_summary(tmp_path)
            if summary is not None:
                period = summary.statement_period or (
                    summary.due_date.isoformat() if summary.due_date else None
                )
        except Exception:
            period = None
        await vault.update_document_outcome(
            db,
            doc,
            status="parsed",
            parser_name=parser_name,
            parser_label=parser_label,
            inserted=inserted,
            skipped=skipped,
            statement_period=period,
            error=None,
            holding_id=holding.id,
        )
    finally:
        try:
            tmp_path.unlink()
        except Exception as e:
            logger.warning("Failed to delete temp file %s: %s", tmp_path, e)

    return UploadResult(
        filename=file.filename or "",
        parser=parser_name,
        parser_label=parser_label,
        inserted=inserted,
        skipped=skipped,
        document_id=str(doc.id),
        vault_status="parsed",
    )
