import { lazy } from "react";
import { defineView } from "../define";

export default defineView({ id: "mechanics", title: "Gearbox", layer: "reducer", order: 1, needs: ["sizing.json"], component: lazy(() => import("./View")) });
