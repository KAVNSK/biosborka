
from cspe.chemistry.identity import ChemicalIdentity


class MolecularDataset:

    def __init__(self):

        self.identity = ChemicalIdentity()

        self.records = []

        self.rejected_records = []

    # ======================================
    # Добавление отдельной молекулы
    # ======================================

    def add(
        self,
        smiles,
        source_file=None,
        source_location=None,
        source_type=None,
        original_compound_id=None,
        validation_status="VALID",
        source_record_id=None
    ):

        try:

            result = self.identity.analyze(smiles)

            if not result["valid"]:

                raise ValueError(
                    result.get("error", "Invalid structure")
                )

            record = {

                **result,

                "source_file": source_file,

                "source_location": source_location,

                "source_type": source_type,

                "original_compound_id":
                    original_compound_id,

                "source_record_id":
                    source_record_id,

                "validation_status":
                    validation_status

            }

            self.records.append(record)

            return True

        except Exception as error:

            self.rejected_records.append({

                "input_smiles": smiles,

                "source_file": source_file,

                "source_location": source_location,

                "source_record_id": source_record_id,

                "error": str(error)

            })

            return False

    # ======================================
    # Объединение точных дубликатов
    # ======================================

    def build(self):

        groups = {}

        for record in self.records:

            # Используем изомерический SMILES,
            # чтобы сохранить стереоизомеры

            key = record["canonical_smiles"]

            if key not in groups:

                groups[key] = {

                    **record,

                    "source_records": [],

                    "occurrences": 0

                }

            groups[key]["source_records"].append({

                "source_file":
                    record["source_file"],

                "source_location":
                    record["source_location"],

                "source_type":
                    record["source_type"],

                "original_compound_id":
                    record["original_compound_id"],

                "source_record_id":
                    record["source_record_id"],

                "validation_status":
                    record["validation_status"]

            })

            groups[key]["occurrences"] += 1

        # Формирование единой нумерации

        dataset = []

        for index, record in enumerate(
            groups.values(),
            start=1
        ):

            record["compound_id"] = (
                f"CMP_{index:03d}"
            )

            dataset.append(record)

        return dataset

    # ======================================
    # Статистика
    # ======================================

    def statistics(self):

        unique_smiles = {

            record["canonical_smiles"]

            for record in self.records

        }

        return {

            "total_valid_records":
                len(self.records),

            "unique_structures":
                len(unique_smiles),

            "duplicate_occurrences":
                len(self.records) - len(unique_smiles),

            "rejected_records":
                len(self.rejected_records)

        }
