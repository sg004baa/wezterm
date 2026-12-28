#!/usr/bin/env python3
import os
import glob


TRIGGER_PATHS = [
    "**/*.rs",
    "**/Cargo.lock",
    "**/Cargo.toml",
    ".cargo/config.toml",
    "assets/fonts/**/*",
    "assets/icon/*",
    "ci/deploy.sh",
]


TRIGGER_PATHS_UNIX = [
    "assets/open-wezterm-here",
    "assets/shell-completion/**/*",
    "assets/shell-integration/**/*",
    "assets/wezterm-nautilus.py",
    "assets/wezterm.appdata.xml",
    "assets/wezterm.desktop",
    "get-deps",
    "ci/tag-name.sh",
    "termwiz/data/wezterm.terminfo",
]

TRIGGER_PATHS_MAC = [
    "assets/macos/**/*",
    "ci/macos-entitlement.plist",
    "get-deps",
    "ci/tag-name.sh",
]

TRIGGER_PATHS_WIN = [
    "assets/windows/**/*",
    "ci/windows-installer.iss",
]


def yv(v, depth=0):
    if v is True:
        return "true"
    if v is False:
        return "false"
    if v is None:
        return "nil"

    if isinstance(v, str):
        if "\n" in v:
            indent = "  " * depth
            result = ""
            for l in v.splitlines():
                result = result + "\n" + (f"{indent}{l}" if l else "")
            return "|" + result
        # This is hideous
        if '"' in v:
            return "'" + v + "'"
        return '"' + v + '"'

    return v


class Step(object):
    def render(self, f, depth=0):
        raise NotImplementedError(repr(self))


class RunStep(Step):
    def __init__(self, name, run, shell="bash", env=None, condition=None):
        self.name = name
        self.run = run
        self.shell = shell
        self.env = env
        self.condition = condition

    def render(self, f, depth=0):
        indent = "  " * depth
        f.write(f"{indent}- name: {yv(self.name)}\n")
        if self.condition:
            f.write(f"{indent}  if: {self.condition}\n")
        if self.env:
            f.write(f"{indent}  env:\n")
            keys = list(self.env.keys())
            keys.sort()
            for k in keys:
                v = self.env[k]
                f.write(f"{indent}    {k}: {v}\n")
        if self.shell:
            f.write(f"{indent}  shell: {self.shell}\n")

        run = self.run

        f.write(f"{indent}  run: {yv(run, depth + 2)}\n")


class ActionStep(Step):
    def __init__(
        self, name, action, params=None, env=None, condition=None, id=None, comment=None
    ):
        self.name = name
        self.action = action
        self.comment = comment
        self.params = params
        self.env = env
        self.condition = condition
        self.id = id

    def render(self, f, depth=0):
        indent = "  " * depth
        if self.comment:
            for line in self.comment.splitlines():
                f.write(f"{indent}# {line}\n".replace("# \n", "#\n"))
        f.write(f"{indent}- name: {yv(self.name)}\n")
        f.write(f"{indent}  uses: {self.action}\n")
        if self.id:
            f.write(f"{indent}  id: {self.id}\n")
        if self.condition:
            f.write(f"{indent}  if: {self.condition}\n")
        if self.params:
            f.write(f"{indent}  with:\n")
            for k, v in self.params.items():
                f.write(f"{indent}    {k}: {yv(v, depth + 3)}\n")
        if self.env:
            f.write(f"{indent}  env:\n")
            for k, v in self.env.items():
                f.write(f"{indent}    {k}: {yv(v, depth + 3)}\n")


class CacheStep(ActionStep):
    def __init__(self, name, path, key, id=None):
        super().__init__(
            name, action="actions/cache@v4", params={"path": path, "key": key}, id=id
        )


class SccacheStep(ActionStep):
    def __init__(self, name, version=None):
        params = {"version": version} if version else None
        super().__init__(
            name,
            action="mozilla-actions/sccache-action@v0.0.9",
            params=params,
        )


class CheckoutStep(ActionStep):
    def __init__(self, name="checkout repo", submodules=True, container=None):
        params = {}
        if submodules:
            params["submodules"] = "recursive"
        super().__init__(name, action=f"actions/checkout@v5", params=params)


class InstallNextestStep(ActionStep):
    """Install cargo-nextest from an official pre-built binary.

    We deliberately avoid compiling nextest from source (e.g. via
    baptiste0928/cargo-install): recent nextest releases pull in
    aws-lc-sys, whose build script rejects gcc-9 on ubuntu:20.04
    (https://gcc.gnu.org/bugzilla/show_bug.cgi?id=95189), which broke
    the build. taiki-e/install-action downloads the pre-built binary,
    so it is immune to the host compiler and much faster.
    """

    def __init__(self):
        super().__init__(
            "Install cargo-nextest",
            action="taiki-e/install-action@v2",
            params={"tool": "nextest"},
        )


