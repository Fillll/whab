"""Stateless worker sessions retain exact code and release each invoked child."""

from types import SimpleNamespace

import pytest

from whab.plugins import Plugin, PluginContract, PluginError
from whab.plugins.on_demand import OnDemandProcess, release_stateless, report_batch


def original():
    return SimpleNamespace(plugin_id="fictional", info={"version": "1"}, code_identity="a" * 64, scope=None, dependencies=())


def test_stateless_hook_acquires_then_releases_exact_child(monkeypatch):
    children = []
    class Child:
        def __init__(self, _):
            self.info, self.code_identity = {"version": "1"}, "a" * 64
            self.closed = self.cleanup_pending = False
            self._process = SimpleNamespace(pid=123)
            self.descriptor = SimpleNamespace(insights=lambda value: value + 1)
            children.append(self)
        def close(self):
            self.closed = True
    monkeypatch.setattr("whab.plugins.process_worker.PluginProcess", Child)
    owner = OnDemandProcess(original())
    assert owner.hook("insights")(1) == 2
    assert children[0].closed and owner._process is None and not owner.children
    owner.close()
    with pytest.raises(PluginError, match="closed"):
        owner.hook("insights")(1)
    assert len(children) == 1


def test_changed_code_is_closed_without_invoking_hook(monkeypatch):
    called = []
    child = SimpleNamespace(info={"version": "different"}, code_identity="a" * 64, cleanup_pending=False,
                            close=lambda: called.append("closed"))
    monkeypatch.setattr("whab.plugins.process_worker.PluginProcess", lambda _: child)
    # Use a hashable worker test double, like the production process owner.
    class Child:
        info, code_identity, cleanup_pending = child.info, child.code_identity, False
        def close(self):
            called.append("closed")
    monkeypatch.setattr("whab.plugins.process_worker.PluginProcess", lambda _: Child())
    with pytest.raises(PluginError, match="code changed"):
        OnDemandProcess(original()).hook("insights")(1)
    assert called == ["closed"]


def test_stateful_and_legacy_descriptors_keep_their_owner():
    process = original()
    legacy = Plugin("fictional", "Fictional", insights=lambda _: ())
    assert release_stateless(process, legacy) is legacy
    bound = Plugin("fictional", "Fictional", bind=lambda _: None, contract=PluginContract(lifecycle="live"))
    assert release_stateless(process, bound) is bound


def test_report_batch_limits_reuse_to_one_worker_and_one_operation(monkeypatch):
    children = []

    class Child:
        info = original().info
        code_identity = original().code_identity
        cleanup_pending = False

        def __init__(self, _):
            self.closed = False
            self.descriptor = SimpleNamespace(insights=self.read, export=self.read)
            children.append(self)

        def read(self, value):
            assert not self.closed
            if value == "fail":
                raise ValueError("failed snapshot")
            return value

        def close(self):
            assert not self.closed
            self.closed = True

    monkeypatch.setattr("whab.plugins.process_worker.PluginProcess", Child)
    owner = OnDemandProcess(original())
    other = OnDemandProcess(original())
    report = owner.hook("insights")
    with pytest.raises(RuntimeError, match="cancel"):
        with report_batch({"fictional"}):
            assert [report(month) for month in range(4)] == list(range(4))
            assert len(children) == 1 and not children[0].closed
            other.hook("insights")(1)
            owner.hook("export")(2)
            assert len(children) == 3 and children[2].closed
            with pytest.raises(ValueError, match="failed snapshot"):
                report("fail")
            assert report(5) == 5 and len(children) == 4
            raise RuntimeError("cancel")
    assert all(child.closed for child in children) and not owner.children and not other.children
    assert report(6) == 6 and len(children) == 5 and children[-1].closed


def test_visual_interface_keeps_its_generation_worker(tmp_path):
    from whab.plugins import UserInterface

    ui = UserInterface(tmp_path, tmp_path, lambda *args, **kw: {}, render=lambda payload: b"page")
    plugin = Plugin("fictional", "Fictional", ui=ui, contract=PluginContract(lifecycle="live"))
    assert release_stateless(original(), plugin) is plugin
