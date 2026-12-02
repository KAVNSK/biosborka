
import json
import re
from pathlib import Path

import pandas as pd

from cspe.models import ExtractedRecord
from cspe.parsers.column_resolver import ColumnResolver
from cspe.parsers.unit_resolver import UnitResolver


class TableParser:

    SUPPORTED_FORMATS = {
        ".csv",
        ".tsv",
        ".xlsx"
    }

    QUANTITATIVE_FIELDS = {
        "ic50",
        "ec50",
        "ki",
        "purity",
        "yield"
    }

    def __init__(self):

        self.column_resolver = ColumnResolver()

        self.unit_resolver = UnitResolver()

    # ======================================
    # 1. Чтение таблиц
    # ======================================

    def read_tables(self, file_path):

        file_path = Path(file_path)

        extension = file_path.suffix.lower()

        if extension == ".xlsx":

            return pd.read_excel(
                file_path,
                sheet_name=None,
                dtype=str,
                keep_default_na=False,
                engine="openpyxl"
            )

        if extension in {".csv", ".tsv"}:

            last_error = None

            for encoding in [
                "utf-8-sig",
                "cp1251"
            ]:

                try:

                    df = pd.read_csv(
                        file_path,
                        sep="\t" if extension == ".tsv" else None,
                        engine="python",
                        encoding=encoding,
                        dtype=str,
                        keep_default_na=False,
                        skip_blank_lines=False
                    )

                    return {"Sheet1": df}

                except UnicodeDecodeError as error:

                    last_error = error

            raise last_error

        raise ValueError(
            f"Unsupported format: {extension}"
        )

    # ======================================
    # 2. Распознавание заголовков
    # ======================================

    def resolve_header(self, header):

        field = self.column_resolver.resolve(header)

        # Дополнительное распознавание концентраций
        # с единицами pM, mM, M и другими

        if field == "unknown":

            normalized = (
                self.column_resolver.normalize_header(header)
            )

            normalized = normalized.replace(",", " ")

            normalized = re.sub(
                r"\s+", " ", normalized
            ).strip()

            match = re.fullmatch(
                r"(ic50|ec50|ki)"
                r"(?: (pm|nm|um|mm|m|пм|нм|мкм|мм|м))?",
                normalized
            )

            if match:

                field = match.group(1)

        return field

    # ======================================
    # 3. Обработка отдельной таблицы
    # ======================================

    def parse_table(
        self,
        df,
        file_path,
        sheet_name
    ):

        records = []

        file_path = Path(file_path)

        source_format = (
            file_path.suffix.lower().lstrip(".")
        )

        column_mapping = {

            str(column): self.resolve_header(column)

            for column in df.columns

        }

        # Обработка каждой строки
        for row_number, (_, row) in enumerate(
            df.iterrows(),
            start=2
        ):

            raw_row = {

                str(column): str(value).strip()

                for column, value in row.items()

                if pd.notna(value)
                and str(value).strip() != ""

            }

            # Пропускаем пустые строки
            if not raw_row:
                continue

            source_location = (
                f"sheet:{sheet_name}/row:{row_number}"
            )

            # ==============================
            # Идентификаторы соединения
            # ==============================

            compound_ids = [

                value

                for column, value in raw_row.items()

                if column_mapping[column] == "compound_id"

            ]

            unique_ids = list(
                dict.fromkeys(compound_ids)
            )

            compound_id = (

                unique_ids[0]

                if len(unique_ids) == 1

                else None

            )

            # ==============================
            # Общая запись строки таблицы
            # ==============================

            row_record = ExtractedRecord(

                source_file=str(file_path),

                source_format=source_format,

                content_type="table_row",

                source_location=source_location,

                original_compound_id=compound_id,

                content=json.dumps(
                    raw_row,
                    ensure_ascii=False
                ),

                metadata={

                    "sheet_name": sheet_name,

                    "row_number": row_number,

                    "column_mapping": column_mapping,

                    "candidate_compound_ids": unique_ids,

                    "id_conflict": len(unique_ids) > 1

                }

            )

            records.append(row_record)

            # ==============================
            # Извлечение отдельных полей
            # ==============================

            for column, value in raw_row.items():

                field = column_mapping[column]

                metadata = {

                    "parent_record_id":
                        row_record.record_id,

                    "sheet_name":
                        sheet_name,

                    "row_number":
                        row_number,

                    "original_column":
                        column,

                    "detected_field":
                        field,

                    "original_value":
                        value

                }

                # Химические структуры
                if field in {"smiles", "inchi"}:

                    content_type = field

                # Химические названия
                elif field == "chemical_name":

                    content_type = "chemical_name"

                # Экспериментальные показатели
                elif field in self.QUANTITATIVE_FIELDS:

                    content_type = "experimental_data"

                    unit = self.unit_resolver.detect_unit(
                        column,
                        field
                    )

                    normalized = (
                        self.unit_resolver.normalize_value(
                            value,
                            field,
                            unit
                        )
                    )

                    metadata.update(normalized)

                # Остальные химические характеристики
                elif field in {

                    "molecular_formula",
                    "molecular_weight",
                    "exact_mass",
                    "experimental_mz",
                    "inchikey"

                }:

                    content_type = "chemical_property"

                # Неизвестные данные
                elif field == "unknown":

                    content_type = "unknown_field"

                else:

                    continue

                record = ExtractedRecord(

                    source_file=str(file_path),

                    source_format=source_format,

                    content_type=content_type,

                    source_location=(
                        f"{source_location}/column:{column}"
                    ),

                    original_compound_id=compound_id,

                    content=value,

                    metadata=metadata

                )

                records.append(record)

        return records

    # ======================================
    # 4. Основной метод обработки файла
    # ======================================

    def parse(self, file_path):

        file_path = Path(file_path)

        tables = self.read_tables(file_path)

        all_records = []

        for sheet_name, df in tables.items():

            records = self.parse_table(
                df,
                file_path,
                sheet_name
            )

            all_records.extend(records)

        return all_records
