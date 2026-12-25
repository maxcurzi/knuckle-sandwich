import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "battery", kind: "robot", title: "Two hours of battery", layer: "board", order: 1, needs: ["robot.json"], component: lazy(() => import("./View")) });
