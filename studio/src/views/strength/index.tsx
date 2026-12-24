import { lazy } from "react";
import { defineView } from "../define";

export default defineView({ id: "strength", title: "What gives first", layer: "output", order: 1, component: lazy(() => import("./View")) });
