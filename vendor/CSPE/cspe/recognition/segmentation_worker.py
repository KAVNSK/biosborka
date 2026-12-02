
import sys
import json
import cv2
import traceback

from pathlib import Path

from decimer_segmentation import (
    segment_chemical_structures
)


def process_image(task):

    input_path = Path(task["image_path"])

    output_dir = Path(task["output_dir"])

    output_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    image = cv2.imread(str(input_path))

    if image is None:

        raise ValueError(
            f"Cannot read image: {input_path}"
        )

    # Выделение химических структур
    segments = segment_chemical_structures(
        image,
        expand=True
    )

    results = []

    for index, segment in enumerate(
        segments,
        start=1
    ):

        output_path = (
            output_dir /
            f"structure_{index:03d}.png"
        )

        saved = cv2.imwrite(
            str(output_path),
            segment
        )

        if not saved:

            raise IOError(
                f"Cannot save {output_path}"
            )

        height, width = segment.shape[:2]

        results.append({

            "segment_number": index,

            "image_path": str(output_path),

            "width": int(width),

            "height": int(height)

        })

    return results


def main():

    manifest_path = Path(sys.argv[1])

    results_path = Path(sys.argv[2])

    with open(
        manifest_path,
        encoding="utf-8"
    ) as file:

        tasks = json.load(file)

    results_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    # JSONL позволяет сохранять результат
    # сразу после обработки каждого изображения

    with open(
        results_path,
        "w",
        encoding="utf-8"
    ) as output_file:

        for index, task in enumerate(
            tasks,
            start=1
        ):

            print(
                f"[{index}/{len(tasks)}] "
                f"{task['image_path']}",
                flush=True
            )

            try:

                segments = process_image(task)

                result = {

                    "record_id":
                        task["record_id"],

                    "status":
                        "SEGMENTED"
                        if segments
                        else "NO_STRUCTURES_FOUND",

                    "segment_count":
                        len(segments),

                    "segments":
                        segments,

                    "error":
                        None

                }

                print(
                    "Structures:",
                    len(segments),
                    flush=True
                )

            except Exception as error:

                result = {

                    "record_id":
                        task["record_id"],

                    "status":
                        "SEGMENTATION_ERROR",

                    "segment_count":
                        0,

                    "segments":
                        [],

                    "error":
                        str(error)

                }

                traceback.print_exc()

            output_file.write(

                json.dumps(
                    result,
                    ensure_ascii=False
                ) + "\n"

            )

            output_file.flush()


if __name__ == "__main__":

    main()
