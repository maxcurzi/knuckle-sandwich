import { lazy } from "react";
import { defineView } from "../define";

export default defineView({ id: "hardware", title: "Real joint", layer: "bay", order: 30, component: lazy(() => import("./View")) });
