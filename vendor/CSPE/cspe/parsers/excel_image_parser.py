
from pathlib import Path
from io import BytesIO
from hashlib import sha256

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from PIL import Image, ImageOps

from cspe.models import ExtractedRecord
from cspe.parsers.header_resolver import HeaderResolver


class ExcelImageParser:

    def __init__(self, output_dir):

        self.output_dir = Path(output_dir)

        self.output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        self.header_resolver = HeaderResolver()

    # ======================================
    # Нормализация изображения
    # ======================================

    @staticmethod
    def normalize_image(image_bytes):

        with Image.open(
            BytesIO(image_bytes)
        ) as source:

            image = ImageOps.exif_transpose(source)

            image = image.convert("RGBA")

            background = Image.new(
                "RGBA",
                image.size,
                "white"
            )

            background.alpha_composite(image)

            return background.convert("RGB")

    # ======================================
    # Обработка произвольного Excel-файла
    # ======================================

    def parse(self, file_path):

        file_path = Path(file_path)

        file_id = sha256(
            str(file_path.resolve()).encode()
        ).hexdigest()[:12]

        document_dir = self.output_dir / file_id

        document_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        records = []

        workbook = load_workbook(
            file_path,
            data_only=True
        )

        try:

            # Обрабатываем все листы Excel

            for sheet_number, sheet in enumerate(
                workbook.worksheets,
                start=1
            ):

                # Автоматически определяем заголовки

                header = self.header_resolver.resolve(
                    sheet
                )

                fields = header["fields"]

                header_row = header["header_row"]

                compound_columns = fields.get(
                    "compound_id", []
                )

                structure_columns = fields.get(
                    "chemical_structure", []
                )

                images = getattr(
                    sheet, "_images", []
                )

                sheet_dir = (
                    document_dir /
                    f"sheet_{sheet_number:03d}"
                )

                sheet_dir.mkdir(
                    parents=True,
                    exist_ok=True
                )

                # Извлекаем все изображения листа

                for index, image in enumerate(
                    images,
                    start=1
                ):

                    excel_row = None

                    excel_column = None

                    original_compound_id = None

                    source_location = (
                        f"sheet:{sheet.title}"
                        f"/image:{index}"
                    )

                    try:

                        # Определяем положение изображения

                        anchor = getattr(
                            image.anchor,
                            "_from",
                            None
                        )

                        if anchor is not None:

                            excel_row = anchor.row + 1

                            excel_column = anchor.col + 1

                            cell_address = (
                                get_column_letter(
                                    excel_column
                                )
                                + str(excel_row)
                            )

                            source_location = (
                                f"sheet:{sheet.title}"
                                f"/cell:{cell_address}"
                                f"/image:{index}"
                            )

                        # Определяем, находится ли изображение
                        # в столбце химических структур

                        structure_candidate = (
                            header_row is not None
                            and excel_row is not None
                            and excel_row > header_row
                            and excel_column
                            in structure_columns
                        )

                        # Сохраняем исходный ID соединения
                        # при однозначном соответствии

                        if (
                            structure_candidate
                            and len(compound_columns) == 1
                        ):

                            compound_value = sheet.cell(
                                row=excel_row,
                                column=compound_columns[0]
                            ).value

                            if compound_value is not None:

                                original_compound_id = str(
                                    compound_value
                                )

                        # Извлекаем изображение

                        image_bytes = image._data()

                        pil_image = self.normalize_image(
                            image_bytes
                        )

                        output_path = (
                            sheet_dir /
                            f"image_{index:04d}.png"
                        )

                        pil_image.save(output_path)

                        # Создаём унифицированную запись CSPE

                        records.append(

                            ExtractedRecord(

                                source_file=str(file_path),

                                source_format="excel",

                                content_type="image",

                                source_location=source_location,

                                image_path=str(output_path),

                                original_compound_id=(
                                    original_compound_id
                                ),

                                metadata={

                                    "sheet_name":
                                        sheet.title,

                                    "image_number":
                                        index,

                                    "excel_row":
                                        excel_row,

                                    "excel_column":
                                        excel_column,

                                    "header_row":
                                        header_row,

                                    "width":
                                        pil_image.width,

                                    "height":
                                        pil_image.height,

                                    "original_format":
                                        image.format,

                                    "structure_candidate":
                                        structure_candidate,

                                    "header_status":
                                        header["status"]

                                }

                            )

                        )

                    except Exception as error:

                        records.append(

                            ExtractedRecord(

                                source_file=str(file_path),

                                source_format="excel",

                                content_type="extraction_error",

                                source_location=source_location,

                                metadata={

                                    "error": str(error),

                                    "sheet_name": sheet.title,

                                    "image_number": index

                                }

                            )

                        )

        finally:

            workbook.close()

        return records
