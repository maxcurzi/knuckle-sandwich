within;
model DryFriction "Coulomb friction that really sticks: sliding forward, sliding backward or locked, switched by events"
  input Real w "sliding speed (rad/s)";
  input Real f "friction torque available at this speed (N.m)";
  input Real f0 "friction torque available at standstill (N.m)";
  output Real tau "friction torque (N.m)";
  output Real a "acceleration der(w), solved together with the body it acts on";
  Integer mode(start = 0, fixed = true) "1 forward, -1 backward, 0 stuck";
  Boolean go_fwd(start = false, fixed = true), go_back(start = false, fixed = true), locked;
protected
  Real s "torque needed to hold still while locked, else a free path variable";
  constant Real unitA = 1 "rad/s2 per N.m, scaling of the path variable only";
equation
  go_fwd = pre(mode) == 0 and s > f0;
  go_back = pre(mode) == 0 and s < -f0;
  locked = pre(mode) == 0 and not (go_fwd or go_back);
  tau = if locked then s elseif pre(mode) == 1 or go_fwd then f else -f;
  a = if locked then 0 elseif pre(mode) == 1 or go_fwd then unitA * (s - f0) else unitA * (s + f0);
  mode = if (pre(mode) == 1 or go_fwd) and w > 0 then 1 elseif (pre(mode) == -1 or go_back) and w < 0 then -1 else 0;
end DryFriction;

model Joint "@title@: motor, reducer with play and friction, arm, two thermal nodes. Same equations as core/src/plant.rs, solved with events"
  parameter Real v_bus = @v_bus@ "supply (V)";
  parameter Real i_peak = @i_peak@ "driver current limit, phase amplitude (A)";
  parameter Real R = @R@ "phase resistance at 20 degC (Ohm)";
  parameter Real R_ext = @R_ext@ "driver switch and wires, one phase (Ohm)";
  parameter Real L = @L@ "phase inductance (H)";
  parameter Real Kt = @Kt@ "torque per ampere of phase amplitude (N.m/A)";
  parameter Real J_rotor = @J_rotor@ "(kg.m2)";
  parameter Real b_rotor = @b_rotor@ "(N.m.s/rad)";
  parameter Real tc_rotor = @tc_rotor@ "(N.m)";
  parameter Real alpha_cu = @alpha_cu@ "(1/K)";
  parameter Real ratio = @ratio@ "gear ratio";
  parameter Real eta = @eta@ "1 - eta is the friction per unit of transmitted torque";
  parameter Real tc_out = @tc_out@ "Coulomb friction at the output (N.m)";
  parameter Real ts_out = @ts_out@ "static friction at the output (N.m)";
  parameter Real vs_stribeck = @vs_stribeck@ "(rad/s)";
  parameter Real b_out = @b_out@ "(N.m.s/rad)";
  parameter Real backlash = @backlash@ "total free angle at the output (rad)";
  parameter Real k_out = @k_out@ "(N.m/rad)";
  parameter Real c_out = @c_out@ "(N.m.s/rad)";
  parameter Real J_out = @J_out@ "(kg.m2)";
  parameter Real arm_m = @arm_m@ "(kg)";
  parameter Real arm_l = @arm_l@ "(m)";
  parameter Real arm_J = @arm_J@ "arm about the joint axis (kg.m2)";
  parameter Real payload_m = @payload_m@ "at the tip (kg)";
  parameter Real g = @g@ "(m/s2)";
  parameter Real C_w = @C_w@ "winding (J/K)";
  parameter Real R_wh = @R_wh@ "winding to housing (K/W)";
  parameter Real C_h = @C_h@ "housing (J/K)";
  parameter Real R_ha = @R_ha@ "housing to air (K/W)";
  parameter Real T_amb = @T_amb@ "(degC)";
  parameter Real i_loop_hz = @i_loop_hz@ "bandwidth of the inner current loop (Hz)";
  parameter Boolean voltage_mode = false "true: u is vq in volts. false: u is the current reference in amperes";
  parameter Real q0 = 0 "start angle (rad), 0 = hanging down";
  parameter Real w0 = 0 "start speed (rad/s)";
  input Real u;
  input Real tau_ext "pushes the arm towards +q (N.m)";
  output Real qm(start = ratio * q0, fixed = true) "motor angle";
  output Real wm(start = ratio * w0, fixed = true);
  output Real q(start = q0, fixed = true) "output angle";
  output Real w(start = w0, fixed = true);
  output Real iq(start = 0, fixed = true);
  output Real vq;
  output Real Tw(start = T_amb, fixed = true);
  output Real Th(start = T_amb, fixed = true);
  Real tau "torque through the gears, at the output";
  DryFriction fr, fo;
protected
  constant Real pi = 3.14159265358979;
  parameter Real J = J_out + arm_J + payload_m * arm_l ^ 2;
  parameter Real grav = (0.5 * arm_m + payload_m) * arm_l * g;
  Real Rw, bemf, want, d, dd, dz, t, i_ref;
equation
  // motor. The 2/3 makes 1.5 vq iq equal the mechanical power when Kt is per ampere of amplitude
  Rw = R * (1 + alpha_cu * (Tw - 20));
  bemf = 2 / 3 * Kt * wm;
  i_ref = min(max(u, -i_peak), i_peak);
  want = if voltage_mode then u else (Rw + R_ext) * iq + bemf + L * 2 * pi * i_loop_hz * (i_ref - iq);
  vq = min(max(want, -v_bus / sqrt(3)), v_bus / sqrt(3));
  L * der(iq) = vq - (Rw + R_ext) * iq - bemf;
  // reducer: flanks push, never pull
  d = qm / ratio - q;
  dd = wm / ratio - w;
  dz = if d > backlash / 2 then d - backlash / 2 elseif d < -backlash / 2 then d + backlash / 2 else 0;
  t = k_out * dz + c_out * dd;
  tau = if d > backlash / 2 then max(t, 0) elseif d < -backlash / 2 then min(t, 0) else 0;
  // rotor
  der(qm) = wm;
  der(wm) = fr.a;
  J_rotor * fr.a = Kt * iq - tau / ratio - b_rotor * wm - fr.tau;
  fr.w = wm;
  fr.f = tc_rotor;
  fr.f0 = tc_rotor;
  // output
  der(q) = w;
  der(w) = fo.a;
  J * fo.a = tau + tau_ext - grav * sin(q) - b_out * w - fo.tau;
  fo.w = w;
  fo.f = tc_out + (ts_out - tc_out) * exp(-(w / vs_stribeck) ^ 2) + (1 - eta) * abs(tau);
  fo.f0 = ts_out + (1 - eta) * abs(tau);
  // heat: copper into the winding; friction, driver and wires into the housing
  C_w * der(Tw) = 1.5 * Rw * iq ^ 2 - (Tw - Th) / R_wh;
  C_h * der(Th) = (Tw - Th) / R_wh - (Th - T_amb) / R_ha + (fr.tau + b_rotor * wm) * wm + (fo.tau + b_out * w) * w + (tau - k_out * dz) * dd + 1.5 * R_ext * iq ^ 2;
end Joint;
