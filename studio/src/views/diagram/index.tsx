import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "diagram", title: "Diagram", layer: "groups", kind: "open", order: 2, component: lazy(() => import("./View")) });