class Job(object):
    def __init__(self, runs_on, container=None, steps=None, env=None):
        self.runs_on = runs_on
        self.container = container
        self.steps = steps
        self.env = env

    def render(self, f, depth=0):
        f.write("\n    steps:\n")
        for s in self.steps:
            s.render(f, depth)


class Target(object):
    def __init__(self, name=None, os="ubuntu-latest", container=None, rust_target=None):
        if not name:
            name = container or os
        self.name = name.replace(":", "")
        self.os = os
        self.container = container
        self.rust_target = rust_target
        self.env = {}

    def render_env(self, f, depth=0):
        self.global_env()
        if self.env:
            indent = "    "
            f.write(f"{indent}env:\n")
            for k, v in self.env.items():
                f.write(f"{indent}  {k}: {yv(v, depth + 3)}\n")

    def uses_apt(self):
        return "ubuntu" in self.name

    def needs_sudo(self):
        return not self.container and self.uses_apt()

    def install_system_package(self, name):
        if not self.uses_apt():
            return []
        installer = "sudo -n apt-get" if self.needs_sudo() else "apt-get"
        return [RunStep(f"Install {name}", f"{installer} install -y {name}")]

    def install_curl(self):
        if self.uses_apt() and self.container:
            return self.install_system_package("curl")
        return []

    def install_openssh_server(self):
        if self.uses_apt() and self.container:
            return [
                RunStep("Ensure /run/sshd exists", "mkdir -p /run/sshd")
            ] + self.install_system_package("openssh-server")
        return []

    def install_git(self):
        return self.install_system_package("git")

    def install_rust(self, cache=True, toolchain="stable"):
        params = dict()
        if self.rust_target:
            params["target"] = self.rust_target
        steps = []
        if "macos" in self.name:
            steps += [
                RunStep(
                    name="Install Rust (ARM)",
                    run="rustup target add aarch64-apple-darwin",
                ),
                RunStep(
                    name="Install Rust (Intel)",
                    run="rustup target add x86_64-apple-darwin",
                )
            ]
        else:
            steps += [
                ActionStep(
                    name="Install Rust",
                    action=f"dtolnay/rust-toolchain@{toolchain}",
                    params=params,
                ),
            ]
        if cache:
            steps += [
                SccacheStep(
                    name="Compile with sccache",
                    version="v0.20.1" if "windows" in self.name else None,
                ),
                # Cache vendored dependencies
                CacheStep(
                    name="Cache Rust Dependencies",
                    path="vendor\n.cargo/config",
                    key="cargo-deps-${{ hashFiles('**/Cargo.lock') }}",
                    id="cache-cargo-vendor",
                ),
                # Vendor dependencies
                RunStep(
                    name="Vendor dependencies",
                    condition="steps.cache-cargo-vendor.outputs.cache-hit != 'true'",
                    run="cargo vendor --locked --versioned-dirs >> .cargo/config",
                ),
            ]
        return steps

    def install_system_deps(self):
        if "win" in self.name:
            return []
        sudo = "sudo -n " if self.needs_sudo() else ""
        return [
            RunStep(
                name="Install System Deps",
                run=f"{sudo}env CI=yes PATH=$PATH ./get-deps",
            )
        ]

    def fixup_windows_path(self, cmd):
        if "win" in self.name:
            return "PATH C:\\Strawberry\\perl\\bin;%PATH%\n" + cmd
        return cmd

    def build_all_release(self):
        bin_crates = [
            "wezterm",
            "wezterm-gui",
            "wezterm-mux-server",
            "strip-ansi-escapes",
        ]
        steps = []
        for bin in bin_crates:
            if "win" in self.name:
                steps += [
                    RunStep(
                        name=f"Build {bin} (Release mode)",
                        shell="cmd",
                        run=self.fixup_windows_path(f"cargo build -p {bin} --release"),
                    )
                ]
            elif "macos" in self.name:
                steps += [
                    RunStep(
                        name=f"Build {bin} (Release mode Intel)",
                        run=f"cargo build --target x86_64-apple-darwin -p {bin} --release",
                    ),
                    RunStep(
                        name=f"Build {bin} (Release mode ARM)",
                        run=f"cargo build --target aarch64-apple-darwin -p {bin} --release",
                    ),
                ]
            else:
                steps += [
                    RunStep(
                        name=f"Build {bin} (Release mode)",
                        run=f"cargo build -p {bin} --release",
                    )
                ]
        return steps

    def test_all(self):
        target = ""
        if "macos" in self.name:
            target = " --target=x86_64-apple-darwin"
        run = "cargo nextest run --all --no-fail-fast" + target
        run_no_std = "cargo nextest run -p wezterm-escape-parser" + target

        steps = [
            # Install cargo-nextest
            InstallNextestStep(),
            # Run tests
            RunStep(name="Test", run=self.fixup_windows_path(run), shell="cmd")
            if "win" in self.name
            else RunStep(name="Test", run=run),
        ]
        if "win" not in self.name:
            steps += [
                RunStep(name="Test wezterm-escape-parser (no_std)", run=run_no_std)
            ]
        return steps

    def package(self):
        return [RunStep("Package", "bash ci/deploy.sh")]

    def upload_artifact(self):
        if "win" in self.name:
            patterns = ["WezTerm-*.zip", "WezTerm-*.exe"]
        elif "mac" in self.name:
            patterns = ["WezTerm-*.zip"]
        else:
            patterns = ["wezterm-*.deb", "wezterm-*.xz"]
        return [
            ActionStep(
                "Upload artifact",
                action="actions/upload-artifact@v7",
                params={"name": self.name, "path": "\n".join(patterns)},
            ),
        ]

    def global_env(self):
        self.env["CARGO_INCREMENTAL"] = "0"
        self.env["SCCACHE_GHA_ENABLED"] = "true"
        self.env["RUSTC_WRAPPER"] = "sccache"
        if "macos" in self.name:
            self.env["MACOSX_DEPLOYMENT_TARGET"] = "10.12"
        if "win" in self.name:
            # Keep Cargo 1.100's per-crate paths below Windows' command-line limit.
            self.env["CARGO_BUILD_BUILD_DIR"] = "D:/b"
            self.env["RUSTUP_WINDOWS_PATH_ADD_BIN"] = "1"
        return

    def prep_environment(self):
        steps = []
        if self.uses_apt():
            if self.container:
                steps += [
                    RunStep(
                        "set APT to non-interactive",
                        "echo 'debconf debconf/frontend select Noninteractive' | debconf-set-selections",
                    ),
                ]
            sudo = "sudo -n " if self.needs_sudo() else ""
            steps += [RunStep("Update APT", f"{sudo}apt update")]

        steps += self.install_git()
        steps += self.install_curl()

        if self.uses_apt() and self.container:
            steps += [RunStep("Update APT", "apt update")]

        steps += self.install_openssh_server()
        steps += self.checkout()
        steps += self.install_rust()
        steps += self.install_system_deps()
        return steps

    def pull_request(self):
        steps = self.prep_environment()
        steps += self.build_all_release()
        steps += self.test_all()
        steps += self.package()
        steps += self.upload_artifact()

        return Job(
            runs_on=self.os,
            container=self.container,
            steps=steps,
            env=self.env,
        )

    def checkout(self, submodules=True):
        steps = []
        if self.container:
            steps += [
                RunStep(
                    "Workaround git permissions issue",
                    "git config --global --add safe.directory /__w/wezterm/wezterm",
                )
            ]
        steps += [CheckoutStep(submodules=submodules, container=self.container)]
        return steps


