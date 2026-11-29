import json
import runpy
import shlex
import sys
from importlib.metadata import version
from pathlib import Path, PureWindowsPath
from unittest.mock import Mock, patch

import pytest

APP_FILE = Path(__file__).resolve().parents[2] / "verification/r03/modal_app.py"


def test_modal_image_commands_are_single_dockerfile_lines(monkeypatch):
    modal = Mock()
    image = modal.Image.debian_slim.return_value
    for step in ("apt_install", "pip_install", "run_commands", "env", "add_local_python_source"):
        getattr(image, step).return_value = image
    modal.App.return_value.function.return_value = lambda function: function
    monkeypatch.setitem(sys.modules, "modal", modal)
    runpy.run_path(str(APP_FILE))

    commands = [command for call in image.run_commands.call_args_list for command in call.args]
    for command in commands:
        dockerfile_instruction = f"RUN {command}"
        assert "\n" not in dockerfile_instruction and "\r" not in dockerfile_instruction

    constraint_command, = (command for command in commands if "/c05-constraints.txt" in command)
    tool, fmt, *tail = shlex.split(constraint_command)
    *pins, redirect, path = tail
    assert (tool, fmt, redirect, path) == ("printf", r"%s\n", ">", "/c05-constraints.txt")
    content = "".join(fmt.replace(r"\n", "\n") % pin for pin in pins)
    assert content == "torch==2.11.0+cu130\ntorchvision==0.26.0+cu130\n"
    torch_install, c05_install = image.pip_install.call_args_list
    assert torch_install.args == tuple(pins)
    assert c05_install.kwargs["extra_options"] == f"--constraint {path}"
    assert image.env.call_args.args[0]["HF_HOME"] == "/c05-models/hf"
    assert set(modal.App.return_value.function.call_args.kwargs["volumes"]) == {"/c05-jobs", "/c05-models"}


def test_modal_164_generates_posix_image_from_windows_paths(monkeypatch):
    modal = pytest.importorskip("modal", reason="Install modal==1.6.4 to inspect real Dockerfile definitions")
    assert version("modal") == "1.6.4"
    from modal._image import LATEST_IMAGE_BUILDER_VERSION, _Image
    from modal.mount import _select_files

    monkeypatch.setenv("PC_MODAL_APP", "pc-c05-r03-v1")
    monkeypatch.setenv("PC_MODAL_ENVIRONMENT", "main")
    layers, source_targets = [], []
    original = _Image._from_args

    def capture(*args, **kwargs):
        build = kwargs.get("dockerfile_function")
        if build is not None:
            layers.append(build(LATEST_IMAGE_BUILDER_VERSION).commands)
        context = kwargs.get("context_mount_function")
        if context is not None:
            mount = context(LATEST_IMAGE_BUILDER_VERSION)
            if mount is not None:
                source_targets.extend(remote.as_posix() for _, remote in _select_files(mount._entries))
        return original(*args, **kwargs)

    with patch.object(_Image, "_from_args", side_effect=capture):
        modal.Image.debian_slim().env({"HF_HOME": str(PureWindowsPath("/c05-models/hf"))})
        before = layers[-1][-1]
        assert before == r"ENV HF_HOME='\c05-models\hf'"
        # A strict escape decoder rejects the old Windows value at the first backslash.
        value = shlex.split(before)[1].split("=", 1)[1]
        with pytest.raises(json.JSONDecodeError, match="Invalid \\\\escape"):
            json.loads(f'"{value}"')
        layers.clear()
        runpy.run_path(str(APP_FILE))

    assert len(layers) == 8
    assert layers[-3] == ["FROM base", "RUN python -m pip check"]
    assert layers[-2] == ["FROM base", "ENV HF_HOME=/c05-models/hf", "ENV CUDA_VISIBLE_DEVICES=0",
                          "ENV PC_MODAL_APP=pc-c05-r03-v1", "ENV PC_MODAL_ENVIRONMENT=main"]
    assert layers[-1] == ["FROM base", "COPY . /"]
    assert [line for layer in layers for line in layer if "\\" in line] == [
        r"RUN printf '%s\n' 'torch==2.11.0+cu130' 'torchvision==0.26.0+cu130' > /c05-constraints.txt",
    ]
    assert all("\r" not in line and "\n" not in line for layer in layers for line in layer)
    assert "/root/product_classifier/production_worker.py" in source_targets
    assert all(path.startswith("/root/product_classifier/") and "\\" not in path for path in source_targets)
