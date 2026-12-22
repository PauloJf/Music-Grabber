import { lazy, type ComponentType } from "react";

/** Shown when a page's code can't be fetched: offline, or this tab is older than the version now on the server. */
function LoadFailed() {
  return (
    <div className="empty" role="alert">
      <h3>This page couldn't be loaded</h3>
      <p>The app may have been updated since this tab was opened.</p>
      <button className="btn" onClick={() => window.location.reload()}>Reload</button>
    </div>
  );
}

/** A page fetched when it is first opened, for the ones most visits never see. `pick` names it in its module. */
export function lazyPage<M>(load: () => Promise<M>, pick: (m: M) => ComponentType) {
  return lazy(() => load().then((m) => ({ default: pick(m) }), () => ({ default: LoadFailed as ComponentType })));
}
