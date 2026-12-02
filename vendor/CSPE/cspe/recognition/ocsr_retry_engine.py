
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps

from cspe.models import ExtractedRecord


class OCSRRetryEngine:

    def __init__(
        self,
        output_dir,
        scale_factor=2,
        padding=30
    ):

        self.output_dir = Path(output_dir)

        self.output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        self.scale_factor = scale_factor

        self.padding = padding

        self.last_report = []

    # ======================================
    # Нормализация изображения
    # ======================================

    @staticmethod
    def normalize(image):

        image = image.convert("RGBA")

        background = Image.new(
            "RGBA",
            image.size,
            "white"
        )

        background.alpha_composite(image)

        return background.convert("RGB")

    # ======================================
    # Удаление пустых полей
    # ======================================

    def crop_image(self, image):

        gray = ImageOps.grayscale(image)

        # Определяем область непустых пикселей
        # Маска используется только для кадрирования

        mask = gray.point(
            lambda pixel: 255 if pixel < 245 else 0
        )

        bbox = mask.getbbox()

        if bbox is None:

            return image.copy()

        left, top, right, bottom = bbox

        cropped = image.crop((

            max(0, left - 5),

            max(0, top - 5),

            min(image.width, right + 5),

            min(image.height, bottom + 5)

        ))

        return ImageOps.expand(
            cropped,
            border=self.padding,
            fill="white"
        )

    # ======================================
    # Создание альтернативных изображений
    # ======================================

    def generate_variants(self, image):

        original = self.normalize(image)

        cropped = self.crop_image(original)

        # Увеличение разрешения

        upscaled = cropped.resize(

            (
                cropped.width * self.scale_factor,

                cropped.height * self.scale_factor
            ),

            Image.Resampling.LANCZOS

        )

        # Преобразование в оттенки серого

        grayscale = ImageOps.grayscale(
            upscaled
        ).convert("RGB")

        # Поворот без зеркального отражения

        rotated = upscaled.rotate(
            90,
            expand=True,
            fillcolor="white"
        )

        return {

            "cropped": cropped,

            "upscaled": upscaled,

            "grayscale": grayscale,

            "rotated_90": rotated

        }

    # ======================================
    # Универсальная пакетная обработка
    # ======================================

    def process(self, records):

        retry_records = []

        self.last_report = []

        run_dir = (
            self.output_dir /
            uuid4().hex[:12]
        )

        run_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        for record in records:

            try:

                if record.content_type != "chemical_image":

                    raise ValueError(
                        "Expected chemical_image"
                    )

                with Image.open(
                    record.image_path
                ) as source:

                    variants = self.generate_variants(
                        source
                    )

                record_dir = (
                    run_dir / record.record_id
                )

                record_dir.mkdir(
                    parents=True,
                    exist_ok=True
                )

                for variant_name, image in variants.items():

                    output_path = (
                        record_dir /
                        f"{variant_name}.png"
                    )

                    image.save(output_path)

                    retry_records.append(

                        ExtractedRecord(

                            source_file=record.source_file,

                            source_format=record.source_format,

                            content_type="chemical_image",

                            source_location=record.source_location,

                            image_path=str(output_path),

                            original_compound_id=(
                                record.original_compound_id
                            ),

                            metadata={

                                **record.metadata,

                                "retry_parent_record_id":
                                    record.record_id,

                                "retry_variant":
                                    variant_name,

                                "original_image_path":
                                    record.image_path,

                                "width":
                                    image.width,

                                "height":
                                    image.height

                            }

                        )

                    )

                self.last_report.append({

                    "record_id": record.record_id,

                    "status": "VARIANTS_CREATED",

                    "variant_count": len(variants)

                })

            except Exception as error:

                self.last_report.append({

                    "record_id": record.record_id,

                    "status": "ERROR",

                    "error": str(error)

                })

        return retry_records
