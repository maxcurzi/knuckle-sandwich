import { lazy } from "react";
import { defineView } from "../define";

/** The arm-and-payload layer opens the same live joint as Control. */
export default defineView({ id: "swing", title: "Live joint", layer: "load", needs: ["plant.json"], component: lazy(() => import("../motion/View")) });
