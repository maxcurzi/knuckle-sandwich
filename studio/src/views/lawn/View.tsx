/** Two hours on the grass: one simulated outing to watch, the same two hours on other lawns, and what stays behind on the floor. */
import { useEffect, useState } from "react";
import { LayerFails, useArtifact, useRobot, type Lawn, type Replay } from "../../kit";
import { whenStill } from "../../skins/engine/stillness";
import { Floor } from "./Floor";
import { Lawns } from "./Lawns";
import { Outing } from "./Outing";
import { Tape } from "./tape";
import "./lw.css";

export default function View() {
  const { D, error } = useRobot(), lawn = useArtifact<Lawn>("lawn.json"), film = useArtifact<Replay>("replay.json"), [S, setS] = useState<Tape | null>(null);
  // reading the path takes a moment: not in the middle of a page change
  useEffect(() => { if (!D || !lawn.data || !film.data) return; const P = film.data, L = lawn.data; return whenStill(() => setS(new Tape(P, D, L))); }, [D, lawn.data, film.data]);
  const bad = error || lawn.error || film.error;
  if (!lawn.data || bad) return <p className="k-note">{bad || "Loading…"}</p>;
  return (
    <div className="page">
      {S ? <Outing S={S} key={S.P.seed} /> : <div className="lw-wait"><p className="k-note">Rolling out the lawn…</p></div>}
      <LayerFails layer="reducer" />
      <Lawns lawn={lawn.data} />
      <Floor lawn={lawn.data} />
    </div>
  );
}
