from pathlib import Path

import fitz
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from pypdf import PdfReader
from docx import Document

from app.services.file_search import search_documents
from app.services.document_qa import answer_from_document
from app.services.folder_access import (
    add_folder, remove_folder, search_index, is_authorized_file,
    get_monitor_status, pause_monitoring, resume_monitoring, rescan_all,
)

router = APIRouter(prefix="/files", tags=["Local Files"])

MAX_PDF_SIZE = 25 * 1024 * 1024
MAX_PDF_PAGES = 30
MAX_EXTRACTED_CHARS = 40000


class FileSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=10, ge=1, le=15)


class PDFReadRequest(BaseModel):
    path: str
    approved: bool = False


class DocumentQuestionRequest(BaseModel):
    path: str
    question: str = Field(min_length=1, max_length=2000)
    approved: bool = False


def _build_document_result(name: str, total_pages: int, page_texts: list[str]):
    extracted = []
    total_chars = 0

    for index, page_text in enumerate(page_texts[:MAX_PDF_PAGES]):
        remaining = MAX_EXTRACTED_CHARS - total_chars
        if remaining <= 0:
            break

        page_text = (page_text or "")[:remaining]
        extracted.append(f"\\n--- Page {index + 1} ---\\n{page_text}")
        total_chars += len(page_text)

    return {
        "name": name,
        "pages": total_pages,
        "pages_read": min(total_pages, MAX_PDF_PAGES),
        "text": "\\n".join(extracted),
        "truncated": (
            total_pages > MAX_PDF_PAGES
            or total_chars >= MAX_EXTRACTED_CHARS
        ),
    }


def _extract_with_pypdf(pdf_path: Path):
    reader = PdfReader(str(pdf_path), strict=False)

    if reader.is_encrypted:
        raise HTTPException(
            status_code=400,
            detail="Password-protected PDFs are not supported.",
        )

    total_pages = len(reader.pages)
    if total_pages == 0:
        raise HTTPException(
            status_code=400,
            detail="This PDF has no readable pages.",
        )

    page_texts = []
    for page in reader.pages[:MAX_PDF_PAGES]:
        page_texts.append(page.extract_text() or "")

    return _build_document_result(pdf_path.name, total_pages, page_texts)


def _extract_with_pymupdf(pdf_path: Path):
    with fitz.open(str(pdf_path)) as document:
        if document.needs_pass:
            raise HTTPException(
                status_code=400,
                detail="Password-protected PDFs are not supported.",
            )

        total_pages = document.page_count
        if total_pages == 0:
            raise HTTPException(
                status_code=400,
                detail="This PDF has no readable pages.",
            )

        page_texts = [
            page.get_text("text") or ""
            for page in document.pages(0, min(total_pages, MAX_PDF_PAGES))
        ]

    return _build_document_result(pdf_path.name, total_pages, page_texts)


def extract_pdf(path: str, approved: bool):
    if not approved:
        raise HTTPException(
            status_code=403,
            detail="User approval is required.",
        )

    try:
        requested_path = Path(path)

        if requested_path.is_symlink():
            raise HTTPException(
                status_code=403,
                detail="Symbolic links are not permitted.",
            )

        resolved = requested_path.resolve(strict=True)

        if not is_authorized_file(str(resolved)):
            raise HTTPException(
                status_code=403,
                detail="This file is outside Spectre's authorized folders.",
            )

        if not resolved.is_file() or resolved.suffix.lower() != ".pdf":
            raise HTTPException(
                status_code=400,
                detail="A valid PDF is required.",
            )

        if resolved.stat().st_size > MAX_PDF_SIZE:
            raise HTTPException(
                status_code=413,
                detail="PDF exceeds the 25 MB limit.",
            )

        # Keep pypdf as the primary extractor. If it cannot parse the PDF's
        # text stream, retry locally with PyMuPDF.
        try:
            return _extract_with_pypdf(resolved)
        except HTTPException:
            raise
        except Exception as pypdf_error:
            print(
                "pypdf extraction failed; trying PyMuPDF fallback:",
                str(pypdf_error),
            )

        try:
            return _extract_with_pymupdf(resolved)
        except HTTPException:
            raise
        except Exception as pymupdf_error:
            print("PyMuPDF extraction error:", str(pymupdf_error))
            raise HTTPException(
                status_code=422,
                detail=(
                    "This PDF could not be read by either local PDF "
                    "extractor. It may be damaged or use unsupported formatting."
                ),
            )

    except HTTPException:
        raise

    except FileNotFoundError:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    except Exception as error:
        print("PDF extraction error:", str(error))
        raise HTTPException(
            status_code=500,
            detail="Could not read this PDF.",
        )


