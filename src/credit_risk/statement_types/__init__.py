"""Statement types: what each kind of statement contains, read from a YAML file.

One file per statement type (non-financial company today; bank, insurer, fund
later) lists the statements and their fields with their synonyms, the derived
values, the accounting checks and the ratios. Loading a file validates it, so a
mistake in the configuration is found when the file is read, not in the middle
of a document.
"""

import ast
import re
import unicodedata
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

DIRECTORY = Path(__file__).parent

LEADING_SIGNS = re.compile(r"^[\s+\-*•·./]+")
TRAILING_MARKS = re.compile(r"(\s*\(\*\)|[\s:.,;])+$")
APOSTROPHES = re.compile(r"[’‘ʼ´`]")
# "provenant de (affecté à) l'exploitation", "des (affectés aux) activités": the other way the
# flow can go, printed between brackets.
OTHER_WAY = re.compile(r"\bde?s? \(affecte?e?s? (a|aux) ?\)")
# "Résultat d'exploitation (I - II)": how the line is calculated (SIAME).
ROMAN_FORMULA = re.compile(r"\( ?[ivx]+(?: ?[-+] ?[ivx]+)+ ?\)")
# "affectés au <provenant du> financement": the words between < > are an alternative.
ALTERNATIVE = re.compile(r"\s*<[^>]*>")


def normalize_label(text: str) -> str:
    """Return a row label in a form where printing differences no longer matter.

    Case, accents, leading "+ - * ." signs, trailing ":" or "(*)", alternatives
    written between < > or as "(affectés aux)" and repeated spaces are removed; "&"
    becomes "et" and typographic apostrophes become "'".
    """
    # Apostrophes first: removing the accents would also remove "’".
    text = APOSTROPHES.sub("'", text)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = text.replace("&", " et ")
    text = ALTERNATIVE.sub("", text)
    text = re.sub(r"\s+", " ", text)
    text = OTHER_WAY.sub(lambda found: "des" if found[1] == "aux" else "de", text)
    text = ROMAN_FORMULA.sub("", text)
    text = LEADING_SIGNS.sub("", text)
    text = TRAILING_MARKS.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


ALLOWED_OPERATORS = (ast.Add, ast.Sub, ast.Mult, ast.Div)


def formula_names(formula: str) -> set[str]:
    """Return the names a formula uses; refuse anything but arithmetic on names and numbers."""
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as error:
        raise ValueError(f"formula {formula!r} is not valid: {error.msg}") from None
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.BinOp | ast.UnaryOp):
            if not isinstance(node.op, (*ALLOWED_OPERATORS, ast.USub)):
                raise ValueError(f"formula {formula!r} uses an operator that is not allowed")
        elif isinstance(node, ast.Constant):
            if not isinstance(node.value, int | float):
                raise ValueError(f"formula {formula!r} may only contain numbers")
        elif not isinstance(node, ast.Expression | ast.Load | ast.operator | ast.unaryop):
            raise ValueError(f"formula {formula!r} may only use + - * / on names and numbers")
    return names


