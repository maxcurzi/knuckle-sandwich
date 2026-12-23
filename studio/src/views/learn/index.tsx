import { lazy } from "react";
import { defineView } from "../../kit";
export default defineView({ id: "learn", title: "Arena", layer: "bay", order: 1, needs: ["plant.json"], component: lazy(() => import("./View")) });
