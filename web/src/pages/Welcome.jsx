import { useState } from 'react';
import { api } from '../api';

/** A marked answer, as an example of what this website does. */
const Example = () => (
  <figure className="sheet example">
    <p className="asked">Two servers start the same nightly job. What stops it from running twice?</p>
    <p className="written">
      Every server tries to write its name into the database first. <mark>Only the first one gets the job</mark>, the
      others skip it.
    </p>
    <ul className="points">
      <li className="point full"><b>Only one server gets the lease</b><code>lease.js, line 14</code></li>
      <li className="point missing"><b>The lease ends, in case that server crashes</b><code>lease.js, line 17</code></li>
    </ul>
    <figcaption>An example of a marked answer</figcaption>
  </figure>
);

const Welcome = ({ onLogin }) => {
  const [isNew, setIsNew] = useState(true);
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);

  const send = async (event) => {
    event.preventDefault();
    const { email, password } = Object.fromEntries(new FormData(event.target));
    setBusy(true);
    setProblem('');
    try {
      onLogin(await api(isNew ? '/register' : '/login', { method: 'POST', body: { email, password } }));
    } catch (error) {
      setProblem(error.message);
      setBusy(false);
    }
  };

  return (
    <main className="welcome">
      <section>
        <p className="logo">Viva</p>
        <h1>You built it. Can you explain it?</h1>
        <p className="lead">
          Viva reads your project and asks about it, like an interviewer. It marks every answer with the lines of
          code that prove it.
        </p>
        <form onSubmit={send}>
          <label htmlFor="email">Email</label>
          <input id="email" name="email" type="email" autoComplete="email" required />
          <label htmlFor="password">Password{isNew && ', at least 10 characters'}</label>
          <input id="password" name="password" type="password" required minLength={10} autoComplete={isNew ? 'new-password' : 'current-password'} />
          {problem && <p className="problem" role="alert">{problem}</p>}
          <button className="main" disabled={busy}>{isNew ? 'Create account' : 'Log in'}</button>
          <button type="button" className="quiet" onClick={() => { setIsNew(!isNew); setProblem(''); }}>
            {isNew ? 'I have an account' : 'I need an account'}
          </button>
        </form>
      </section>
      <Example />
    </main>
  );
};

export default Welcome;