def extract_document(path: str, approved: bool):
    if not approved:
        raise HTTPException(status_code=403, detail="User approval is required.")
    try:
        requested = Path(path)
        if requested.is_symlink():
            raise HTTPException(status_code=403, detail="Symbolic links are not permitted.")
        resolved = requested.resolve(strict=True)
        if not is_authorized_file(str(resolved)):
            raise HTTPException(status_code=403, detail="This file is outside Spectre's authorized folders.")
        if not resolved.is_file():
            raise HTTPException(status_code=400, detail="A valid document is required.")
        if resolved.stat().st_size > MAX_PDF_SIZE:
            raise HTTPException(status_code=413, detail="Document exceeds the 25 MB limit.")
        extension = resolved.suffix.lower()
        if extension == ".pdf":
            return extract_pdf(str(resolved), approved=True)
        if extension == ".txt":
            text = resolved.read_text(encoding="utf-8", errors="replace")[:MAX_EXTRACTED_CHARS]
        elif extension == ".docx":
            document = Document(str(resolved))
            text = "\n".join(p.text for p in document.paragraphs)[:MAX_EXTRACTED_CHARS]
        else:
            raise HTTPException(status_code=400, detail="Only PDF, TXT and DOCX files are supported.")
        return {
            "name": resolved.name,
            "pages": 1,
            "pages_read": 1,
            "text": text,
            "truncated": len(text) >= MAX_EXTRACTED_CHARS,
        }
    except HTTPException:
        raise
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Document not found.")
    except Exception as error:
        print("Document extraction error:", str(error))
        raise HTTPException(status_code=422, detail="This document could not be read locally.")


@router.post("/search")
def search_local_files(request: FileSearchRequest):
    try:
        results = search_index(request.query, request.limit)

        return {
            "success": True,
            "query": request.query,
            "count": len(results),
            "files": results,
        }

    except Exception as error:
        print("File search error:", str(error))
        raise HTTPException(
            status_code=500,
            detail="Local file search failed.",
        )


@router.post("/read")
def read_local_pdf(request: PDFReadRequest):
    document = extract_document(
        request.path,
        request.approved,
    )

    return {
        "success": True,
        **document,
    }


@router.post("/ask")
def ask_about_document(request: DocumentQuestionRequest):
    document = extract_document(
        request.path,
        request.approved,
    )

    answer = answer_from_document(
        question=request.question,
        document_text=document["text"],
        filename=document["name"],
    )

    return {
        "success": True,
        "document": document["name"],
        "question": request.question,
        "answer": answer,
        "pages_read": document["pages_read"],
        "truncated": document["truncated"],
    }


class FolderRequest(BaseModel):
    path: str = Field(min_length=1, max_length=2048)


@router.get("/folders")
def get_authorized_folders():
    return {"success": True, **get_monitor_status()}


@router.post("/folders")
def authorize_folder(request: FolderRequest):
    try:
        result = add_folder(request.path)
        return {"success": True, **result, **get_monitor_status()}
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Folder does not exist.")
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))


@router.post("/folders/remove")
def revoke_folder(request: FolderRequest):
    result = remove_folder(request.path)
    return {"success": True, **result, **get_monitor_status()}


@router.post("/folders/pause")
def pause_folder_monitoring():
    return {"success": True, **pause_monitoring()}


@router.post("/folders/resume")
def resume_folder_monitoring():
    return {"success": True, **resume_monitoring()}


@router.post("/folders/rescan")
def rescan_authorized_folders():
    return {"success": True, "indexed_count": rescan_all(), **get_monitor_status()}
