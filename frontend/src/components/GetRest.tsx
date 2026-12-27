import { useState } from "react";
import { useQueueing } from "../lib/queueing";
import { Down } from "./icons";

/** Download what is missing of an album without opening it. The server skips the songs you have. */
export default function GetRest({ id, title, missing, whole }: { id: string; title: string; missing: number | null; whole?: boolean }) {
  const { queueAlbum, pending } = useQueueing();
  const [sent, setSent] = useState(false);
  if (missing === 0) return null;
  if (sent) return <span className="small muted">On its way</span>;
  return (
    <button className={"btn sm dl"} disabled={pending.has(`album:${id}`)} aria-label={whole ? `Download ${title}` : `Download what is missing of ${title}`}
      onClick={() => queueAlbum(id, title).then((r) => { if (r) setSent(true); })}><Down />{whole ? "Download" : missing ? `${missing} missing` : "What is missing"}</button>
  );
}
