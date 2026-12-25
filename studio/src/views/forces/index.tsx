import { lazy } from "react";
import { defineView } from "../../kit";
export default defineView({ id: "forces", kind: "robot", title: "What carries it", layer: "output", order: 1, needs: ["robot.json"], component: lazy(() => import("./View")) });
