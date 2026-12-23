import { lazy } from "react";
import { defineView } from "../define";

export default defineView({ id: "electronics", title: "Circuit", layer: "board", order: 1, needs: ["electronics.json"], component: lazy(() => import("./View")) });
