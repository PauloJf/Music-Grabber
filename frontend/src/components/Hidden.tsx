import { Link } from "react-router-dom";
import { Skeleton } from "./ui";

/** What you asked not to see again, to take back. */
export default function Hidden({ open, onToggle, name, loading, items }: { open: boolean; onToggle: () => void; name: string; loading: boolean; items?: { id: string; name: string; by?: string; to?: string; show: () => void }[] }) {
  return (
    <>
      <button className="btn quiet sm back" aria-expanded={open} onClick={onToggle}>{open ? `Close ${name.toLowerCase()}` : name}</button>
      {open && loading && <Skeleton rows={2} />}
      {open && items && (items.length === 0 ? <p className="muted">Nothing hidden.</p> : (
        <ul className="list form" style={{ marginTop: 8 }}>{items.map((x) => (
          <li key={x.id} className="row between nowrap" style={{ minHeight: 48 }}>
            <span className="wrap">{x.to ? <Link to={x.to}>{x.name}</Link> : x.name}{x.by && <span className="muted"> by {x.by}</span>}</span>
            <button className="btn sm" aria-label={`Show ${x.name} again`} onClick={x.show}>Show again</button>
          </li>))}</ul>))}
    </>
  );
}
