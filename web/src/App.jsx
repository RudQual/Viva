import { useEffect, useState } from 'react';
import { Link, Navigate, Route, Routes } from 'react-router-dom';
import { api } from './api';
import Home from './pages/Home';
import Interview from './pages/Interview';
import Welcome from './pages/Welcome';

const App = () => {
  const [me, setMe] = useState(undefined); // undefined: not known yet, null: nobody
  const [problem, setProblem] = useState('');

  useEffect(() => {
    api('/me').then(setMe, (error) => (error.status === 401 ? setMe(null) : setProblem(error.message)));
  }, []);

  if (problem) return <p className="page problem" role="alert">{problem}</p>;
  if (me === undefined) return null;
  if (!me) return <Welcome onLogin={setMe} />;

  const logOut = () => api('/logout', { method: 'POST' }).finally(() => setMe(null));
  return (
    <>
      <header className="top">
        <Link to="/" className="logo">Viva</Link>
        <span className="who">{me.email}</span>
        <button className="quiet" onClick={logOut}>Log out</button>
      </header>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/interviews/:id" element={<Interview />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  );
};

export default App;
