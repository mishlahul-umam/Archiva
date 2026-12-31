from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, status, BackgroundTasks, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import or_
from typing import List, Optional
import os
import re
import asyncio
import io
from contextlib import suppress
from uuid import uuid4

# OCR Imports
import pytesseract
from PIL import Image
import pymupdf  # Import PyMuPDF

# Backport for Python < 3.9
try:
    from typing import Annotated
except ImportError:
    from typing_extensions import Annotated

from auth import check_positive_integer
from database import get_db, AsyncSessionLocal
from models import Document, User, DocumentStatus, UserRole
from schemas_doc_group import DocumentResponse
from routers.auth import get_current_user
from services.ai_service import extract_metadata
from services.audit_service import log_action
from services.ocr_service import image_to_text

router = APIRouter(tags=["Documents"])

UPLOAD_DIR = "uploads"
MAX_UPLOAD_MB = check_positive_integer("MAX_UPLOAD_MB", os.getenv("MAX_UPLOAD_MB"), default=100)
MB = 1024 * 1024  # The same as "m" in frontend/nginx.conf

# Helper to check if Tesseract is available
def is_tesseract_installed():
    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False

# Scanned PDF pages are rendered at 300 DPI (PDF units are 1/72 inch). Only pages larger than A3
# get less: a phone photo saved as PDF with 1 pixel = 1 point would need gigabytes of memory.
PDF_OCR_ZOOM = 300 / 72
PDF_OCR_MAX_PIXELS = 25_000_000

def render_page_for_ocr(page):
    zoom = min(PDF_OCR_ZOOM, (PDF_OCR_MAX_PIXELS / page.rect.get_area()) ** 0.5)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
    return Image.frombytes("L", (pix.width, pix.height), pix.samples)

async def process_ocr(document_id: int, file_path: str):
    extracted_text = ""
    has_real_text = False  # Stays False for placeholder messages: they are stored, not analyzed
    error_message = None

    try:
        # Determine file type
        file_ext = os.path.splitext(file_path)[1].lower()
        
        if file_ext == ".pdf":
            # Use PyMuPDF for text extraction from PDFs
            try:
                # Open the PDF file
                doc = pymupdf.open(file_path)
                text = ""
                for page in doc:
                    text += page.get_text() + "\n"
                
                extracted_text = text.strip()
                has_real_text = bool(extracted_text)
                
                # If no text found, try OCR on images within PDF if Tesseract is available
                if not extracted_text:
                    if is_tesseract_installed():
                         # Clean text, don't add "Info" prefix
                         for page in doc:
                            img = render_page_for_ocr(page)
                            # Offload blocking IO to thread
                            loop = asyncio.get_event_loop()
                            page_text = await loop.run_in_executor(None, image_to_text, img)
                            extracted_text += f"{page_text}\n"
                         extracted_text = extracted_text.strip()
                         has_real_text = bool(extracted_text)
                    else:
                        extracted_text = "[OCR Info] No text layer found in PDF. Scanned PDF OCR requires Tesseract."
                
                doc.close()

            except Exception as e:
                error_message = f"PDF processing failed: {str(e)}"

        elif file_ext in [".jpg", ".jpeg", ".png", ".bmp", ".tiff"]:
            # Use Tesseract for Images
            if is_tesseract_installed():
                try:
                    # Offload blocking IO to thread
                    loop = asyncio.get_event_loop()
                    extracted_text = await loop.run_in_executor(None, lambda: image_to_text(Image.open(file_path)))
                    has_real_text = bool(extracted_text)
                except Exception as e:
                     error_message = f"Image OCR failed: {str(e)}"
            else:
                 extracted_text = "[OCR Warning] Tesseract-OCR is not installed or not in PATH. Please install it to enable image OCR."
        
        else:
            extracted_text = f"File type {file_ext} not supported for automatic text extraction."

    except Exception as e:
        error_message = f"General processing error: {str(e)}"

    # Update Database with OCR content and AI Metadata
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Document).where(Document.id == document_id))
        document = result.scalars().first()
        if document:
            if error_message:
                document.ocr_content = f"[Error] {error_message}"
            else:
                document.ocr_content = extracted_text if extracted_text else "[OCR Info] No text could be extracted."
                
                # AI Metadata Extraction
                if has_real_text:
                    try:
                        ai_data = await extract_metadata(extracted_text)
                        document.ai_metadata = ai_data
                    except Exception as e:
                        print(f"AI Extraction failed: {e}")
            
            await session.commit()
            print(f"OCR & AI processed for document {document_id}")

MAX_FILENAME_LENGTH = 150

def split_extension(filename: str) -> tuple:
    """Like os.path.splitext, but only a short suffix of letters and digits counts as an extension."""
    stem, extension = os.path.splitext(filename)
    return (stem, extension) if re.fullmatch(r"\.[a-z0-9]{1,10}", extension.lower()) else (filename, "")

def sanitize_filename(filename: Optional[str]) -> str:
    """Return the name to show, search and download. A client can send any text, or no name (None)."""
    filename = re.split(r"[/\\]", filename or "")[-1]
    filename = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", filename).strip()  # Control characters
    if not filename.strip("."):
        return "file"
    stem, extension = split_extension(filename)
    return stem[:MAX_FILENAME_LENGTH - len(extension)] + extension

