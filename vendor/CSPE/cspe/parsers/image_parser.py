
from pathlib import Path
from hashlib import sha256

from PIL import Image, ImageOps

from cspe.models import ExtractedRecord


class ImageParser:

    def __init__(self, output_dir):

        self.output_dir = Path(output_dir)

        self.output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

    def parse(self, file_path):

        file_path = Path(file_path)

        records = []

        file_id = sha256(
            str(file_path.resolve()).encode()
        ).hexdigest()[:12]

        with Image.open(file_path) as source:

            # Поддержка многостраничных TIFF
            frames = getattr(source, "n_frames", 1)

            for index in range(frames):

                source.seek(index)

                image = ImageOps.exif_transpose(
                    source.copy()
                )

                # Прозрачный фон заменяем белым
                rgba = image.convert("RGBA")

                background = Image.new(
                    "RGBA",
                    rgba.size,
                    "white"
                )

                background.alpha_composite(rgba)

                image = background.convert("RGB")

                output_path = (
                    self.output_dir /
                    f"{file_path.stem}_{file_id}"
                    f"_{index + 1:04d}.png"
                )

                image.save(output_path)

                records.append(
                    ExtractedRecord(
                        source_file=str(file_path),
                        source_format=(
                            file_path.suffix.lower()
                            .lstrip(".")
                        ),
                        content_type="image",
                        source_location=(
                            f"frame_{index + 1}"
                        ),
                        image_path=str(output_path),
                        metadata={
                            "width": image.width,
                            "height": image.height
                        }
                    )
                )

        return records
