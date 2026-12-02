
from pathlib import Path
from hashlib import sha256

import pymupdf as fitz

from cspe.models import ExtractedRecord
from cspe.parsers.docx_parser import DOCXParser


class LimitedExtractionEngine:

    def __init__(
        self,
        output_dir,
        dpi=300,
        batch_size=3
    ):

        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        self.dpi = dpi
        self.batch_size = batch_size

    # ======================================
    # Последовательная обработка PDF
    # ======================================

    def iter_pdf(
        self,
        file_path,
        start_page=1,
        end_page=None
    ):

        file_path = Path(file_path)

        file_id = sha256(
            str(file_path.resolve()).encode()
        ).hexdigest()[:12]

        document_dir = self.output_dir / file_id

        document_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        batch = []

        with fitz.open(str(file_path)) as document:

            total_pages = len(document)

            last_page = min(
                end_page or total_pages,
                total_pages
            )

            for page_number in range(
                max(1, start_page),
                last_page + 1
            ):

                page = document[page_number - 1]

                pixmap = page.get_pixmap(
                    dpi=self.dpi,
                    colorspace=fitz.csRGB,
                    alpha=False
                )

                image_path = (
                    document_dir /
                    f"page_{page_number:04d}.png"
                )

                pixmap.save(str(image_path))

                record = ExtractedRecord(

                    source_file=str(file_path),

                    source_format="pdf",

                    content_type="page_image",

                    source_location=f"page_{page_number}",

                    image_path=str(image_path),

                    metadata={
                        "page_number": page_number,
                        "total_pages": total_pages,
                        "dpi": self.dpi,
                        "width": pixmap.width,
                        "height": pixmap.height
                    }
                )

                batch.append(record)

                if len(batch) >= self.batch_size:

                    yield batch

                    batch = []

            if batch:
                yield batch

    # ======================================
    # Последовательная выдача изображений DOCX
    # ======================================

    def iter_docx(self, file_path):

        parser = DOCXParser(
            output_dir=self.output_dir / "docx"
        )

        records = parser.parse(file_path)

        images = [
            record
            for record in records
            if record.content_type == "image"
            and record.image_path
        ]

        for start in range(
            0,
            len(images),
            self.batch_size
        ):

            yield images[
                start:start + self.batch_size
            ]

    # ======================================
    # Универсальный интерфейс
    # ======================================

    def iter_images(
        self,
        file_path,
        start_page=1,
        end_page=None
    ):

        extension = Path(file_path).suffix.lower()

        if extension == ".pdf":

            yield from self.iter_pdf(
                file_path,
                start_page=start_page,
                end_page=end_page
            )

        elif extension == ".docx":

            yield from self.iter_docx(file_path)

        else:

            raise ValueError(
                f"Unsupported format: {extension}"
            )
