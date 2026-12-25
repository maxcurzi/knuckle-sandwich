import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "aim", kind: "robot", title: "Hit or miss", layer: "bay", order: 1, needs: ["robot.json"], component: lazy(() => import("./View")) });
