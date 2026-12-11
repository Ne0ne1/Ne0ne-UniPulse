import type { IncidentStatus } from "./mobile-api";

export const buildings = [
  "Учебный корпус №1, ул. А. Шерипова, 32",
  "Учебный корпус №2, ул. А. Шерипова, 32",
  "Учебный корпус, б-р Дудаева, 17",
  "Общежитие, ул. Льва Яшина, 31",
  "Столовая, б-р Дудаева, 17",
  "Пищеблок, ул. Субры Кишиевой (Киевская), 33",
  "Библиотека, ул. А. Шерипова, 32",
];

export const scenarios = [
  { id: "wifi", label: "Рецидив Wi-Fi в 3-21", text: "В ауд. 3-21 на Дудаева опять отвалился Wi-Fi прямо на лекции" },
  { id: "critical", label: "Критично: розетка 3-29", text: "В аудитории 3-29 искрит повреждённая розетка и пахнет гарью" },
  { id: "faq", label: "Справка (FAQ 5 раб. дней)", text: "Как получить справку об обучении и сколько дней её делают?" },
  { id: "canteen", label: "Столовая (условный D09)", text: "В столовой на Дудаева 17 огромная очередь на кассе и холодные блюда" },
  { id: "disputed", label: "Спорный UComplex в 3-21", text: "В кабинете 3-21 не открывается UComplex на паре" },
] as const;

export const demoPhoto = { name: "ucomplex-error.png", url: "/ucomplex-error.png" };

export const statuses: Record<IncidentStatus, string> = {
  detected: "Ожидает проверки",
  routed: "Передано в подразделение",
  accepted: "Принято подразделением",
  in_progress: "В работе",
  verification: "На проверке",
  resolved: "Решено",
  reopened: "Открыто повторно",
};

export function place(room: string | null, building: string | null) {
  const address = building?.replace(/^Учебный корпус, /, "");
  return [room && `Ауд. ${room}`, address].filter(Boolean).join(" · ");
}
