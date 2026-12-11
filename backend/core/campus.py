"""Official ChSU (ЧГУ им. А. А. Кадырова) campus registry & 2-level topic -> D01..D14 routing rules."""

from __future__ import annotations

import re
from typing import Optional

# Official 7 ChSU objects from UniPulse_CHGU_appeals_v2.csv
OFFICIAL_CHSU_BUILDINGS = (
    "Учебный корпус №1, ул. А. Шерипова, 32",
    "Учебный корпус №2, ул. А. Шерипова, 32",
    "Учебный корпус, б-р Дудаева, 17",
    "Общежитие, ул. Льва Яшина, 31",
    "Столовая, б-р Дудаева, 17",
    "Пищеблок, ул. Субры Кишиевой (Киевская), 33",
    "Библиотека, ул. А. Шерипова, 32",
)

# Legacy buildings preserved for backward-compatible tests/CSVs
LEGACY_BUILDING_ALIASES: list[tuple[str, str]] = [
    ("главный корпус", "Главный корпус (Шерипова 32)"),
    ("главном корпусе", "Главный корпус (Шерипова 32)"),
    ("мединститут", "Медицинский институт"),
    ("медицинск", "Медицинский институт"),
    ("(мед)", "Медицинский институт"),
    ("иэиф", "Институт экономики и финансов"),
    ("экономики и финанс", "Институт экономики и финансов"),
    ("агротех", "Агротехнологический институт (Льва Яшина 31)"),
    ("биолого-химич", "Биолого-химический корпус"),
    ("филологич", "Филологический факультет"),
    ("юридическ", "Юридический факультет"),
    ("точка кипения", "Точка кипения – Грозный"),
    ("точки кипения", "Точка кипения – Грозный"),
    ("общежитие №2", "Общежитие №2"),
    ("общежитии №2", "Общежитие №2"),
    ("общежитии номер 2", "Общежитие №2"),
    ("второго общежития", "Общежитие №2"),
    ("втором общежитии", "Общежитие №2"),
    ("общаге 2", "Общежитие №2"),
    ("общежитие №1", "Общежитие №1"),
    ("общежитии №1", "Общежитие №1"),
]

# ChSU's Dudaeva building uses hyphenated room numbers.
HYPHEN_ROOM_RE = re.compile(r"^[1-9]\d?[-–—]\d{2}[а-яa-z]?$", re.IGNORECASE)


def resolve_chsu_building(
    text: str,
    explicit_building: Optional[str],
    room: Optional[str],
) -> Optional[str]:
    """Resolve exact ChSU object without merging Korpus 1, Korpus 2, and Library on Sheripova 32."""
    exp = (explicit_building or "").strip()
    exp_low = exp.lower()
    txt_low = (text or "").lower()

    # 1. Exact or unmistakable match on explicit building column first
    if exp:
        for official in OFFICIAL_CHSU_BUILDINGS:
            if exp_low == official.lower():
                return official
        if "столов" in exp_low and "дудаев" in exp_low:
            return "Столовая, б-р Дудаева, 17"
        if "пищеблок" in exp_low or "кишиев" in exp_low or "киевск" in exp_low:
            return "Пищеблок, ул. Субры Кишиевой (Киевская), 33"
        if "библиотек" in exp_low:
            return "Библиотека, ул. А. Шерипова, 32"
        if ("№1" in exp_low or "номер 1" in exp_low or "перв" in exp_low) and "общежит" not in exp_low:
            return "Учебный корпус №1, ул. А. Шерипова, 32"
        if ("№2" in exp_low or "номер 2" in exp_low or "втор" in exp_low) and "общежит" not in exp_low:
            return "Учебный корпус №2, ул. А. Шерипова, 32"
        if "общежит" in exp_low and ("№2" not in exp_low and "№1" not in exp_low):
            return "Общежитие, ул. Льва Яшина, 31"
        if "льва яшина" in exp_low or ("яшина" in exp_low and "агротех" not in exp_low):
            return "Общежитие, ул. Льва Яшина, 31"
        if "дудаев" in exp_low:
            return "Учебный корпус, б-р Дудаева, 17"
        for needle, legacy_canon in LEGACY_BUILDING_ALIASES:
            if needle in exp_low:
                return legacy_canon

    # 2. Infer from free text
    if "пищеблок" in txt_low or "кишиев" in txt_low or "киевск" in txt_low:
        return "Пищеблок, ул. Субры Кишиевой (Киевская), 33"
    if "столов" in txt_low and ("дудаев" in txt_low or "имфит" in txt_low or "очеред" in txt_low or "касс" in txt_low or "кулер" in txt_low or "обед" in txt_low):
        return "Столовая, б-р Дудаева, 17"
    if ("общежит" in txt_low or "общаг" in txt_low) and not any(x in txt_low for x in ("общежитие №2", "общежитии №2", "втором общежитии", "второго общежития", "общаге 2", "общежитие №1", "общежитии №1")):
        return "Общежитие, ул. Льва Яшина, 31"
    if ("яшина" in txt_low) and "агротех" not in txt_low:
        return "Общежитие, ул. Льва Яшина, 31"
    if ("библиотек" in txt_low or "читальн" in txt_low or "вернул учебник" in txt_low or "сдал книгу" in txt_low or "возврат книг" in txt_low or "возврат от" in txt_low) and "электронн" not in txt_low and "лань" not in txt_low and "лани" not in txt_low:
        return "Библиотека, ул. А. Шерипова, 32"
    if re.search(r"\b(?:перв\w+\s+корпус\w*|корпус\w*\s*№?\s*1)\b", txt_low):
        return "Учебный корпус №1, ул. А. Шерипова, 32"
    if re.search(r"\b(?:втор\w+\s+корпус\w*|корпус\w*\s*№?\s*2)\b", txt_low):
        return "Учебный корпус №2, ул. А. Шерипова, 32"
    if "дудаев" in txt_low or "имфит" in txt_low:
        return "Учебный корпус, б-р Дудаева, 17"

    for needle, legacy_canon in LEGACY_BUILDING_ALIASES:
        if needle in txt_low:
            return legacy_canon

    # Unqualified three-digit room numbers are shared across campus buildings.
    if exp:
        return exp
    if room and HYPHEN_ROOM_RE.fullmatch(room):
        return "Учебный корпус, б-р Дудаева, 17"
    return None


