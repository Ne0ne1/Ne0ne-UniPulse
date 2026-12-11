# TASK.md — Active Task `T13`: Restore Original `T03` UComplex Design + Separate UniPulse Button & Clean ChatGPT-Style Input

> Overwritten in place by Antigravity. Never create extra `.md` files.
> Read `AGENTS.md` and `STATE.md` first. Execute ONLY `T13` within `Allowed Scope`.

## Context & Exact Visual Reference
- The user wants the **EXACT original `T03` UComplex design** restored on `/ucomplex` — NOT the custom rebuilt layout in `components/iphone/portal.tsx`.
- The exact original `T03` UComplex implementation is preserved in git commit **`1622687`**:
  - Inspect it via:
    - `git show 1622687:frontend/src/components/ucomplex-demo.tsx`
    - `git show 1622687:frontend/src/app/globals.css` (search for `.ucomplex`, `.uc-`, `.widget-` classes)
- Keep the **separate UniPulse assistant button** inside that original UComplex UI, and when clicked, open the **clean ChatGPT-style composer**:
  - Single textarea with bottom-inside bar containing ONLY:
    - Real **Attach photo** button (`<Paperclip />`, native file picker — NO "Демо-фото")
    - Real **Microphone** button (`<Mic />`, real browser Web Speech API — NO "Демо-голос")
    - Circular **Send** button (`<ArrowUp />`)
  - Below the input box: ONLY the **«Анонимно»** toggle switch + clean email notification note (*"Уточнения и статус решения придут на вашу почту"*).
  - **ZERO clutter**: no helper chips ("Как получить справку...", "Запах гари..."), no "Дополнительно (необязательно)" dropdown, no demo scenario pills, no Split-graph / EvidenceGraph.

## Allowed Scope (ONLY these files)
- `frontend/src/app/ucomplex/page.tsx`
- `frontend/src/components/ucomplex-demo.tsx`
- `frontend/src/components/iphone/composer.tsx`
- `frontend/src/components/iphone/my-appeals.tsx`
- `frontend/src/components/iphone/mobile-api.ts`
- `frontend/src/components/iphone/mobile-session.ts`
- `frontend/src/app/mobile-ucomplex.css`
- `frontend/src/app/globals.css` (only UComplex/widget styles if needed)

**FORBIDDEN in T13:** Do NOT modify `backend/**`, `data/**`, `frontend/src/app/page.tsx`, `frontend/src/components/workspace.tsx`, `frontend/src/components/incident-card.tsx`, or `frontend/src/components/executive-dashboard.tsx`.

## Exact Requirements
1. **Restore exact `T03` UComplex visual layout (`git show 1622687:frontend/src/components/ucomplex-demo.tsx`):**
   - Bring back the exact original UComplex visual design (layout, colors, sidebar/tabs, events, disciplines, certificates, grades, authentic look) from `1622687` on `/ucomplex`.
   - Keep it responsive and crisp (looks great both on desktop and mobile/iPhone viewport).
2. **Separate UniPulse Bot Button:**
   - Keep the clear separate **UniPulse** button in UComplex that opens our AI assistant drawer/modal/panel.
3. **Clean ChatGPT-Style Assistant Inside UniPulse:**
   - Reuse the clean `Composer` (`frontend/src/components/iphone/composer.tsx`): single textarea + paperclip (real photo) + microphone (real Web Speech API) + send button + «Анонимно» switch + email note.
   - Connect to the existing v2 backend endpoints (`/api/appeals/preview`, `/api/appeals/intake`, `/api/incidents/{id}/join`, `/api/incidents/{id}?role=student`).
   - No demo buttons, no helper suggestion chips, no "Дополнительно" building selector, no graph.

## Verification Commands
```bash
cd frontend && ./node_modules/.bin/tsc --noEmit && npm run lint && npm run build -- --webpack
```

## Handoff
- Restored the `1622687` UComplex portal on `/ucomplex`; UniPulse opens as an in-app screen, inside the phone preview on desktop and full-width on mobile.
- Composer uses a native image picker, Web Speech API, anonymous switch and email note. The existing intake API receives the attachment filename.
- Preview, intake, explicit +1 confirmation and student status are wired to the existing endpoints.
- Passed `cd frontend && ./node_modules/.bin/tsc --noEmit && npm run lint && npm run build -- --webpack`.
- Restarted Next.js on localhost:3000. Chromium passed phone preview and 320/393 px layouts, return navigation, and submission with mocked API and speech recognition.
