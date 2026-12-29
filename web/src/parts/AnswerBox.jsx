import { useEffect, useRef, useState } from 'react';

const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const MOST = 4000; // the server's limit

/** Where an answer is written or spoken. The text survives a reload. */
const AnswerBox = ({ id, label, busy, giveUp, onSend }) => {
  const [text, setText] = useState(() => sessionStorage.getItem(id) || '');
  const [listening, setListening] = useState(false);
  const recognition = useRef(null);
  const box = useRef(null);

  useEffect(() => { sessionStorage.setItem(id, text); }, [id, text]);
  useEffect(() => {
    box.current?.focus({ preventScroll: true });
    return () => recognition.current?.abort();
  }, []);

  const speak = () => {
    if (listening) { recognition.current.stop(); return; }
    const r = new Recognition();
    r.lang = navigator.language || 'en-US';
    r.continuous = true;
    r.onresult = (event) => {
      const said = [...event.results].slice(event.resultIndex).filter((x) => x.isFinal).map((x) => x[0].transcript.trim());
      if (said.length) setText((t) => [t.trim(), ...said].filter(Boolean).join(' ').slice(0, MOST));
    };
    r.onend = () => setListening(false);
    recognition.current = r;
    r.start();
    setListening(true);
  };

  const send = async (answer) => {
    recognition.current?.stop();
    if (await onSend(answer)) sessionStorage.removeItem(id);
  };

  return (
    <form className="answer" onSubmit={(e) => { e.preventDefault(); send(text); }}>
      <label htmlFor={id}>{label}</label>
      <textarea
        id={id} ref={box} value={text} maxLength={MOST} rows={6} disabled={busy}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && text.trim()) send(text); }}
      />
      <div className="actions">
        <button className="main" disabled={busy || !text.trim()}>{busy ? 'Marking...' : 'Hand in'}</button>
        {Recognition && (
          <button type="button" aria-pressed={listening} disabled={busy} onClick={speak} title="Your browser may send your voice to its maker to turn it into text">
            {listening ? 'Stop speaking' : 'Speak instead'}
          </button>
        )}
        <button type="button" className="quiet" disabled={busy} onClick={() => send('')}>{giveUp}</button>
      </div>
    </form>
  );
};

export default AnswerBox;