TARGETS = [
    Target(container="ubuntu:22.04"),
    Target(name="macos", os="macos-latest"),
    Target(name="windows", os="windows-2025", rust_target="x86_64-pc-windows-msvc"),
]


def generate_actions():
    trigger = """
on:
  pull_request:
    branches:
      - main
    paths:
      @PATHS@
"""
    for target in TARGETS:
        name = target.name
        print(name)
        job = target.pull_request()
        file_name = f".github/workflows/gen_{name}.yml"
        container = f"container: {yv(job.container)}" if job.container else ""
        trigger_paths = [file_name, *TRIGGER_PATHS]
        if "win" in name:
            trigger_paths += TRIGGER_PATHS_WIN
        elif "macos" in name:
            trigger_paths += TRIGGER_PATHS_MAC
        else:
            trigger_paths += TRIGGER_PATHS_UNIX
        paths = "- " + "\n      - ".join(yv(p) for p in sorted(trigger_paths))
        trigger_with_paths = trigger.replace("@PATHS@", paths)

        with open(file_name, "w") as f:
            f.write(
                f"""name: {name}
{trigger_with_paths}
jobs:
  build:
    runs-on: {yv(job.runs_on)}
    {container}
"""
            )
            target.render_env(f)
            job.render(f, 3)

        try:
            import yaml

            with open(file_name) as f:
                yaml.safe_load(f)
        except ImportError:
            pass


def remove_gen_actions():
    for name in glob.glob(".github/workflows/gen_*.yml"):
        os.remove(name)


remove_gen_actions()
generate_actions()
