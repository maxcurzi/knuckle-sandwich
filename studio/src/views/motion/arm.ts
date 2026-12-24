/** The arm and the weight on the live joint. The real test arm is used when the model has it; the weight is always ours, because it changes size. */
import * as THREE from "three";
import type { JointScene } from "../../kit";
import { lookStamp } from "./bits";

const colour = (el: Element, k: string) => new THREE.Color(getComputedStyle(el).getPropertyValue(k).trim() || "gray");
export class Arm {
  /** height of the swinging plane, mm */
  z = 60;
  private group = new THREE.Group(); private bar: THREE.Mesh; private weight: THREE.Mesh; private lines: THREE.LineSegments[] = [];
  private skin = { bar: new THREE.MeshStandardMaterial({ roughness: 0.7 }), weight: new THREE.MeshStandardMaterial({ roughness: 0.35, metalness: 0.75 }), line: new THREE.LineBasicMaterial({ transparent: true, opacity: 0.6 }) };
  private kg = -1; private parts = -1; private look = "";
  constructor(readonly s: JointScene, readonly L: number) {
    const shape = new THREE.Shape();
    // a plain link: wide at the hub, narrow at the tip
    shape.absarc(0, 0, 21, Math.PI / 2 + 0.05, -Math.PI / 2 - 0.05, false); shape.absarc(L, 0, 13, -Math.PI / 2 - 0.05, Math.PI / 2 - 0.05, false); shape.closePath();
    const g = new THREE.ExtrudeGeometry(shape, { depth: 7, bevelEnabled: false, curveSegments: 40 });
    this.bar = new THREE.Mesh(g, this.skin.bar); this.weight = new THREE.Mesh(new THREE.CylinderGeometry(5, 5, 5), this.skin.weight);
    for (const m of [this.bar, this.weight]) { m.castShadow = m.receiveShadow = true; m.frustumCulled = false; const l = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 30), this.skin.line); l.frustumCulled = false; this.lines.push(l); this.group.add(m, l); }
    s.extras.add(this.group);
    // the camera has to leave room for the whole circle, not only for the joint
    const own = s.bounds.bind(s);
    s.bounds = () => { const b = own(), c = s.canvas, r = L * (c.clientWidth < c.clientHeight * 1.05 ? 1.58 : 1.4); return b.expandByPoint(new THREE.Vector3(r, r, this.z + 20)).expandByPoint(new THREE.Vector3(-r, -r, 0)); };
  }
  /** Call now and then: follows the model, the theme and the payload. True when the camera should be set again. */
  check(kg: number): boolean {
    let moved = false;
    const n = this.s.nodes, theme = lookStamp();
    if (n.size !== this.parts) {
      this.parts = n.size;
      let top = -Infinity;
      for (const p of n.values()) if (!/test_arm|payload|screws_arm|bench|stand/.test(p.id)) top = Math.max(top, p.box.max.z);
      const real = n.get("part:test_arm");
      this.z = real ? (real.box.min.z + real.box.max.z) / 2 : (Number.isFinite(top) ? top : 60) + 5;
      this.bar.visible = this.lines[0].visible = !real;
      this.s.setVisible((id) => !/^part:(payload|inserts_payload|screws_payload)/.test(id));
      this.group.position.z = this.z - 3.5; this.kg = -1; moved = true;
    }
    if (theme !== this.look) { this.look = theme; const el = this.s.canvas; this.skin.bar.color.copy(colour(el, "--paint-deep")); this.skin.weight.color.copy(colour(el, "--ink-3")).lerp(new THREE.Color("white"), 0.35); this.skin.line.color.copy(colour(el, "--ink")); this.s.invalidate(); }
    if (kg !== this.kg) {
      this.kg = kg;
      // a steel weight of that mass, as thick as it is wide
      const cm3 = (Math.max(kg, 0.004) * 1000) / 7.85, r = 10 * Math.cbrt(cm3 / (2 * Math.PI)), h = 2 * r;
      this.weight.geometry.dispose(); this.lines[1].geometry.dispose();
      this.weight.geometry = new THREE.CylinderGeometry(r, r, h, 48).rotateX(Math.PI / 2).translate(this.L, 0, 7 + h / 2);
      this.lines[1].geometry = new THREE.EdgesGeometry(this.weight.geometry, 30);
      this.weight.visible = this.lines[1].visible = kg > 0.004;
      this.s.invalidate();
    }
    return moved;
  }
  turn(q: number) { this.group.rotation.z = q - Math.PI / 2; }
  dispose() { this.s.extras.remove(this.group); this.group.traverse((o) => { const m = o as THREE.Mesh; if (m.geometry) m.geometry.dispose(); }); Object.values(this.skin).forEach((m) => m.dispose()); }
}
