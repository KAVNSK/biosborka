
from pathlib import Path
from zipfile import ZipFile
from openpyxl import load_workbook


class ExcelInspector:

    # ======================================
    # Анализ произвольного XLSX-файла
    # ======================================

    def inspect(self, file_path):

        file_path = Path(file_path)

        if not file_path.exists():
            raise FileNotFoundError(file_path)

        report = {

            "source_file": str(file_path),

            "file_name": file_path.name,

            "sheets": [],

            "total_images": 0,

            "total_media_files": 0,

            "total_embedded_objects": 0

        }

        # Анализ листов и изображений

        workbook = load_workbook(
            file_path,
            read_only=False,
            data_only=True
        )

        try:

            for sheet in workbook.worksheets:

                images = getattr(
                    sheet,
                    "_images",
                    []
                )

                image_records = []

                for index, image in enumerate(
                    images,
                    start=1
                ):

                    anchor = getattr(
                        image.anchor,
                        "_from",
                        None
                    )

                    image_records.append({

                        "image_number": index,

                        "excel_row": (
                            anchor.row + 1
                            if anchor is not None
                            else None
                        ),

                        "excel_column": (
                            anchor.col + 1
                            if anchor is not None
                            else None
                        ),

                        "width": image.width,

                        "height": image.height,

                        "format": image.format

                    })

                sheet_report = {

                    "sheet_name": sheet.title,

                    "max_row": sheet.max_row,

                    "max_column": sheet.max_column,

                    "image_count": len(images),

                    "has_images": bool(images),

                    "images": image_records

                }

                report["sheets"].append(
                    sheet_report
                )

                report["total_images"] += len(images)

        finally:

            workbook.close()

        # Анализ внутренней структуры XLSX

        with ZipFile(file_path) as archive:

            archive_files = archive.namelist()

            media_files = [

                name for name in archive_files

                if name.startswith("xl/media/")

                and not name.endswith("/")

            ]

            embedded_objects = [

                name for name in archive_files

                if name.startswith("xl/embeddings/")

                and not name.endswith("/")

            ]

            report["media_files"] = media_files

            report["embedded_objects"] = embedded_objects

            report["total_media_files"] = len(
                media_files
            )

            report["total_embedded_objects"] = len(
                embedded_objects
            )

        report["has_images"] = (

            report["total_images"] > 0

            or report["total_media_files"] > 0

        )

        report["has_embedded_objects"] = (

            report["total_embedded_objects"] > 0

        )

        return report
