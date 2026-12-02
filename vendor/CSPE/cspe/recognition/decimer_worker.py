
import sys
import json
import traceback

from pathlib import Path

from DECIMER import predict_SMILES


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

    print("DECIMER OCSR loaded", flush=True)

    # Пакетное распознавание изображений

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

                smiles = predict_SMILES(
                    task["image_path"]
                )

                if not isinstance(smiles, str):

                    raise TypeError(
                        "Unexpected prediction type"
                    )

                smiles = smiles.strip()

                result = {

                    "record_id":
                        task["record_id"],

                    "model":
                        "DECIMER",

                    "smiles":
                        smiles or None,

                    "confidence":
                        None,

                    "status":
                        "RECOGNIZED"
                        if smiles
                        else "NO_SMILES",

                    "error":
                        None

                }

                print(
                    "SMILES:", smiles,
                    flush=True
                )

            except Exception as error:

                result = {

                    "record_id":
                        task["record_id"],

                    "model":
                        "DECIMER",

                    "smiles":
                        None,

                    "confidence":
                        None,

                    "status":
                        "RECOGNITION_ERROR",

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