async def save_upload(file: UploadFile, file_path: str) -> int:
    """Write the upload to file_path and return its size. If it is refused, the caller removes the file."""
    size = 0
    with open(file_path, "wb") as buffer:
        while chunk := await file.read(MB):
            size += len(chunk)
            if size > MAX_UPLOAD_MB * MB:
                raise HTTPException(status_code=413, detail=f"File is too large (limit {MAX_UPLOAD_MB} MB)")
            buffer.write(chunk)
    if size == 0:
        raise HTTPException(status_code=400, detail="File is empty")
    return size

@router.post("/documents", response_model=DocumentResponse)
async def upload_document(
    title: str = Form(...),
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # RBAC Check: Only SuperAdmin, Admin, and DocumentManager can upload
    if current_user.role not in [UserRole.SUPERADMIN, UserRole.ADMIN, UserRole.DOCUMENT_MANAGER]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to upload documents"
        )

    # Ensure upload dir exists
    if not os.path.exists(UPLOAD_DIR):
        os.makedirs(UPLOAD_DIR)

    # Save file. The path is random: names are chosen by the client, and are not unique.
    filename = sanitize_filename(file.filename)
    file_path = os.path.join(UPLOAD_DIR, uuid4().hex + split_extension(filename)[1].lower())

    try:
        file_size = await save_upload(file, file_path)

        new_doc = Document(
            title=title,
            filename=filename,
            file_path=file_path,
            file_type=file.content_type or "unknown",
            file_size=file_size,
            owner_id=current_user.id,
            status=DocumentStatus.DRAFT
        )

        db.add(new_doc)
        await log_action(db, current_user.id, "UPLOAD", f"Uploaded document: {filename}")
        await db.commit()
    except BaseException:  # Not only Exception: a cancelled request must not leave a file either
        with suppress(FileNotFoundError):  # When open() failed, there is no file
            os.remove(file_path)
        raise

    # Outside the try: the document exists now, so it must keep its file whatever happens next
    await db.refresh(new_doc)
    
    # Trigger Background OCR
    background_tasks.add_task(process_ocr, new_doc.id, file_path)
    
    return new_doc

@router.get("/documents", response_model=List[DocumentResponse])
async def list_documents(
    skip: int = 0,
    limit: int = 100,
    search: Optional[str] = Query(None, min_length=3), # Add search query param
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # All roles can list documents (Viewer and above)
    query = select(Document).order_by(Document.created_at.desc())
    
    if search:
        search_filter = f"%{search}%"
        # Search in title, filename, and ocr_content
        query = query.where(
            or_(
                Document.title.ilike(search_filter),
                Document.filename.ilike(search_filter),
                Document.ocr_content.ilike(search_filter)
            )
        )
    
    query = query.offset(skip).limit(limit)
    
    result = await db.execute(query)
    documents = result.scalars().all()
    return documents

@router.get("/documents/{doc_id}", response_model=DocumentResponse)
async def get_document(
    doc_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Document).where(Document.id == doc_id))
    document = result.scalars().first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    return document

@router.get("/documents/{doc_id}/download")
async def download_document(
    doc_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # All roles can download/view
    result = await db.execute(select(Document).where(Document.id == doc_id))
    document = result.scalars().first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    
    if not os.path.exists(document.file_path):
        raise HTTPException(status_code=404, detail="File not found on server")
        
    await log_action(db, current_user.id, "DOWNLOAD", f"Downloaded document: {document.filename}")
    await db.commit() # Commit log

    return FileResponse(document.file_path, filename=document.filename)

@router.get("/documents/{doc_id}/ocr")
async def get_document_ocr(
    doc_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    # All roles can view OCR
    result = await db.execute(select(Document).where(Document.id == doc_id))
    document = result.scalars().first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
        
    return {"text": document.ocr_content, "ai_metadata": document.ai_metadata}

@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    doc_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Document).where(Document.id == doc_id))
    document = result.scalars().first()
    
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
        
    # RBAC Check for Deletion
    # SuperAdmin and Admin can delete ANY document
    # DocumentManager can only delete their OWN documents
    # Others cannot delete
    
    can_delete = False
    if current_user.role in [UserRole.SUPERADMIN, UserRole.ADMIN]:
        can_delete = True
    elif current_user.role == UserRole.DOCUMENT_MANAGER:
        if document.owner_id == current_user.id:
            can_delete = True
    
    if not can_delete:
        raise HTTPException(status_code=403, detail="Not authorized to delete this document")

    # The row first: if the commit fails, the document must still have its file
    file_path = document.file_path
    await db.delete(document)
    await log_action(db, current_user.id, "DELETE", f"Deleted document: {document.filename}")
    await db.commit()

    # The document is gone now, so a file that cannot be removed does not fail the request
    try:
        os.remove(file_path)
    except FileNotFoundError:
        pass
    except OSError as e:
        print(f"Error deleting file: {e}")
    return None
