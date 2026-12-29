import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api';
import AnswerBox from '../parts/AnswerBox';
import Marked from '../parts/Marked';
import Report from '../parts/Report';

const LEVELS = ['', 'Easy', 'Basic', 'Medium', 'Hard', 'Very hard'];

const readAloud = (text) => {
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
};

const Interview = () => {
  const { id } = useParams();
  const [interview, setInterview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const asked = useRef(false);

  const load = useCallback(async (path = '', options) => {
    setBusy(true);
    setProblem('');
    try {
      const data = await api(`/interviews/${id}${path}`, options);
      setInterview(data);
      return data;
    } catch (error) {
      setProblem(error.message);
      return null;
    } finally { setBusy(false); }
  }, [id]);

  const next = useCallback(() => load('/next', { method: 'POST' }), [load]);

  useEffect(() => {
    if (asked.current) return; // React runs effects twice while developing
    asked.current = true;
    load().then((data) => { if (data && !data.questions.length) next(); });
    return () => window.speechSynthesis?.cancel();
  }, [load, next]);

  const question = interview?.questions.at(-1);

  // Another tab, or a reload while marking: look again until it's done
  useEffect(() => {
    if (question?.state !== 'marking' || busy) return undefined;
    const clock = setTimeout(() => load(), 2000);
    return () => clearTimeout(clock);
  }, [question, busy, load]);

  if (!interview) return <main className="page">{problem ? <p className="problem" role="alert">{problem}</p> : <p role="status">Opening...</p>}</main>;

  const answer = (text) => load('/answer', { method: 'POST', body: { position: question.position, text } });
  const { finished, length, topics, questions, project } = interview;

  if (finished) {
    return (
      <main className="page">
        <p className="about">{project.name}</p>
        <Report interview={interview} />
        <h2>All questions</h2>
        {questions.map((q) => (
          <details key={q.position} className="sheet">
            <summary><span>{q.text}</span><b>{Math.round(q.mark * 100)}%</b></summary>
            <Marked question={q} />
          </details>
        ))}
        <p><Link to="/" className="button main">Back to your projects</Link></p>
      </main>
    );
  }

  return (
    <main className="page">
      <p className="about">{project.name}</p>
      <ol className="steps" aria-label={`Question ${Math.max(1, questions.length)} of ${length}`}>
        {Array.from({ length }, (_, i) => {
          const mark = questions[i]?.mark;
          return <li key={i} className={i === questions.length - 1 ? 'now' : ''}><div style={{ width: `${(mark ?? 0) * 100}%` }} /></li>;
        })}
      </ol>

      {question && (
        <article className="sheet" key={question.position}>
          <p className="kind">{topics[question.topic].name}. {LEVELS[question.level]}.</p>
          <h1 className="asked">{question.text}</h1>
          {window.speechSynthesis && <button className="quiet" onClick={() => readAloud(question.text)}>Read aloud</button>}
          {question.state === 'asked' && <AnswerBox id={`${id}-${question.position}-1`} label="Your answer" giveUp="I don't know" busy={busy} onSend={answer} />}
          {question.state === 'marking' && <p role="status">Marking...</p>}
          {['follow_up', 'done'].includes(question.state) && <Marked question={question} />}
          {question.state === 'follow_up' && (
            <>
              <h2 className="asked">{question.follow_up}</h2>
              <AnswerBox id={`${id}-${question.position}-2`} label="Add to your answer. What you add now counts half." giveUp="Skip" busy={busy} onSend={answer} />
            </>
          )}
        </article>
      )}
      {problem && <p className="problem" role="alert">{problem}</p>}
      {(!question || question.state === 'done') && (busy
        ? <p role="status">Thinking of a question...</p>
        : <button className="main" onClick={next}>{question ? 'Next question' : 'Try again'}</button>)}
    </main>
  );
};

export default Interview;
