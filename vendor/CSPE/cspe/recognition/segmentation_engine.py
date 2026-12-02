
import json
import subprocess

from pathlib import Path
from uuid import uuid4

from cspe.models import ExtractedRecord


class SegmentationEngine:

    SUPPORTED_TYPES = {
        "image",
        "page_image"
    }

    def __init__(
        self,
        root,
        python_path="/content/decimer_env/bin/python"
    ):

        self.root = Path(root)

        self.python_path = Path(python_path)

        self.worker_path = (

            Path(__file__).with_name("segmentation_worker.py")

        )

        self.output_dir = (

            self.root /
            "workspace/segmented_structures"

        )

        self.temp_dir = (

            self.root /
            "workspace/temporary"

        )

        self.output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        self.temp_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        self.last_report = []

    # ======================================
    # Основной метод сегментации
    # ======================================

    def process(self, records):

        image_records = [

            record

            for record in records

            if record.content_type
            in self.SUPPORTED_TYPES

            and record.image_path

        ]

        self.last_report = []

        if not image_records:

            print("Нет изображений для сегментации")

            return []

        if not self.python_path.exists():

            raise FileNotFoundError(
                str(self.python_path)
            )

        # Уникальный идентификатор запуска
        run_id = uuid4().hex[:12]

        manifest_path = (

            self.temp_dir /
            f"segmentation_manifest_{run_id}.json"

        )

        results_path = (

            self.temp_dir /
            f"segmentation_results_{run_id}.jsonl"

        )

        tasks = []

        record_index = {}

        for record in image_records:

            record_index[record.record_id] = record

            tasks.append({

                "record_id":
                    record.record_id,

                "image_path":
                    record.image_path,

                "output_dir":
                    str(

                        self.output_dir /
                        run_id /
                        record.record_id

                    )

            })

        # Сохраняем задания для worker
        with open(
            manifest_path,
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                tasks,
                file,
                ensure_ascii=False,
                indent=2
            )

        print(
            "Изображений для обработки:",
            len(tasks),
            flush=True
        )

        # Запускаем изолированное окружение
        process = subprocess.run(

            [

                str(self.python_path),

                "-u",

                str(self.worker_path),

                str(manifest_path),

                str(results_path)

            ],

            check=False

        )

        if not results_path.exists():

            raise RuntimeError(
                "Segmentation worker returned no results"
            )

        extracted_segments = []

        # Читаем результаты обработки
        with open(
            results_path,
            encoding="utf-8"
        ) as file:

            for line in file:

                result = json.loads(line)

                self.last_report.append(result)

                parent = record_index[
                    result["record_id"]
                ]

                for segment in result["segments"]:

                    extracted_segments.append(

                        ExtractedRecord(

                            source_file=
                                parent.source_file,

                            source_format=
                                parent.source_format,

                            content_type=
                                "chemical_image",

                            source_location=(

                                parent.source_location

                                + "/structure_"

                                + str(
                                    segment["segment_number"]
                                )

                            ),

                            image_path=
                                segment["image_path"],

                            original_compound_id=
                                parent.original_compound_id,

                            metadata={

                                "parent_record_id":
                                    parent.record_id,

                                "parent_image_path":
                                    parent.image_path,

                                "segmentation_model":
                                    "DECIMER Segmentation",

                                "segment_number":
                                    segment["segment_number"],

                                "width":
                                    segment["width"],

                                "height":
                                    segment["height"],

                                "run_id":
                                    run_id

                            }

                        )

                    )

        print(
            "\nВыделено структур:",
            len(extracted_segments)
        )

        if process.returncode != 0:

            raise RuntimeError(

                f"Worker exit code: {process.returncode}. "
                f"Partial results: {results_path}"

            )

        return extracted_segments
