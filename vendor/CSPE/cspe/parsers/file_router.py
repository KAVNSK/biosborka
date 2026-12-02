
from pathlib import Path


class FileRouter:

    # Реестр поддерживаемых расширений
    FORMAT_MAP = {

        # Документы
        ".pdf": "pdf",
        ".docx": "word",
        ".pptx": "presentation",

        # Табличные данные
        ".xlsx": "excel",
        ".csv": "csv",
        ".tsv": "tsv",

        # Изображения
        ".png": "image",
        ".jpg": "image",
        ".jpeg": "image",
        ".tiff": "image",
        ".tif": "image",
        ".bmp": "image",
        ".webp": "image",

        # Химические форматы
        ".sdf": "sdf",
        ".mol": "mol",
        ".mol2": "mol2",
        ".smi": "smiles",
        ".smiles": "smiles",
        ".inchi": "inchi",

        # Текстовые данные
        ".txt": "text",
        ".json": "json",

        # Архивы
        ".zip": "archive"
    }

    @classmethod
    def detect_format(cls, file_path):

        path = Path(file_path)

        extension = path.suffix.lower()

        return cls.FORMAT_MAP.get(
            extension,
            "unsupported"
        )

    @classmethod
    def scan_directory(cls, directory):

        directory = Path(directory)

        if not directory.is_dir():

            raise NotADirectoryError(directory)

        records = []

        for path in sorted(directory.rglob("*")):

            if not path.is_file():
                continue

            file_type = cls.detect_format(path)

            records.append({

                "file_name": path.name,

                "file_path": str(path),

                "relative_path": str(
                    path.relative_to(directory)
                ),

                "extension": path.suffix.lower(),

                "file_type": file_type,

                "size_bytes": path.stat().st_size,

                "supported": (
                    file_type != "unsupported"
                )

            })

        return records
