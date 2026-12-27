"""Turns LLVM IR into a binary, with the system clang or the one shipped in the `ziglang` Python package."""

import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
WINDOWS_STACK = 8 << 20  # same as Linux, instead of the 1 MiB default


def find_driver():
    """Command that behaves like clang, or None. $BORNE_CC overrides the choice."""
    chosen = os.environ.get("BORNE_CC")
    if chosen:
        return chosen.split()
    if shutil.which("clang"):
        return ["clang"]
    if shutil.which("zig"):
        return ["zig", "cc"]
    if importlib.util.find_spec("ziglang"):
        return [sys.executable, "-m", "ziglang", "cc"]
    return None


class Backend:
    def __init__(self, driver, target=None, cpu=None, freestanding=False):
        self.driver, self.target, self.cpu, self.freestanding = driver, target, cpu, freestanding
        self.is_zig = driver[-1] == "cc"
        self.is_x86 = (target or platform.machine().lower()).split("-")[0] in ("x86_64", "amd64")
        self.exe_suffix = ".exe" if "windows" in (target or "") or (os.name == "nt" and not target) else ""

    def compile(self, ir_path, out, name, workdir, stack_usage=False):
        """Writes `out`. Returns LLVM's error text, empty on success."""
        cc = self._common_flags(ir_path) + (self._kernel_flags() if self.freestanding else self._hosted_flags())
        if stack_usage:
            cc += ["-fstack-usage", *([] if self.freestanding else ["-c"])]
        elif not self.freestanding:
            cc += self._link_flags(name, workdir)
        done = subprocess.run([*cc, "-o", out], capture_output=True, text=True)
        return (done.stderr or "LLVM failed") if done.returncode else ""

    def _target_flags(self):
        return ["--target=" + self.target] if self.target else []

    def _common_flags(self, ir_path):
        cc = [*self.driver, "-O3", "-Wno-override-module"]
        if self.is_zig:
            cc += ["-fno-sanitize=all"]  # zig adds C checks by default
        if self.freestanding or self.is_x86:
            cc += ["-mllvm", "-x86-cmov-converter=false"]
        return cc + ([] if self.is_zig else ["-x", "ir"]) + [ir_path]

    def _kernel_flags(self):
        return [
            "--target=x86_64-unknown-none-elf",
            "-march=" + (self.cpu or "x86-64-v2"),
            "-mno-red-zone",
            "-mcmodel=small",
            "-fno-pic",
            "-ffunction-sections",
            "-c",
        ]

    def _hosted_flags(self):
        cpu = self.cpu or (None if self.target else "native")
        if not cpu:
            return self._target_flags()
        option = "-march=" if self.is_x86 and not self.is_zig else "-mcpu="
        return self._target_flags() + [option + (cpu.replace("-", "_") if self.is_zig else cpu)]

    def _link_flags(self, name, workdir):
        stack = [f"-Wl,--stack,{WINDOWS_STACK}"] if self.exe_suffix else []
        return stack + ([] if self.is_zig else ["-x", "none"]) + [self._runtime(name, workdir)]

    def _runtime(self, name, workdir):
        out = os.path.join(workdir, "runtime.o")
        subprocess.run(
            [
                *self.driver,
                *self._target_flags(),
                "-O2",
                "-DKEEP=" + json.dumps(name + ".keep"),
                "-c",
                os.path.join(HERE, "runtime.c"),
                "-o",
                out,
            ],
            check=True,
        )
        return out
