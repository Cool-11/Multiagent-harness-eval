import { Monitor, Plus, Search } from 'lucide-react';
import { Link, Route, Routes, useNavigate, useParams } from 'react-router-dom';
import { Results } from './Results';
import { Create } from './Create';

function Lookup() {
  const navigate = useNavigate();
  return <form className="lookup line" onSubmit={event => {
    event.preventDefault();
    const id = String(new FormData(event.currentTarget).get('id')).trim();
    if (id) navigate('/experiments/' + encodeURIComponent(id));
  }}>
    <Search />
    <input type="text" name="id" required aria-label="实验 ID" placeholder="粘贴实验 ID" />
    <button>打开实验</button>
  </form>;
}

function ExperimentPage() {
  const id = useParams().id!.toLowerCase();
  return <Results key={id} id={id} />;
}

export function App() {
  return <>
    <header><div className="shell between">
      <div className="line">
        <Link className="brand line" to="/">
          <svg viewBox="0 0 26 26" aria-hidden="true">
            <rect width="26" height="26" fill="#5648df" rx="7" />
            <path d="M5 16l4-7 4 8 4-8 4 7" fill="none" stroke="white" strokeLinejoin="round" strokeLinecap="round" strokeWidth="2.3" />
          </svg>Harness Eval
        </Link>
        <span className="env line muted"><Monitor />本地模拟</span>
      </div>
      <Routes>
        <Route path="/" element={<Lookup />} />
        <Route path="*" element={<Link className="action primary" to="/"><Plus />新建实验</Link>} />
      </Routes>
    </div></header>
    <main className="shell">
      <Routes>
        <Route path="/" element={<Create />} />
        <Route path="/experiments/:id" element={<ExperimentPage />} />
        <Route path="*" element={<Link to="/">页面不存在，返回首页</Link>} />
      </Routes>
    </main>
  </>;
}
