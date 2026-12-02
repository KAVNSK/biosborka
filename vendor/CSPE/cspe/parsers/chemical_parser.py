
from pathlib import Path
from rdkit import Chem

from cspe.models import ExtractedRecord


class ChemicalParser:

    SUPPORTED_FORMATS = {
        ".sdf",
        ".mol",
        ".mol2",
        ".smi",
        ".smiles",
        ".inchi"
    }

    def make_record(
        self,
        mol,
        file_path,
        location,
        original_id=None,
        original_text=None
    ):

        # Обработка невалидных структур
        if mol is None:

            return ExtractedRecord(
                source_file=str(file_path),
                source_format=file_path.suffix[1:],
                content_type="extraction_error",
                source_location=location,
                content=original_text,
                original_compound_id=original_id,
                metadata={
                    "error": "Invalid molecular structure"
                }
            )

        # Сохраняем свойства исходной молекулы
        properties = {
            key: mol.GetProp(key)
            for key in mol.GetPropNames()
        }

        # Получаем исходное название
        if not original_id and mol.HasProp("_Name"):

            original_id = mol.GetProp("_Name").strip()

        # Формируем единое представление
        smiles = Chem.MolToSmiles(
            mol,
            canonical=True,
            isomericSmiles=True
        )

        return ExtractedRecord(

            source_file=str(file_path),

            source_format=file_path.suffix.lower()[1:],

            content_type="molecular_graph",

            source_location=location,

            content=smiles,

            original_compound_id=original_id or None,

            metadata={
                "original_text": original_text,
                "original_properties": properties,
                "molblock": Chem.MolToMolBlock(mol),
                "heavy_atoms": mol.GetNumHeavyAtoms()
            }
        )

    def parse(self, file_path):

        file_path = Path(file_path)

        extension = file_path.suffix.lower()

        records = []

        # ==================================
        # SDF — несколько молекул
        # ==================================

        if extension == ".sdf":

            supplier = Chem.SDMolSupplier(
                str(file_path),
                sanitize=True,
                removeHs=False
            )

            for index, mol in enumerate(
                supplier,
                start=1
            ):

                records.append(
                    self.make_record(
                        mol,
                        file_path,
                        f"molecule_{index}"
                    )
                )

        # ==================================
        # MOL — одна молекула
        # ==================================

        elif extension == ".mol":

            mol = Chem.MolFromMolFile(
                str(file_path),
                sanitize=True,
                removeHs=False
            )

            records.append(
                self.make_record(
                    mol,
                    file_path,
                    "molecule_1"
                )
            )

        # ==================================
        # MOL2
        # ==================================

        elif extension == ".mol2":

            mol = Chem.MolFromMol2File(
                str(file_path),
                sanitize=True,
                removeHs=False
            )

            records.append(
                self.make_record(
                    mol,
                    file_path,
                    "molecule_1"
                )
            )

        # ==================================
        # SMILES и InChI
        # ==================================

        elif extension in {
            ".smi", ".smiles", ".inchi"
        }:

            with open(
                file_path,
                encoding="utf-8-sig"
            ) as file:

                for index, line in enumerate(
                    file,
                    start=1
                ):

                    line = line.strip()

                    if not line or line.startswith("#"):
                        continue

                    parts = line.split(maxsplit=1)

                    chemical_string = parts[0]

                    # Пропускаем заголовки
                    if chemical_string.lower() in {
                        "smiles", "inchi"
                    }:
                        continue

                    original_id = (
                        parts[1] if len(parts) > 1
                        else None
                    )

                    if chemical_string.startswith("InChI="):

                        mol = Chem.MolFromInchi(
                            chemical_string
                        )

                    else:

                        mol = Chem.MolFromSmiles(
                            chemical_string
                        )

                    records.append(
                        self.make_record(
                            mol,
                            file_path,
                            f"line_{index}",
                            original_id=original_id,
                            original_text=chemical_string
                        )
                    )

        else:

            raise ValueError(
                f"Unsupported format: {extension}"
            )

        return records
