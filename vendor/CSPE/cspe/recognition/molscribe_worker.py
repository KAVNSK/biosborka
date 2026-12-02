
import sys
import json
import math
import torch
import traceback

from pathlib import Path

from molscribe import MolScribe


# ==========================================
# Основная функция
# ==========================================

def main():

    manifest_path = Path(sys.argv[1])

    results_path = Path(sys.argv[2])

    checkpoint_path = Path(sys.argv[3])

    # Выбор вычислительного устройства

    device = torch.device(

        "cuda"

        if torch.cuda.is_available()

        else "cpu"

    )

    print("Device:", device, flush=True)

    # Однократная загрузка модели

    model = MolScribe(

        str(checkpoint_path),

        device=device

    )

    print("MolScribe loaded", flush=True)

    with open(
        manifest_path,
        encoding="utf-8"
    ) as file:

        tasks = json.load(file)

    results_path.parent.mkdir(

        parents=True,

        exist_ok=True

    )

    # ======================================
    # Пакетное распознавание
    # ======================================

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

                prediction = model.predict_image_file(

                    task["image_path"],

                    return_confidence=True,

                    return_atoms_bonds=True

                )

                smiles = prediction.get("smiles")

                confidence = prediction.get(
                    "confidence"
                )

                if confidence is not None:

                    confidence = float(confidence)

                    if not math.isfinite(confidence):

                        confidence = None

                result = {

                    "record_id":
                        task["record_id"],

                    "model":
                        "MolScribe",

                    "smiles":
                        smiles,

                    "confidence":
                        confidence,

                    "status":

                        "RECOGNIZED"

                        if smiles

                        else "NO_SMILES",

                    "error":
                        None

                }

                # Сохраняем полное предсказание
                # для дальнейшего анализа атомов и связей

                prediction_path = Path(
                    task["prediction_path"]
                )

                prediction_path.parent.mkdir(

                    parents=True,

                    exist_ok=True

                )

                with open(

                    prediction_path,

                    "w",

                    encoding="utf-8"

                ) as file:

                    json.dump(

                        prediction,

                        file,

                        ensure_ascii=False,

                        indent=2,

                        default=lambda obj: (
                            obj.tolist()
                            if hasattr(obj, "tolist")
                            else str(obj)
                        )

                    )

                result["prediction_path"] = str(
                    prediction_path
                )

                print("SMILES:", smiles, flush=True)

                print(
                    "Confidence:",
                    confidence,
                    flush=True
                )

            except Exception as error:

                result = {

                    "record_id":
                        task["record_id"],

                    "model":
                        "MolScribe",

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
