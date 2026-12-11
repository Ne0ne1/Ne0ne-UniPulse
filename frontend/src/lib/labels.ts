import type { ActorRole, IncidentStatus, IntentType, LLMMode, PriorityLevel, RagSource } from "./types";

export const intentLabels: Record<IntentType, string> = {
  incident: "Инцидент",
  faq: "FAQ (справка)",
  process_delay: "Задержка процесса",
  suggestion: "Предложение",
};

export const statusLabels: Record<IncidentStatus, string> = {
  detected: "Выявлено",
  routed: "Передано",
  accepted: "Принято",
  in_progress: "В работе",
  verification: "На проверке",
  resolved: "Решено",
  reopened: "Открыто повторно",
};

export const priorityLabels: Record<PriorityLevel, string> = {
  critical: "CRITICAL",
  high: "Высокий",
  medium: "Средний",
  low: "Низкий",
};

export const modeLabels: Record<LLMMode, string> = {
  local_fallback: "Локальный ИИ",
  gemini: "Gemini",
  ollama: "Ollama",
  openai_compat: "Совместимый с OpenAI",
};

export const roleLabels: Record<ActorRole, string> = {
  staff: "Сотрудник",
  student: "Студент",
  executive: "Руководитель",
  system: "Система",
};

export const authorRoleLabels: Readonly<Partial<Record<string, string>>> = {
  student: "Студент",
  teacher: "Преподаватель",
  staff: "Сотрудник",
};

export const channelLabels: Readonly<Partial<Record<string, string>>> = {
  mobile_form: "Мобильный UComplex",
  web_form: "Веб-форма",
  email: "Эл. почта",
  staff_intake: "Приём сотрудника",
  ucomplex_widget: "Виджет UComplex",
  csv: "Импорт CSV",
};

export const sourceLabels: Record<RagSource["source_type"], string> = {
  regulation: "Регламент",
  past_incident: "Прошлый инцидент",
  faq: "Справка",
};

export const eventLabels: Record<string, string> = {
  import: "Импортировано",
  import_update: "Группа дополнена при импорте",
  confirm: "Подтверждено",
  route: "Передано в подразделение",
  split_appeal: "Обращение отделено",
  merge_into: "Проблемы объединены",
  status_change: "Статус изменён",
  reopen: "Открыто повторно",
  escalate: "Приоритет повышен",
  notify_email: "Создано Email-уведомление",
  sla_escalation: "Эскалация по SLA",
  clarification: "Получено уточнение",
  clarify: "Получено уточнение",
  clarification_split: "Выделено после уточнения",
  appeal_intake: "Добавлено обращение из UComplex",
  appeal_joined: "Подтверждение актуальности (+1)",
};

export function percent(value: number) {
  return `${Math.round(value * 100)}%`;
}

export function dateLabel(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}:\d{2})/.exec(value);
  return match ? `${match[3]}.${match[2]}.${match[1]} · ${match[4]}` : value;
}
