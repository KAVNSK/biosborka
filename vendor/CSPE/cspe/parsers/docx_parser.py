
from pathlib import Path
from hashlib import sha256
from io import BytesIO

import json

from PIL import Image
from docx import Document

from cspe.models import ExtractedRecord


class DOCXParser:

    def __init__(self, output_dir):

        self.output_dir = Path(output_dir)

        self.output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

    def parse(self, file_path):

        file_path = Path(file_path)

        document = Document(str(file_path))

        records = []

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

        # 1. Извлечение текста
        for index, paragraph in enumerate(
            document.paragraphs,
            start=1
        ):

            text = paragraph.text.strip()

            if not text:
                continue

            records.append(
                ExtractedRecord(
                    source_file=str(file_path),
                    source_format="docx",
                    content_type="text",
                    source_location=f"paragraph_{index}",
                    content=text
                )
            )

        # 2. Извлечение таблиц
        for table_index, table in enumerate(
            document.tables,
            start=1
        ):

            rows = [
                [cell.text for cell in row.cells]
                for row in table.rows
            ]

            records.append(
                ExtractedRecord(
                    source_file=str(file_path),
                    source_format="docx",
                    content_type="table",
                    source_location=f"table_{table_index}",
                    content=json.dumps(
                        rows,
                        ensure_ascii=False
                    )
                )
            )

        # 3. Извлечение встроенных изображений
        image_index = 0

        for rel_id, rel in document.part.rels.items():

            if not rel.reltype.endswith("/image"):
                continue

            if rel.is_external:
                continue

            image_index += 1

            try:

                image_blob = rel.target_part.blob

                with Image.open(
                    BytesIO(image_blob)
                ) as image:

                    image = image.convert("RGB")

                    image_path = (
                        document_dir /
                        f"image_{image_index:04d}.png"
                    )

                    image.save(image_path)

                    records.append(
                        ExtractedRecord(
                            source_file=str(file_path),
                            source_format="docx",
                            content_type="image",
                            source_location=(
                                f"image_{image_index}"
                            ),
                            image_path=str(image_path),
                            metadata={
                                "relationship_id": rel_id,
                                "width": image.width,
                                "height": image.height
                            }
                        )
                    )

            except Exception as error:

                records.append(
                    ExtractedRecord(
                        source_file=str(file_path),
                        source_format="docx",
                        content_type="extraction_error",
                        source_location=(
                            f"image_{image_index}"
                        ),
                        metadata={
                            "error": str(error)
                        }
                    )
                )

        return records
