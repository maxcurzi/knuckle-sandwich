/** Reads a 3D model by its address. Hosts that serve only text and pictures refuse .glb files; there the same bytes travel as JSON, {"glb": "<base64>"},
 *  and the manifest's file table names that file instead. */
import { GLTFLoader, type GLTF } from "three/addons/loaders/GLTFLoader.js";

export async function readGlb(url: string): Promise<GLTF> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`The 3D model did not load (${r.status}).`);
  let bytes = await r.arrayBuffer();
  if (new Uint8Array(bytes, 0, 1)[0] === 123 /* { */) {
    const { glb } = JSON.parse(new TextDecoder().decode(bytes)) as { glb?: string };
    if (glb) bytes = Uint8Array.from(atob(glb), (c) => c.charCodeAt(0)).buffer;
  }
  return new GLTFLoader().parseAsync(bytes, "");
}
