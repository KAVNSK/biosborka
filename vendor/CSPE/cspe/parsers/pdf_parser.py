
from pathlib import Path
from hashlib import sha256

import pymupdf as fitz

from cspe.models import ExtractedRecord


class PDFParser:

    def __init__(self, output_dir, dpi=300):

        self.output_dir = Path(output_dir)
        self.dpi = dpi

        self.output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

    def parse(self, file_path):

        file_path = Path(file_path)

        records = []

        # Уникальный идентификатор исходного файла
        file_id = sha256(
            str(file_path.resolve()).encode()
        ).hexdigest()[:12]

        document_dir = (
            self.output_dir /
            f"{file_path.stem}_{file_id}"
        )

        document_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        with fitz.open(str(file_path)) as doc:

            print(
                f"\nОбработка: {file_path.name}"
            )

            print("Количество страниц:", len(doc))

            for page_index, page in enumerate(doc):

                page_number = page_index + 1

                # 1. Извлекаем текст
                text = page.get_text("text").strip()

                if text:

                    records.append(
                        ExtractedRecord(
                            source_file=str(file_path),
                            source_format="pdf",
                            content_type="text",
                            source_location=(
                                f"page_{page_number}"
                            ),
                            content=text,
                            metadata={
                                "page": page_number
                            }
                        )
                    )

                # 2. Рендерим страницу
                pix = page.get_pixmap(
                    dpi=self.dpi,
                    colorspace=fitz.csRGB,
                    alpha=False
                )

                image_path = (
                    document_dir /
                    f"page_{page_number:04d}.png"
                )

                pix.save(str(image_path))

                records.append(
                    ExtractedRecord(
                        source_file=str(file_path),
                        source_format="pdf",
                        content_type="page_image",
                        source_location=(
                            f"page_{page_number}"
                        ),
                        image_path=str(image_path),
                        metadata={
                            "page": page_number,
                            "width": pix.width,
                            "height": pix.height,
                            "dpi": self.dpi,
                            "has_text": bool(text)
                        }
                    )
                )

        return records
