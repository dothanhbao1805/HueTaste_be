"""No real Docker, network or production state during tests."""
import json
import sys
from unittest.mock import Mock

import pytest

if sys.platform == "win32":
    from unittest.mock import patch
    with patch.dict(sys.modules, {"fcntl": Mock()}):
        from deploy import release as r
else:
    from deploy import release as r


@pytest.fixture
def server(tmp_path, monkeypatch):
    for key in ("SHARED", "STATE"):
        monkeypatch.setattr(r, key, tmp_path)
    for key in ("replace", "log", "backup", "pull"):
        monkeypatch.setattr(r, key, Mock())
    monkeypatch.setattr(r, "run", Mock(return_value="a" * 40))
    monkeypatch.setattr(r, "dc", Mock(return_value="0016 (head)"))
    monkeypatch.setattr(r, "revision", Mock(return_value="0016"))
    (tmp_path / "versions.env").write_text("WEB_IMAGE=keep\n")
    (tmp_path / "api.json").write_text(json.dumps({
        "run": 1, "history": [{"image": "fallback", "sha": "bootstrap", "schema": "0016"}]
    }))
    return dict(operation="deploy", run="2", actor="demo", sha="a" * 40,
                digest="sha256:" + "b" * 64, target="")


def test_deploy_only_requested_service_and_reject_stale(server):
    r.validate(server)
    r.release("api", server)
    env = (r.SHARED / "versions.env").read_text()
    assert "WEB_IMAGE=keep" in env and server["digest"] in env
    r.backup.assert_not_called()
    with pytest.raises(RuntimeError, match="Stale"):
        r.release("api", server)
    r.release("api", dict(server, operation="rollback", run="3"))
    r.replace.assert_called_with("api", "fallback")


def test_failed_health_restores_old_image(server):
    r.replace.side_effect = [RuntimeError("health"), None]
    with pytest.raises(RuntimeError, match="health"):
        r.release("api", server)
    r.replace.assert_called_with("api", "fallback")
    assert "API_IMAGE" not in (r.SHARED / "versions.env").read_text()


def test_migration_requires_backup_and_blocks_incompatible_rollback(server):
    r.dc.return_value = "0017 (head)"
    r.revision.side_effect = ["0016", "0017", "0017"]
    r.release("api", server)
    r.backup.assert_called_once_with("mysql")
    with pytest.raises(RuntimeError, match="crosses"):
        r.release("api", dict(server, run="3", operation="rollback"))
    r.replace.assert_called_once()


@pytest.mark.parametrize("service", ["api", "web"])
def test_translation_worker_follows_api_only(service, monkeypatch):
    dc = Mock()
    monkeypatch.setattr(r, "dc", dc)
    monkeypatch.setattr(r, "check", Mock())
    r.replace(service, "image-by-digest")
    args = dc.call_args.args
    assert ("worker-dich" in args) == (service == "api")
    assert service in args and "--wait" in args
    assert dc.call_args.kwargs["env"][service.upper() + "_IMAGE"] == "image-by-digest"


def test_reject_untrusted_digest(server):
    with pytest.raises(ValueError):
        r.validate(dict(server, digest="latest"))
