within;
model JointTest "Cross-check inputs, held for one control period like the firmware does. Same formulas in knuckle/recipes/joint/stages/plant.py"
  parameter Real amp1 = 0, f1 = 1, amp2 = 0, f2 = 7, bias = 0;
  parameter Real step_t = 1e9, step_tau = 0 "external torque from step_t on (N.m)";
  parameter Real dt = 0.001 "control period (s)";
  Joint j;
protected
  constant Real pi = 3.14159265358979;
  discrete Real u_hold(start = bias, fixed = true), tau_hold(start = 0, fixed = true);
algorithm
  when sample(0, dt) then
    u_hold := bias + amp1 * sin(2 * pi * f1 * time) + amp2 * sin(2 * pi * f2 * time);
    tau_hold := if time > step_t - 0.5 * dt then step_tau else 0;
  end when;
equation
  j.u = u_hold;
  j.tau_ext = tau_hold;
end JointTest;
