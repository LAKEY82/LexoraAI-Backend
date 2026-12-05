
from io import BytesIO
from pathlib import Path
import zipfile


ALLOWED_EXTENSIONS = {".pdf", ".docx"}


def validate_document(filename: str, content: bytes) -> str:
    """
    Validate the uploaded document's extension and actual file format.

    Returns the detected document type.
    """

    extension = Path(filename).suffix.lower()

    # Check whether the extension is supported.
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError(
            "Only PDF and DOCX files are supported."
        )

    # Check whether the file contains data.
    if not content:
        raise ValueError("The uploaded file is empty.")

    # Validate PDF file signature.
    if extension == ".pdf":

        if not content.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF file.")

        return "application/pdf"

    # Validate DOCX file structure.
    if extension == ".docx":

        try:
            with zipfile.ZipFile(BytesIO(content)) as archive:

                files = archive.namelist()

                if (
                    "[Content_Types].xml" not in files
                    or "word/document.xml" not in files
                ):
                    raise ValueError("Invalid DOCX file.")

        except zipfile.BadZipFile:
            raise ValueError("Invalid DOCX file.")

        return (
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document"
        )
