import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "numbers", title: "Numbers", layer: "groups", kind: "open", order: 1, component: lazy(() => import("./View")) });
