/** A living parts list of the studio kit for people who build views: open #/<design>/<variant>/kit. Not linked from anywhere. */
import { lazy } from "react";
import { defineView } from "../define";

export default defineView({ id: "kit", title: "Kit", layer: null, component: lazy(() => import("./Kit")) });