def evaluate(formula: str, values: dict[str, float | None]) -> float | None:
    """Calculate a formula; return None when a value is missing or a division is by zero."""

    def calc(node: ast.AST) -> float | None:
        if isinstance(node, ast.Expression):
            return calc(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return values.get(node.id)
        if isinstance(node, ast.UnaryOp):
            operand = calc(node.operand)
            return None if operand is None else -operand
        left, right = calc(node.left), calc(node.right)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        return None if right == 0 else left / right

    formula_names(formula)  # refuses anything that is not plain arithmetic
    return calc(ast.parse(formula, mode="eval"))


class Strict(BaseModel):
    """A configuration entry: unknown keys are refused, so a typo is not silently ignored."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class StatementField(Strict):
    id: str
    label: str
    synonyms: list[str] = []
    # A line that companies leave out when it is zero: a missing value counts as 0.
    optional: bool = False
    # A charge. Inside a section, a document prints its charges all positive or all
    # negative; formulas see them positive.
    expense: bool = False
    # A charge that is net of income ("Charges financières nettes"): either sign is
    # normal, so its sign does not show how the section prints charges.
    net: bool = False

    @property
    def wordings(self) -> list[str]:
        return [self.label, *self.synonyms]


class Section(Strict):
    id: str
    name: str
    titles: list[str] = []
    fields: list[StatementField]

    @model_validator(mode="after")
    def wordings_are_unique(self) -> "Section":
        owner: dict[str, str] = {}
        for field in self.fields:
            for wording in field.wordings:
                key = normalize_label(wording)
                if owner.setdefault(key, field.id) != field.id:
                    raise ValueError(
                        f"section {self.id}: {wording!r} belongs to both "
                        f"{owner[key]} and {field.id}"
                    )
        return self


class Statement(Strict):
    id: str
    name: str
    titles: list[str] = []
    # First words of the rows that deduct from the row above ("Moins : amortissements"):
    # the row above is then a gross amount, and the field takes the net row after them.
    deductions: list[str] = []
    sections: list[Section]


class Derived(Strict):
    id: str
    name: str
    formula: str


class Check(Strict):
    id: str
    description: str
    left: str
    right: str
    tolerance: float = Field(default=1, ge=0)


class UnitCheck(Strict):
    """A field whose size shows whether the unit was read right: converted to dinars, it
    must lie in this range. A unit read as thousands instead of dinars multiplies it by
    1 000 and takes it out of the range, except for the smallest and largest companies."""

    field: str
    min_dinars: float = Field(gt=0)
    max_dinars: float = Field(gt=0)


class Ratio(Strict):
    id: str
    name: str
    family: Literal["liquidity", "solvency", "profitability", "activity"]
    formula: str
    unit: Literal["ratio", "percent", "amount"]
    meaning: str
    better: Literal["higher", "lower"] = "higher"  # which way the position improves


def prints_charges_negative(
    fields: Iterable[StatementField], known: dict[str, float | None]
) -> bool | None:
    """Whether the largest of these charges (often a total) is printed negative.

    None when none of them has a value.
    """
    charges = [known[f.id] for f in fields if f.expense and known.get(f.id)]
    if not charges:
        return None
    return max(charges, key=abs) < 0


class StatementType(Strict):
    id: str
    name: str
    statements: list[Statement]
    derived: list[Derived] = []
    checks: list[Check] = []
    unit_check: UnitCheck | None = None
    # Fields the analyst must have for the document's period before validating it.
    required_fields: list[str] = []
    ratios: list[Ratio] = []

    @property
    def sections(self) -> list[Section]:
        return [section for statement in self.statements for section in statement.sections]

    @property
    def fields(self) -> dict[str, StatementField]:
        return {
            field.id: field
            for statement in self.statements
            for section in statement.sections
            for field in section.fields
        }

    def find_field(self, statement_id: str, section_id: str, label: str) -> str | None:
        """Return the id of the field a row label stands for in a section, or None."""
        key = normalize_label(label)
        for statement in self.statements:
            for section in statement.sections:
                if statement.id == statement_id and section.id == section_id:
                    for field in section.fields:
                        if key in {normalize_label(w) for w in field.wordings}:
                            return field.id
        return None

    def values_for_formulas(
        self, values: dict[str, float], printed: dict[str, float] | None = None
    ) -> dict[str, float | None]:
        """Add zeros for optional fields that are missing, then the derived values.

        `printed` holds every figure read, when `values` is a part of them (the accepted
        ones): it only tells whether the document prints its charges negative."""
        known: dict[str, float | None] = {
            field.id: 0.0 for field in self.fields.values() if field.optional
        }
        known.update(values)
        signs = {**known, **(printed or {})}
        document_negative = prints_charges_negative(self.fields.values(), signs)
        for section in self.sections:
            # A document can print its operating charges positive and the charges of the
            # results section negative, so the convention is read section by section,
            # from the lines that are always charges; else the document's convention.
            negative = prints_charges_negative([f for f in section.fields if not f.net], signs)
            if negative is None:
                negative = document_negative
            if negative:
                for field in section.fields:
                    if field.expense and known.get(field.id):
                        known[field.id] = -known[field.id]
        for derived in self.derived:
            known[derived.id] = evaluate(derived.formula, known)
        return known

    @model_validator(mode="after")
    def references_are_valid(self) -> "StatementType":
        ids: list[str] = [
            field.id
            for statement in self.statements
            for section in statement.sections
            for field in section.fields
        ]
        ids += [item.id for item in (*self.derived, *self.ratios)]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"ids used more than once: {', '.join(duplicates)}")

        known = set(self.fields)
        for derived in self.derived:
            self._require_known(f"derived {derived.id}", derived.formula, known)
            known.add(derived.id)  # a derived value may use the ones before it
        for check in self.checks:
            self._require_known(f"check {check.id}", check.left, known)
            self._require_known(f"check {check.id}", check.right, known)
        for ratio in self.ratios:
            self._require_known(f"ratio {ratio.id}", ratio.formula, known)
        if self.unit_check and self.unit_check.field not in self.fields:
            raise ValueError(f"unit check uses unknown field {self.unit_check.field}")
        unknown = sorted(set(self.required_fields) - set(self.fields))
        if unknown:
            raise ValueError(f"required fields unknown: {', '.join(unknown)}")
        return self

    @staticmethod
    def _require_known(owner: str, formula: str, known: set[str]) -> None:
        unknown = formula_names(formula) - known
        if unknown:
            raise ValueError(f"{owner} uses unknown names: {', '.join(sorted(unknown))}")


def available_statement_types(directory: Path = DIRECTORY) -> list[str]:
    return sorted(path.stem for path in directory.glob("*.yaml"))


def load_statement_type(path: Path) -> StatementType:
    """Read and validate one statement type file."""
    with path.open(encoding="utf-8") as file:
        return StatementType.model_validate(yaml.safe_load(file))


@cache
def get_statement_type(type_id: str) -> StatementType:
    """Return a statement type shipped with the application, read once."""
    path = DIRECTORY / f"{type_id}.yaml"
    if not path.is_file():
        known = ", ".join(available_statement_types())
        raise ValueError(f"unknown statement type {type_id!r} (known: {known})")
    return load_statement_type(path)
