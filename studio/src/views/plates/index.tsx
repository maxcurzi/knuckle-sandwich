import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "plates", title: "Print and buy", layer: "cap", kind: "robot", order: 1, needs: ["plates.json", "shopping.json"], component: lazy(() => import("./View")) });
