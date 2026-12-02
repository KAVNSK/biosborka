
import re
import math
import unicodedata


class MassValidator:

    PROTON_MASS = 1.007276466621

    # Массовые поправки и заряды
    # для нейтральной исходной молекулы

    ADDUCTS = {

        "[M+H]+": (PROTON_MASS, 1),

        "[M-H]-": (-PROTON_MASS, -1),

        "[M+Na]+": (22.9892207, 1),

        "[M+K]+": (38.9631579, 1),

        "[M+2H]2+": (2 * PROTON_MASS, 2),

        "[M-2H]2-": (-2 * PROTON_MASS, -2)

    }

    def __init__(
        self,
        tolerance_da=0.01,
        tolerance_ppm=None
    ):

        if tolerance_da is None and tolerance_ppm is None:
            raise ValueError("Tolerance is required")

        for tolerance in (tolerance_da, tolerance_ppm):

            if tolerance is not None:

                if not math.isfinite(tolerance) or tolerance < 0:
                    raise ValueError("Invalid tolerance")

        self.tolerance_da = tolerance_da

        self.tolerance_ppm = tolerance_ppm

    # ======================================
    # 1. Определение типа иона
    # ======================================

    def detect_adduct(self, header):

        text = unicodedata.normalize(
            "NFKC", str(header)
        )

        text = text.replace("−", "-")

        text = re.sub(r"\s+", "", text)

        text = text.upper()

        for adduct in self.ADDUCTS:

            if adduct.upper() in text:

                return adduct

        return None

    # ======================================
    # 2. Расчёт теоретического m/z
    # ======================================

    def calculate_mz(self, exact_mass, adduct):

        if adduct not in self.ADDUCTS:

            return None

        mass_shift, charge = self.ADDUCTS[adduct]

        return (
            exact_mass + mass_shift
        ) / abs(charge)

    # ======================================
    # 3. Сравнение молекулярных формул
    # ======================================

    def compare_formula(
        self,
        calculated_formula,
        reported_formula
    ):

        if reported_formula is None:

            return "MISSING_FORMULA"

        calculated = unicodedata.normalize(
            "NFKC", str(calculated_formula)
        )

        reported = unicodedata.normalize(
            "NFKC", str(reported_formula)
        )

        calculated = re.sub(
            r"\s+", "", calculated
        )

        reported = re.sub(
            r"\s+", "", reported
        )

        if not reported:

            return "MISSING_FORMULA"

        if calculated == reported:

            return "FORMULA_MATCH"

        return "FORMULA_REVIEW_REQUIRED"

    # ======================================
    # 4. Сравнение расчётного
    #    и экспериментального m/z
    # ======================================

    def compare_mass(
        self,
        exact_mass,
        experimental_mz,
        adduct,
        formal_charge=0
    ):

        result = {

            "adduct": adduct,

            "experimental_mz": experimental_mz,

            "theoretical_mz": None,

            "delta_da": None,

            "delta_ppm": None,

            "mass_status": None

        }

        # Пока поддерживаем только нейтральные
        # исходные молекулы

        if formal_charge != 0:

            result["mass_status"] = (
                "CHARGED_STRUCTURE_REVIEW"
            )

            return result

        if adduct not in self.ADDUCTS:

            result["mass_status"] = (
                "UNKNOWN_ADDUCT"
            )

            return result

        try:

            observed = float(
                str(experimental_mz)
                .strip()
                .replace(",", ".")
            )

            exact_mass = float(exact_mass)

            if (
                not math.isfinite(observed)
                or observed <= 0
                or not math.isfinite(exact_mass)
                or exact_mass <= 0
            ):

                raise ValueError("Invalid mass")

        except (ValueError, TypeError):

            result["mass_status"] = (
                "INVALID_MZ"
            )

            return result

        theoretical = self.calculate_mz(
            exact_mass,
            adduct
        )

        if theoretical <= 0:

            result["mass_status"] = "INVALID_MZ"

            return result

        delta_da = observed - theoretical

        delta_ppm = (
            delta_da / theoretical
        ) * 1_000_000

        checks = []

        if self.tolerance_da is not None:

            checks.append(
                abs(delta_da) <= self.tolerance_da
            )

        if self.tolerance_ppm is not None:

            checks.append(
                abs(delta_ppm) <= self.tolerance_ppm
            )

        passed = all(checks)

        result.update({

            "experimental_mz": observed,

            "theoretical_mz": theoretical,

            "delta_da": delta_da,

            "delta_ppm": delta_ppm,

            "mass_status": (
                "MASS_MATCH"
                if passed
                else "MASS_MISMATCH"
            )

        })

        return result
