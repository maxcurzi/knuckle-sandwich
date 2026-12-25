import { lazy } from "react";
import { defineView } from "../define";

export default defineView({ id: "pull", title: "Pull a weed", kind: "robot", layer: "load", order: 1, needs: ["robot.json", "motion.json"], component: lazy(() => import("./View")) });
