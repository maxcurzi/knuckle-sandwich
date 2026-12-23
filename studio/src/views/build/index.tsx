import { lazy } from "react";
import { defineView } from "../define";

export default defineView({ id: "build", title: "Build it", layer: "cap", order: 1, component: lazy(() => import("./View")) });
