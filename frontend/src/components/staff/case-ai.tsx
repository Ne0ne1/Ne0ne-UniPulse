import { ArrowUp } from "lucide-react";
import { useRef, useState } from "react";
import { staffError } from "@/lib/staff-api";
import type { CaseAiReply, StaffClient } from "@/lib/staff-api";
import { Feedback } from "./ui";
import { AiWorking, appendSpeech, VoiceInput } from "./voice-input";

type Turn = { question: string; reply?: CaseAiReply; error?: string };
const quickQuestions = ["Суть всех обращений", "Было ли это раньше?", "Что проверить на месте?"];

export function CaseAi({ id, api }: { id: number; api: StaffClient }) {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pending, setPending] = useState(false);
  const lock = useRef(false);

  async function ask(value: string) {
    const text = value.trim();
    if (lock.current || text.length < 2) return;
    lock.current = true;
    setPending(true);
    setQuestion((current) => current.trim() === text ? "" : current);
    setTurns((previous) => [...previous, { question: text }]);

    try {
      const reply = await api.askCaseAi(id, text);
      setTurns((previous) => [...previous.slice(0, -1), { question: text, reply }]);
    } catch (failure) {
      setTurns((previous) => [...previous.slice(0, -1), { question: text, error: staffError(failure) }]);
      setQuestion((current) => current || text);
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return <section className="staff-detail-block staff-case-ai" aria-labelledby="staff-case-ai-title">
    <h2 id="staff-case-ai-title">Спросить ИИ по делу</h2>
    <div className="staff-quick-questions" role="group" aria-label="Быстрые вопросы">
      {quickQuestions.map((prompt) => <button key={prompt} type="button" className="staff-button staff-button--quiet"
        disabled={pending} onClick={() => void ask(prompt)}>{prompt}</button>)}
    </div>
    {turns.length > 0 && <ol className="staff-analyst-chat">
      {turns.map(({ question, reply, error }, index) => <li key={index}>
        <p className="staff-analyst-question">{question}</p>
        {!reply && !error && <AiWorking />}
        {error && <Feedback text={error} />}
        {reply && <div aria-live="polite">
          <p className="staff-analyst-source">{reply.model ? `ИИ · ${reply.model}` : "По материалам дела"}</p>
          <p className="staff-analyst-answer">{reply.answer}</p>
        </div>}
      </li>)}
    </ol>}
    <form className="staff-analyst-form" onSubmit={(event) => {
      event.preventDefault();
      void ask(question);
    }}>
      <div className="staff-voice-field">
        <input aria-label="Вопрос по делу" value={question} onChange={(event) => setQuestion(event.target.value)}
          placeholder="Что сообщают заявители?" maxLength={2000} />
        <VoiceInput label="Продиктовать вопрос по делу" disabled={pending}
          onTranscript={(text) => setQuestion((current) => appendSpeech(current, text, 2000))} />
      </div>
      <button className="staff-button staff-button--primary" type="submit" disabled={pending || question.trim().length < 2} style={{ whiteSpace: "nowrap", flexShrink: 0 }}>
        Спросить <ArrowUp size={16} aria-hidden="true" />
      </button>
    </form>
  </section>;
}
