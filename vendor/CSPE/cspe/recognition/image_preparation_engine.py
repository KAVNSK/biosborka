
from pathlib import Path

from cspe.models import ExtractedRecord


class ImagePreparationEngine:

    def __init__(self, segmentation_engine=None):

        self.segmentation_engine = segmentation_engine

        self.last_report = []

    # ======================================
    # Подготовка одиночного изображения
    # ======================================

    def prepare_single(self, record):

        if not record.image_path:

            raise ValueError("Image path is missing")

        if not Path(record.image_path).exists():

            raise FileNotFoundError(record.image_path)

        return ExtractedRecord(

            source_file=record.source_file,

            source_format=record.source_format,

            content_type="chemical_image",

            source_location=record.source_location,

            image_path=record.image_path,

            original_compound_id=(
                record.original_compound_id
            ),

            metadata={

                **record.metadata,

                "parent_record_id":
                    record.record_id,

                "preparation_mode":
                    "single_structure",

                "segmentation_applied":
                    False

            }

        )

    # ======================================
    # Универсальная обработка изображений
    # ======================================

    def process(
        self,
        records,
        mode="auto"
    ):

        if mode not in {
            "auto",
            "single",
            "segment"
        }:

            raise ValueError(
                f"Unsupported mode: {mode}"
            )

        self.last_report = []

        prepared_records = []

        segmentation_queue = []

        for record in records:

            if record.content_type not in {
                "image",
                "page_image",
                "chemical_image"
            }:

                continue

            if record.content_type == "chemical_image":

                prepared_records.append(record)

                continue

            # Выбор режима обработки

            if mode == "auto":

                selected_mode = (

                    "single"

                    if record.metadata.get(
                        "single_structure_confirmed"
                    ) is True

                    else "segment"

                )

            else:

                selected_mode = mode

            # Одна структура

            if selected_mode == "single":

                try:

                    prepared = self.prepare_single(
                        record
                    )

                    prepared_records.append(prepared)

                    self.last_report.append({

                        "record_id": record.record_id,

                        "status": "PREPARED",

                        "mode": "single"

                    })

                except Exception as error:

                    self.last_report.append({

                        "record_id": record.record_id,

                        "status": "ERROR",

                        "error": str(error)

                    })

            # Требуется сегментация

            else:

                segmentation_queue.append(record)

        # Пакетная сегментация

        if segmentation_queue:

            if self.segmentation_engine is None:

                raise RuntimeError(
                    "Segmentation engine is required"
                )

            segmented_records = (
                self.segmentation_engine.process(
                    segmentation_queue
                )
            )

            prepared_records.extend(
                segmented_records
            )

            self.last_report.extend(
                self.segmentation_engine.last_report
            )

        return prepared_records
