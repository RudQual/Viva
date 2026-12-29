const WORDS = ['at the start', 'knows what the parts do', 'can explain how it works', 'knows why it is built this way', 'thinks about special cases', 'could design it for many more users'];

const Report = ({ interview }) => {
  const { level, unsure, topics, questions } = interview;
  const open = questions.flatMap((q) => q.points.filter((p) => p.verdict !== 'full'));
  const asked = topics.filter((t) => t.questions > 0).sort((a, b) => a.level - b.level);
  return (
    <section className="report">
      <div className="result">
        <p className="number">{level.toFixed(1)}<small> of 5</small></p>
        <div>
          <h1>Your level: {WORDS[Math.floor(level)]}</h1>
          <p>
            After {questions.length} questions the real level is probably between {Math.max(0, level - unsure).toFixed(1)} and {Math.min(5, level + unsure).toFixed(1)}.
            More questions make this more exact.
          </p>
        </div>
      </div>
      <ul className="bars" aria-label="Level for each topic">
        {asked.map((t) => (
          <li key={t.name}>
            <span>{t.name}</span>
            <div className="bar"><div style={{ width: `${t.level * 20}%` }} /></div>
            <b>{t.level.toFixed(1)}</b>
          </li>
        ))}
      </ul>
      {open.length > 0 && (
        <>
          <h2>Read this again before a real interview</h2>
          <ul className="study">
            {open.map((p, i) => <li key={i}><b>{p.text}</b> <code>{p.proof.path}, line {p.proof.start}</code></li>)}
          </ul>
        </>
      )}
    </section>
  );
};

export default Report;
