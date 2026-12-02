
import json
import subprocess

from pathlib import Path
from uuid import uuid4

from cspe.models import ExtractedRecord


class DECIMEREngine:

    def __init__(
        self,
        root,
        python_path="/content/ocsr_env/bin/python"
    ):

        self.root = Path(root)

        self.python_path = Path(python_path)

        self.worker_path = (

            Path(__file__).with_name("decimer_worker.py")

        )

        self.output_dir = (

            self.root /
            "workspace/recognition/decimer"

        )

        self.output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        self.last_report = []

    # ======================================
    # Основной метод распознавания
    # ======================================

    def process(self, records):

        self.last_report = []

        image_records = [

            record

            for record in records

            if record.content_type == "chemical_image"

            and record.image_path

        ]

        if not image_records:

            print("Нет изображений для распознавания")

            return []

        for path in [
            self.python_path,
            self.worker_path
        ]:

            if not path.exists():

                raise FileNotFoundError(str(path))

        run_id = uuid4().hex[:12]

        run_dir = self.output_dir / run_id

        run_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        manifest_path = run_dir / "manifest.json"

        results_path = run_dir / "results.jsonl"

        record_index = {

            record.record_id: record

            for record in image_records

        }

        tasks = [

            {

                "record_id":
                    record.record_id,

                "image_path":
                    record.image_path

            }

            for record in image_records

        ]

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
            "Изображений для распознавания:",
            len(tasks),
            flush=True
        )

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
                "DECIMER returned no results"
            )

        recognized_records = []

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

                recognized_records.append(

                    ExtractedRecord(

                        source_file=
                            parent.source_file,

                        source_format=
                            parent.source_format,

                        content_type=
                            "ocsr_prediction",

                        source_location=
                            parent.source_location,

                        content=
                            result.get("smiles"),

                        image_path=
                            parent.image_path,

                        original_compound_id=
                            parent.original_compound_id,

                        metadata={

                            "parent_record_id":
                                parent.record_id,

                            "recognition_model":
                                "DECIMER",

                            "confidence":
                                None,

                            "recognition_status":
                                result["status"],

                            "error":
                                result.get("error"),

                            "run_id":
                                run_id

                        }

                    )

                )

        if process.returncode != 0:

            raise RuntimeError(

                f"DECIMER exit code: {process.returncode}. "
                f"Partial results: {results_path}"

            )

        if len(recognized_records) != len(tasks):

            raise RuntimeError(
                "Incomplete recognition results"
            )

        return recognized_records
