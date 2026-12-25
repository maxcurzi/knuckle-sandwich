/** The robot itself on the slope, with the line straight down from its centre of gravity. */
import { memo, useCallback, useEffect, useRef, type RefObject } from "react";
import { JointStage, Motion, useLookKey, type JointScene, type MotionFile, type RobotData, type RobotModel, type StageControl } from "../../kit";
import { Tilt, type Setting } from "./tilt";

const CONTROLS: StageControl[] = ["xray", "zoom"], CALM = () => "none" as const, NOTHING: never[] = [];
export const TiltStage = memo(function TiltStage({ D, R, file, set, rig, ready, onReady, onMast }: { D: RobotData; R: RobotModel; file: MotionFile; set: Setting; rig: RefObject<Tilt | null>; /** the model is there and `rig` can move it */ ready: boolean; onReady: (on: boolean) => void; onMast: (at: [number, number]) => void }) {
  const now = useRef(set), look = useLookKey(), label = useRef<HTMLSpanElement>(null);
  now.current = set;
  const loaded = useCallback((s: JointScene) => {
    const t = (rig.current = new Tilt(s, new Motion(file), R, D, now.current)), box = s.nodes.get("part:antenna")?.box;
    if (box) onMast([(box.min.x + box.max.x) / 2, (box.min.y + box.max.y) / 2]);
    s.closeUp([98, 0, 120], 282, [0.14, -1, 0.32]);
    const say = () => { const e = label.current; if (!e) return; const p = s.project(t.centre), wide = e.offsetWidth, room = e.parentElement!.clientWidth; e.style.transform = `translate(${Math.round(p.x + 16 + wide > room - 4 ? p.x - 14 - wide : p.x + 16)}px, ${Math.round(p.y - 26)}px)`; };
    s.onDraw.add(say); onReady(true);
    return () => { s.onDraw.delete(say); t.dispose(); rig.current = null; onReady(false); };
  }, [D, R, file, rig, onReady, onMast]);
  useEffect(() => { rig.current?.set(set); }, [set, ready]);
  useEffect(() => { rig.current?.colours(); }, [look, ready]);
  return (
    <div className="ba-stage">
      <JointStage explode={0} controls={CONTROLS} onLoaded={loaded} tones={CALM} extra={NOTHING} label="The robot on a sloping piece of lawn">
        <span className="ba-tag" ref={label} hidden={!ready}>centre of gravity</span>
      </JointStage>
    </div>
  );
});
