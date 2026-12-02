
import re
import unicodedata


class ColumnResolver:

    COLUMN_ALIASES = {

        "compound_id": [
            "compound_id",
            "compound id",
            "compound",
            "molecule_id",
            "sample_id",
            "sample id",
            "id",
            "соединение",
            "номер соединения",
            "код соединения",
            "образец"
        ],

        "smiles": [
            "smiles",
            "canonical_smiles",
            "canonical smiles",
            "isomeric_smiles",
            "isomeric smiles"
        ],

        "inchi": [
            "inchi",
            "standard inchi"
        ],

        "inchikey": [
            "inchikey",
            "inchi key",
            "inchi_key"
        ],

        "chemical_name": [
            "chemical name",
            "iupac name",
            "iupac",
            "название соединения",
            "химическое название"
        ],

        "molecular_formula": [
            "molecular formula",
            "molecular_formula",
            "formula",
            "молекулярная формула",
            "брутто формула"
        ],

        "molecular_weight": [
            "molecular weight",
            "molecular_weight",
            "mw",
            "молекулярная масса"
        ],

        "exact_mass": [
            "exact mass",
            "exact_mass",
            "monoisotopic mass",
            "точная масса"
        ],

        "experimental_mz": [
            "mz",
            "m/z",
            "lc-ms",
            "lcms",
            "lc-ms [m+h]+",
            "ms [m+h]+",
            "observed mz",
            "experimental mz"
        ],

        "ic50": [
            "ic50",
            "ic50 nm",
            "ic50 um",
            "ic50 нм",
            "ic50 мкм"
        ],

        "ec50": [
            "ec50",
            "ec50 nm",
            "ec50 um",
            "ec50 нм",
            "ec50 мкм"
        ],

        "ki": [
            "ki",
            "ki nm",
            "ki um"
        ],

        "purity": [
            "purity",
            "purity %",
            "чистота",
            "чистота %"
        ],

        "yield": [
            "yield",
            "yield %",
            "выход",
            "выход %"
        ]

    }

    @staticmethod
    def normalize_header(header):

        header = unicodedata.normalize(
            "NFKC", str(header)
        )

        header = header.lower().strip()

        header = header.replace("μ", "u")
        header = header.replace("µ", "u")

        header = re.sub(
            r"[_\-\(\)\[\]/]+",
            " ",
            header
        )

        header = re.sub(
            r"\s+",
            " ",
            header
        ).strip()

        return header

    def resolve(self, header):

        normalized = self.normalize_header(
            header
        )

        for field, aliases in (
            self.COLUMN_ALIASES.items()
        ):

            normalized_aliases = {
                self.normalize_header(alias)
                for alias in aliases
            }

            if normalized in normalized_aliases:

                return field

        return "unknown"

    def resolve_columns(self, columns):

        return {
            column: self.resolve(column)
            for column in columns
        }
