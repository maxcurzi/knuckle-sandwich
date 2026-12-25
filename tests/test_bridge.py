"""The Device Connect adapter must hold its safety rules whatever an agent asks for."""
import asyncio
import math
import pytest
from knuckle.recipes.joint import bridge


class FakeLink:
    def __init__(self, virtual, state=1):
        self.hello, self.fault, self.tlm_at, self.sent = {"virtual": virtual, "joint": "t"}, 0, 0.0, []
        self.tlm = dict(state=state, q=0.0, w_hat=0.0, iq=0.0, tw=25.0)

    async def send(self, cmd, timeout=1.0):
        self.sent.append(cmd[0])


def call(driver, name, **kw):
    return asyncio.run(driver.invoke(name, **kw))


def test_agent_cannot_arm_real_hardware():
    link = FakeLink(virtual=False)
    with pytest.raises(Exception, match="real hardware"):
        call(bridge.JointDriver(link), "arm")
    assert link.sent == []


@pytest.mark.parametrize("hello", [{}, {"virtual": "true"}, {"virtual": 1}])
def test_anything_not_clearly_simulated_counts_as_real(hello):
    link = FakeLink(virtual=False)
    link.hello = hello
    assert bridge.JointDriver(link).virtual is False


@pytest.mark.parametrize("angle,speed", [(400, 60), (-151, 60), (math.nan, 60), (math.inf, 60), (10, 0), (10, 5000), (10, math.nan)])
def test_moves_outside_the_limits_never_reach_the_joint(angle, speed):
    link = FakeLink(virtual=True, state=2)
    with pytest.raises(Exception, match="must be"):
        call(bridge.JointDriver(link), "move_to", angle_deg=angle, speed_deg_s=speed)
    assert link.sent == []


def test_disarmed_joint_does_not_move_and_stop_always_works():
    link = FakeLink(virtual=False, state=1)
    d = bridge.JointDriver(link)
    with pytest.raises(Exception, match="not armed"):
        call(d, "move_to", angle_deg=10)
    call(d, "stop")
    assert link.sent == [bridge.proto.Cmd.disarm()[0]]
