
import re
import unicodedata


class HeaderResolver:

    FIELD_ALIASES = {

        "compound_id": {
            "compound id",
            "compound number",
            "compound no",
            "compound",
            "id",
            "sample id",
            "номер соединения",
            "№ соединения",
            "соединение",
            "номер образца",
            "код соединения"
        },

        "chemical_structure": {
            "chemical structure",
            "molecular structure",
            "structure",
            "structures",
            "chemical image",
            "химическая структура",
            "структура",
            "структурная формула",
            "структура соединения"
        },

        "smiles": {
            "smiles",
            "canonical smiles",
            "isomeric smiles"
        },

        "inchi": {
            "inchi",
            "standard inchi"
        },

        "chemical_name": {
            "chemical name",
            "compound name",
            "iupac name",
            "название соединения",
            "химическое название"
        }

    }

    @staticmethod
    def normalize(value):

        if value is None:
            return ""

        value = unicodedata.normalize(
            "NFKC", str(value)
        )

        value = value.lower().strip()

        value = re.sub(
            r"[_\-]+", " ", value
        )

        value = re.sub(
            r"\s+", " ", value
        )

        return value

    def resolve_field(self, value):

        normalized = self.normalize(value)

        for field, aliases in self.FIELD_ALIASES.items():

            if normalized in {
                self.normalize(alias)
                for alias in aliases
            }:

                return field

        return None

    def resolve(self, worksheet, max_scan_rows=50):

        candidates = []

        # Анализируем первые строки листа

        for row_number, row in enumerate(

            worksheet.iter_rows(
                min_row=1,
                max_row=min(
                    worksheet.max_row,
                    max_scan_rows
                ),
                values_only=True
            ),

            start=1

        ):

            detected_fields = {}

            for column_number, value in enumerate(
                row,
                start=1
            ):

                field = self.resolve_field(value)

                if field:

                    detected_fields.setdefault(
                        field, []
                    ).append(column_number)

            if detected_fields:

                candidates.append({

                    "header_row": row_number,

                    "fields": detected_fields,

                    "score": len(detected_fields)

                })

        if not candidates:

            return {

                "header_row": None,

                "fields": {},

                "status": "HEADER_NOT_FOUND"

            }

        best_score = max(
            candidate["score"]
            for candidate in candidates
        )

        best_candidates = [

            candidate
            for candidate in candidates

            if candidate["score"] == best_score

        ]

        if len(best_candidates) != 1:

            return {

                "header_row": None,

                "fields": {},

                "status": "AMBIGUOUS_HEADER",

                "candidates": best_candidates

            }

        best = best_candidates[0]

        return {

            **best,

            "status": "HEADER_DETECTED"

        }
