import { useState } from 'react';
import { cutAnswer } from '../highlight';

const NAMES = { full: 'Yes', partly: 'Partly', missing: 'Missing', wrong: 'Not right' };

const Code = ({ proof }) => (
  <figure className="proof">
    <figcaption>{proof.path}</figcaption>
    <pre>{proof.text.split('\n').map((line, i) => <div key={i}><i>{proof.start + i}</i>{line || ' '}</div>)}</pre>
  </figure>
);

/** An answer that was marked: the words that counted, and the lines of code that prove each point. */
const Marked = ({ question }) => {
  const [active, setActive] = useState(null); // the point the mouse is on
  const hidden = question.points.filter((p) => !p.text).length;

  return (
    <div className="marked">
      {question.answers.map((answer, i) => (
        <p key={i} className="written">
          {answer.trim() ? cutAnswer(answer, question.points).map((piece, n) => (piece.points.length ? (
            <mark
              key={n}
              className={piece.points.includes(active) ? 'active' : ''}
              data-verdict={question.points[piece.points[0]].verdict}
            >
              {piece.text}
            </mark>
          ) : piece.text)) : <em>{i ? 'No second answer' : 'No answer'}</em>}
        </p>
      ))}
      <ul className="points">
        {question.points.map((point, i) => point.text && (
          <li key={i} className={`point ${point.verdict}`} onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(null)}>
            <span className="verdict">{NAMES[point.verdict]}{point.hinted && point.verdict !== 'missing' ? ', with help' : ''}</span>
            <b>{point.text}</b>
            {point.note && <p>{point.note}</p>}
            <Code proof={point.proof} />
          </li>
        ))}
        {hidden > 0 && <li className="point hidden">{hidden === 1 ? 'One more thing is' : `${hidden} more things are`} not complete yet.</li>}
      </ul>
    </div>
  );
};

export default Marked;
