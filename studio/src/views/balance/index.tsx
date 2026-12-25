import { lazy } from "react";
import { defineView } from "../define";

export default defineView({ id: "balance", kind: "robot", title: "On a slope", layer: "motor", order: 1, needs: ["robot.json", "motion.json"], component: lazy(() => import("./View")) });
