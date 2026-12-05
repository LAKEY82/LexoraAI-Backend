
from io import BytesIO

import fitz

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph


def extract_pdf_content(file_bytes: bytes) -> dict:
    """
    Extract text from a PDF while preserving page numbers.
    """

    pages = []

    with fitz.open(stream=file_bytes, filetype="pdf") as pdf:
        page_count = len(pdf)

        for page_index, page in enumerate(pdf):
            page_text = page.get_text("text").strip()

            pages.append({
                "source_location": f"page_{page_index + 1}",
                "page_number": page_index + 1,
                "text": page_text
            })

    full_text = "\n\n".join(
        page["text"] for page in pages if page["text"]
    )

    word_count = len(full_text.split())

    # A PDF with almost no extractable text may be scanned.
    needs_ocr = len(full_text.strip()) < 50

    return {
        "text": full_text,
        "blocks": pages,
        "page_count": page_count,
        "word_count": word_count,
        "needs_ocr": needs_ocr
    }


def extract_docx_content(file_bytes: bytes) -> dict:
    """
    Extract paragraphs and tables from a DOCX document,
    preserving their order and source locations.
    """

    document = Document(BytesIO(file_bytes))

    blocks = []

    paragraph_count = 0
    table_count = 0

    # Iterate through the original document body so that
    # paragraphs and tables retain their document order.
    for element in document.element.body.iterchildren():

        if element.tag.endswith("}p"):
            paragraph_count += 1

            paragraph = Paragraph(element, document)
            paragraph_text = paragraph.text.strip()

            if paragraph_text:
                blocks.append({
                    "source_location": f"paragraph_{paragraph_count}",
                    "text": paragraph_text
                })

        elif element.tag.endswith("}tbl"):
            table_count += 1

            table = Table(element, document)

            for row_index, row in enumerate(table.rows, start=1):
                cells = [
                    cell.text.strip()
                    for cell in row.cells
                ]

                row_text = " | ".join(
                    cell for cell in cells if cell
                )

                if row_text:
                    blocks.append({
                        "source_location": (
                            f"table_{table_count}_row_{row_index}"
                        ),
                        "text": row_text
                    })

    full_text = "\n\n".join(
        block["text"] for block in blocks
    )

    word_count = len(full_text.split())

    return {
        "text": full_text,
        "blocks": blocks,
        "page_count": None,
        "word_count": word_count,
        "needs_ocr": False
    }


def extract_document_content(
    file_bytes: bytes,
    content_type: str
) -> dict:
    """
    Select the appropriate extraction method.
    """

    if not file_bytes:
        raise ValueError("Uploaded document is empty.")

    if content_type == "application/pdf":
        result = extract_pdf_content(file_bytes)

    elif content_type == (
        "application/vnd.openxmlformats-officedocument."
        "wordprocessingml.document"
    ):
        result = extract_docx_content(file_bytes)

    else:
        raise ValueError("Unsupported document format.")

    return result
