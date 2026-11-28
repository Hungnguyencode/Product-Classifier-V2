import runpy
import shlex
import sys
from pathlib import Path
from unittest.mock import Mock


def test_modal_image_commands_are_single_dockerfile_lines(monkeypatch):
    modal = Mock()
    image = modal.Image.debian_slim.return_value
    for step in ("apt_install", "pip_install", "run_commands", "env", "add_local_python_source"):
        getattr(image, step).return_value = image
    modal.App.return_value.function.return_value = lambda function: function
    monkeypatch.setitem(sys.modules, "modal", modal)
    app_file = Path(__file__).resolve().parents[2] / "verification/r03/modal_app.py"
    runpy.run_path(str(app_file))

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
