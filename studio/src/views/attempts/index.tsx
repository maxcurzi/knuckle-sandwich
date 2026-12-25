import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "attempts", title: "Attempts", layer: "cap", kind: "open", order: 3, component: lazy(() => import("./View")) });
