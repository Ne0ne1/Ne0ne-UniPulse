# TASK.md — Active Task `T12`: Authentic `ucomplex.org` Inside iPhone 17 Pro, Wave Dates, Role-Safe Mobile API & Split-Graph Polish

> Overwritten in place by Antigravity. Never create extra `.md` files.
> Read `AGENTS.md` and `STATE.md` first. Execute ONLY `T12` within `Allowed Scope`.

## Target Jury Criteria
- **Актуальность и интеграция с ЧГУ (15 баллов):** узнаваемый аутентичный визуал `ucomplex.org` внутри iPhone 17 Pro (`393×852`) на `/ucomplex` (фирменная синяя шапка, лента протоколов «События», «Дисциплины», заказ «Справки», «Успеваемость» + нативный «Помощник UniPulse ЧГУ» и «Пульс кампуса» с датами волн).
- **UX/UI и приватность 152-ФЗ (5+5 баллов):** убрать двойные стрелки в `<select>`, перестать запрашивать `role=staff` со студенческого `/ucomplex` (использовать `role=student` внутри телефона и `role=executive` только для внешнего Split-графа жюри), отполировать Split-экран с живым графом ИИ.

## Allowed Scope (ONLY these files)
- `frontend/src/components/ucomplex-demo.tsx`
- `frontend/src/components/iphone/portal.tsx`
- `frontend/src/components/iphone/phone-shell.tsx`
- `frontend/src/components/iphone/campus-pulse.tsx`
- `frontend/src/components/iphone/composer.tsx`
- `frontend/src/components/iphone/my-appeals.tsx`
- `frontend/src/components/iphone/live-split-graph.tsx`
- `frontend/src/components/iphone/mobile-api.ts`
- `frontend/src/components/iphone/mobile-session.ts`
- `frontend/src/app/mobile-ucomplex.css`

**FORBIDDEN in T12:** Do NOT modify `backend/**`, `data/**`, `frontend/src/app/page.tsx`, `frontend/src/components/workspace.tsx`, `frontend/src/components/queue.tsx`, `frontend/src/components/incident-card.tsx`, or `frontend/src/components/executive-dashboard.tsx`.

## Exact Requirements

### 1. Authentic `ucomplex.org` Visual Fidelity Inside iPhone 17 Pro (`portal.tsx`, `phone-shell.tsx`, `mobile-ucomplex.css`)
- Refine the `ucomplex.org` styling inside the `393×852` iPhone 17 Pro shell so it immediately reads as authentic **UComplex ЧГУ**:
  - Classic UComplex blue header banner (`#1976d2` → `#0288d1` gradient, crisp white title, clean active subtab underline/pill for `События`, `Дисциплины`, `Справки`, `Успеваемость`).
  - Crisp white feed/list rows with subtle `#e5ebf1` dividers, clean circular initials avatars, readable typography, and zero clipped text inside the 393px viewport.
  - Keep the embedded **Помощник UniPulse ЧГУ** entry card and pending dispute prompt card integrated naturally at the top of `События`, plus the certificate form (`Отправить заказ` cyan button + 5-day ChSU regulation note + one-tap delay report) and `Успеваемость` grade circles.
- **Fix double chevron on all `<select>` elements:**
  - Ensure `.um-role select` (in `RolePicker`), `.um-uc-cert-field select` (in `Portal`), and any `<select>` in `Composer` have `appearance: none; -webkit-appearance: none; -moz-appearance: none;` and clean padding-right so macOS/Chrome/Safari never render a native arrow next to the Lucide `<ChevronDown />` icon!

### 2. Wave Dates in Campus Pulse (`campus-pulse.tsx`, `mobile-api.ts`, `mobile-ucomplex.css`)
- Add `time_window_label?: string;` to `CampusPulseItem` in `mobile-api.ts`.
- In `PulseCard` (`campus-pulse.tsx`): display `item.time_window_label` cleanly (with `<Clock3 size={13} />`) when non-empty so students and jury see the exact wave date & window (e.g. `08.12 · 28 обр. за 2.5 ч`) alongside location and confirmation count.

### 3. Role-Safe Mobile API — Zero `role=staff` Calls (`mobile-api.ts`, `ucomplex-demo.tsx`, `mobile-session.ts`, `my-appeals.tsx`)
- Remove `/incidents/${id}?role=staff` from `mobile-api.ts` completely!
- Split into two explicit, role-safe endpoints:
  1. `studentIncident(id, signal)` → `GET /api/incidents/${id}?role=student&follow_merge=true` — used whenever the phone tracks student ticket status (`MyAppeals` / normal phone mode). Uses the safe public metadata added in `T10` (`status`, `title`, `category`, `priority`, `appeal_count`, `building`, `room`, `time_window_label`, `recommended_department_name`).
  2. `graphIncident(id, signal)` → `GET /api/incidents/${id}?role=executive&follow_merge=true` — used ONLY when the jury enables **Split-экран · Живой граф ИИ** (`split === true`) outside the phone, returning the redacted `graph` while keeping all anonymous/sensitive appeal texts completely hidden!
- Ensure `updateTrackedAppeals` in `mobile-session.ts` handles both `role=student` and `role=executive` payloads cleanly (never overwriting a non-empty tracked title with `"Обращение"` unless appropriate, and safely handling empty `appeals` array).

### 4. Polish Split-Screen Live Graph (`live-split-graph.tsx`, `ucomplex-demo.tsx`, `mobile-ucomplex.css`)
- Polish the Split-экран desktop layout (`data-split="true"`):
  - Balanced side-by-side layout: iPhone 17 Pro (`393px`) on the left + `LiveSplitGraph` panel on the right matching the phone's visual height (`~820–852px`), zero horizontal page overflow, responsive vertical stack on narrow viewports (`< 1040px`).
  - Clean `um-graph-canvas` height (`min-height: 460px; flex: 1;`), crisp `D01–D14` department node badge, readable edge labels, and clean node inspector overlay that never blocks the footer link (`Открыть в кабинете сотрудника`).
  - Keep the top `um-toolbar` (mode toggle + 5 demo scenario pills) compact, single/two-row max, and visually aligned with the standalone `/ucomplex` top bar.

## Verification Commands
```bash
cd frontend && ./node_modules/.bin/tsc --noEmit && npm run lint && npm run build
```

## Handoff
- Restored the earlier project demo’s UComplex layout in the 393×852 handset, with a link to the official portal, a blue header, protocol feed, certificate form, and grade circles.
- Campus Pulse displays wave dates; the role, certificate, and composer selects each use one arrow. The external graph stacks below 1040 px and shows department codes.
- Mobile status uses `role=student`; only the external graph uses `role=executive`. The existing clarification POST still returns a staff-shaped payload; the mobile client keeps only a small receipt.
- Playwright passed the portal and certificate flow, all three select arrows, the 08.12 wave, student +1, anonymous graph masking, responsive split, and #002 clarification.
- `cd frontend && ./node_modules/.bin/tsc --noEmit && npm run lint && npm run build -- --webpack` passed. The same chain with default Turbopack was blocked when its CSS worker tried to bind a local port.
