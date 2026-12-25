import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "program", title: "Program", layer: "cap", kind: "open", order: 2, component: lazy(() => import("./View")) });