# Topic -> (Category, Official v2 Primary Dept, Legacy Fallback Dept, Co-Executor IDs)
TOPIC_REGISTRY: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "safety_elec": ("Безопасность", "D02", "safety_security", ()),
    "conflict_ethics": ("Конфликт интересов", "D10", "ethics_control", ()),
    "wifi_net": ("ИТ", "D12", "it_service", ("D01", "D11")),
    "ucomplex_auth": ("ИТ", "D11", "it_service", ("D01",)),
    "ucomplex_web": ("ИТ", "D11", "it_service", ("D12", "D01")),
    "ucomplex_materials": ("ИТ", "D11", "it_service", ("D03",)),
    "lab_ide": ("ИТ", "D11", "it_service", ("D12",)),
    "projector": ("Оборудование", "D12", "tech_ops", ("D01",)),
    "pc_hw": ("Оборудование", "D12", "tech_ops", ("D01",)),
    "printer": ("Оборудование", "D12", "tech_ops", ()),
    "audio": ("Оборудование", "D12", "tech_ops", ()),
    "schedule_conflict": ("Образовательный процесс", "D03", "academic_office", ("D11",)),
    "room_move": ("Образовательный процесс", "D03", "academic_office", ("D11",)),
    "exam_conflict": ("Образовательный процесс", "D03", "academic_office", ("D11",)),
    "course_materials_missing": ("Образовательный процесс", "D03", "academic_office", ("D11",)),
    "certificate_study": ("Документооборот", "D04", "academic_office", ("D11",)),
    "certificate_grades": ("Документооборот", "D04", "academic_office", ()),
    "transfer_docs": ("Документооборот", "D04", "academic_office", ()),
    "academic_leave": ("Документооборот", "D04", "academic_office", ()),
    "stipend_payout": ("Студенческие услуги", "D13", "student_services", ("D05",)),
    "financial_aid": ("Студенческие услуги", "D05", "student_services", ("D13",)),
    "student_card": ("Студенческие услуги", "D04", "student_services", ()),
    "dorm_water": ("Инфраструктура", "D06", "facilities", ("D02",)),
    "dorm_lighting": ("Инфраструктура", "D06", "facilities", ("D02",)),
    "dorm_repair": ("Инфраструктура", "D06", "facilities", ("D02",)),
    "heating": ("Инфраструктура", "D02", "facilities", ()),
    "lighting": ("Инфраструктура", "D02", "facilities", ()),
    "window_door": ("Инфраструктура", "D02", "facilities", ()),
    "furniture": ("Инфраструктура", "D02", "facilities", ()),
    "roof_leak": ("Инфраструктура", "D02", "facilities", ()),
    "restroom_water": ("Инфраструктура", "D02", "facilities", ()),
    "elevator": ("Инфраструктура", "D02", "facilities", ()),
    "campus_maint": ("Инфраструктура", "D02", "facilities", ()),
    "ebs_lan_error": ("Библиотека и ЭБС", "D07", "academic_office", ("D11",)),
    "ebs_lan_remote": ("Библиотека и ЭБС", "D07", "academic_office", ()),
    "library_return": ("Библиотека и ЭБС", "D07", "academic_office", ("D11",)),
    "library_catalog": ("Библиотека и ЭБС", "D07", "academic_office", ()),
    "canteen_queue": ("Питание", "D09", "student_services", ()),
    "canteen_terminal": ("Питание", "D09", "student_services", ()),
    "canteen_other": ("Питание", "D09", "student_services", ()),
    "conf_reg_error": ("Научная деятельность", "D08", "science_dept", ("D11",)),
    "conf_thesis_dates": ("Научная деятельность", "D08", "science_dept", ()),
    "seminar_confirm": ("Научная деятельность", "D08", "science_dept", ("D11",)),
    "science_other": ("Научная деятельность", "D08", "science_dept", ("D14",)),
    "suggest_study_space": ("Предложения", "D10", "student_services", ("D02",)),
    "suggest_charging": ("Предложения", "D10", "facilities", ("D02",)),
    "suggest_calendar": ("Предложения", "D10", "science_dept", ("D01", "D08")),
    "suggest_projects": ("Предложения", "D14", "science_dept", ("D10", "D08")),
    "suggest_digital": ("Предложения", "D11", "it_service", ("D01",)),
    "suggest_campus": ("Предложения", "D10", "facilities", ("D02",)),
    "general": ("Прочее", "D01", "it_service", ()),
}
