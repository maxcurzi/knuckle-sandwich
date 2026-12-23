import { lazy } from "react";
import { defineView } from "../../kit";
export default defineView({ id: "motion", title: "Live joint", layer: "motor", order: 1, needs: ["plant.json"], component: lazy(() => import("./View")) });
