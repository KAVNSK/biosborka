
import re
import math
import unicodedata


class UnitResolver:

    CONCENTRATION_FACTORS = {
        "pM": 0.001,
        "nM": 1.0,
        "uM": 1000.0,
        "mM": 1000000.0,
        "M": 1000000000.0
    }

    UNIT_ALIASES = {
        "pm": "pM",
        "пм": "pM",
        "nm": "nM",
        "нм": "nM",
        "um": "uM",
        "мкм": "uM",
        "mm": "mM",
        "мм": "mM",
        "m": "M",
        "м": "M"
    }

    def detect_unit(self, header, field):

        text = unicodedata.normalize(
            "NFKC", str(header)
        )

        text = text.replace("μ", "u")
        text = text.replace("µ", "u")

        text = text.lower()

        # Единицы концентрации
        if field in {"ic50", "ec50", "ki"}:

            tokens = re.findall(
                r"[a-zа-я]+",
                text
            )

            for token in reversed(tokens):

                if token in self.UNIT_ALIASES:

                    return self.UNIT_ALIASES[token]

        # Процентные значения
        if field in {"purity", "yield"}:

            if "%" in text:
                return "%"

        return None

    def normalize_value(self, value, field, unit):

        result = {
            "original_value": value,
            "original_unit": unit,
            "normalized_value": None,
            "normalized_unit": None,
            "qualifier": None,
            "status": "UNPROCESSED"
        }

        if value is None:

            result["status"] = "MISSING_VALUE"

            return result

        text = str(value).strip()

        # Поддержка значений >100, <10, ≤5
        match = re.fullmatch(
            r"(<=|>=|<|>|≤|≥|=)?\s*"
            r"([+-]?\d+(?:[.,]\d+)?"
            r"(?:[eE][+-]?\d+)?)",
            text
        )

        if not match:

            result["status"] = "NON_NUMERIC"

            return result

        qualifier = match.group(1) or "="

        qualifier = {
            "≤": "<=",
            "≥": ">="
        }.get(qualifier, qualifier)

        numeric_value = float(
            match.group(2).replace(",", ".")
        )

        result["qualifier"] = qualifier

        if not math.isfinite(numeric_value):

            result["status"] = "INVALID_VALUE"

            return result

        if field in {"ic50", "ec50", "ki"}:

            if numeric_value < 0:

                result["status"] = "INVALID_VALUE"

                return result

            if unit not in self.CONCENTRATION_FACTORS:

                result["status"] = "UNKNOWN_UNIT"

                return result

            result["normalized_value"] = (
                numeric_value *
                self.CONCENTRATION_FACTORS[unit]
            )

            result["normalized_unit"] = "nM"

            result["status"] = "NORMALIZED"

        elif field in {"purity", "yield"}:

            if unit != "%":

                result["status"] = "UNKNOWN_UNIT"

                return result

            result["normalized_value"] = numeric_value

            result["normalized_unit"] = "%"

            result["status"] = (
                "NORMALIZED"
                if 0 <= numeric_value <= 100
                else "REVIEW_REQUIRED"
            )

        else:

            result["status"] = "NOT_APPLICABLE"

        return result
