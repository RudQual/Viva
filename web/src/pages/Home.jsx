import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api';

const LENGTHS = { 3: 'Short, 3 questions', 6: 'Normal, 6 questions', 12: 'Long, 12 questions' };

const Project = ({ project, onDelete, onProblem }) => {
  const navigate = useNavigate();
  const [length, setLength] = useState(6);
  const [starting, setStarting] = useState(false);

  const start = async () => {
    setStarting(true);
    try {
      const { id } = await api(`/projects/${project.id}/interviews`, { method: 'POST', body: { length: Number(length) } });
      navigate(`/interviews/${id}`);
    } catch (error) {
      onProblem(error.message);
      setStarting(false);
    }
  };

  const remove = () => {
    if (window.confirm(`Delete ${project.name} and all interviews about it? This can't be undone.`)) onDelete(project.id);
  };

  return (
    <li className="project">
      <div>
        <h3>{project.name}</h3>
        {project.status === 'reading' && <p>Reading the code...</p>}
        {project.status === 'failed' && <p className="problem">{project.problem}</p>}
        {project.status === 'ready' && (
          <p>
            {project.files} files.
            {project.secrets > 0 && ` ${project.secrets} ${project.secrets === 1 ? 'password or key was' : 'passwords or keys were'} hidden before saving.`}
          </p>
        )}
      </div>
      <div className="actions">
        {project.status === 'ready' && (
          <>
            <select value={length} onChange={(e) => setLength(e.target.value)} aria-label="Length of the interview">
              {Object.entries(LENGTHS).map(([n, name]) => <option key={n} value={n}>{name}</option>)}
            </select>
            <button className="main" onClick={start} disabled={starting}>{starting ? 'Preparing...' : 'Start interview'}</button>
          </>
        )}
        {project.status !== 'reading' && <button className="quiet" onClick={remove}>Delete</button>}
      </div>
    </li>
  );
};

const Home = () => {
  const [projects, setProjects] = useState(null);
  const [interviews, setInterviews] = useState([]);
  const [link, setLink] = useState('');
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [p, i] = await Promise.all([api('/projects'), api('/interviews')]);
      setProjects(p);
      setInterviews(i);
    } catch (error) { setProblem(error.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  // Reading happens in the background, so ask again until it's done
  const reading = projects?.some((p) => p.status === 'reading');
  useEffect(() => {
    if (!reading) return undefined;
    const clock = setInterval(load, 1500);
    return () => clearInterval(clock);
  }, [reading, load]);

  const change = async (path, options) => {
    setBusy(true);
    setProblem('');
    try {
      await api(path, options);
      await load();
      return true;
    } catch (error) {
      setProblem(error.message);
      return false;
    } finally { setBusy(false); }
  };

  const addLink = async (event) => {
    event.preventDefault();
    if (await change('/projects/github', { method: 'POST', body: { link } })) setLink('');
  };
  const addZip = (event) => {
    const body = new FormData();
    body.append('file', event.target.files[0]);
    event.target.value = '';
    change('/projects/zip', { method: 'POST', body });
  };

  if (!projects) return <main className="page">{problem && <p className="problem" role="alert">{problem}</p>}</main>;
  return (
    <main className="page">
      <h1>{projects.length ? 'What do you want to talk about?' : 'Add your first project'}</h1>
      <div className="add">
        <form onSubmit={addLink}>
          <label htmlFor="link">A public project on GitHub</label>
          <div className="row">
            <input id="link" value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://github.com/name/project" required />
            <button className="main" disabled={busy}>Add</button>
          </div>
        </form>
        <div>
          <label htmlFor="zip">Or a zip file with code or notes</label>
          <input id="zip" type="file" accept=".zip" onChange={addZip} disabled={busy} />
        </div>
      </div>
      {problem && <p className="problem" role="alert">{problem}</p>}

      <ul className="list">
        {projects.map((p) => (
          <Project key={p.id} project={p} onProblem={setProblem} onDelete={(id) => change(`/projects/${id}`, { method: 'DELETE' })} />
        ))}
      </ul>

      {interviews.length > 0 && (
        <>
          <h2>Your interviews</h2>
          <ul className="list plain">
            {interviews.map((i) => (
              <li key={i.id}>
                <Link to={`/interviews/${i.id}`}>{i.project}</Link>
                <span>{new Date(i.created_at).toLocaleDateString()}</span>
                <span>{i.finished ? 'Finished' : 'Not finished'}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
};

export default Home;
