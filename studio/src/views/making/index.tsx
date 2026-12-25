import { lazy } from "react";
import { defineView } from "../../kit";

export default defineView({ id: "making", title: "Make it", layer: "cap", kind: "open", order: 1, needs: ["making.json"], component: lazy(() => import("./View")) });
