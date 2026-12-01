#!/bin/sh
# Run as NAS root from the reviewed release tools. Use physical paths, e.g.
# /volume1/@appstore/Python3.11/usr/bin/python3.11,
# /volume1/investkitchen-admin/release-tools, and
# /volume1/investkitchen-admin/core.json (examples only).
# Use root-owned paths on a local filesystem without DSM ACLs or non-root
# write access, including every ancestor. Keep Python's standard library,
# DSM utilities, Docker and its Compose plugin/configuration root-controlled.
# Keep the existing Core config, token and control directory private to root.
# Use the existing root release CLI to adopt Core and initialize deploy.lock.
# Provision /usr/local/sbin and /etc/sudoers.d as protected real directories
# and include /etc/sudoers.d from the host sudoers configuration.
# A repeat invocation uses the same operator and paths. Review and remove any
# stale sudoers grant as root before changing the operator or bound paths.
set -eu

usage() {
    printf 'Usage: %s [--verify] [--visudo PATH] OPERATOR PYTHON RELEASE_DIR CORE_CONFIG\n' "${0##*/}" >&2
    exit 64
}

action=install
visudo=/usr/sbin/visudo
while [ "$#" -gt 0 ]; do
    case "$1" in
        --verify) action=verify; shift ;;
        --visudo)
            [ "$#" -ge 2 ] || usage
            visudo=$2
            shift 2
            ;;
        --) shift; break ;;
        -*) usage ;;
        *) break ;;
    esac
done
[ "$#" -eq 4 ] || usage

# The installer and the generated wrappers both check Python before executing
# it. DSM may use BusyBox links for the fixed OS commands in the clean PATH.
launcher='
set -eu
umask 077
cd /
[ "$(id -u)" = 0 ] || { echo "Run as root." >&2; exit 1; }
python=$1
shift
case "$python" in
    /) exit 1 ;;
    /*) ;;
    *) echo "Use a canonical absolute Python path." >&2; exit 1 ;;
esac
case "$python/" in
    *[!a-zA-Z0-9_./@+-]*|*//*|*/./*|*/../*)
        echo "Use a canonical absolute Python path." >&2; exit 1 ;;
esac

root_mode() {
    [ ! -L "$1" ] || return 1
    meta=$(stat -c "%u:%a" "$1") || return 1
    case "$meta" in 0:[0-7][0145][0145]) return 0 ;; *) return 1 ;; esac
}

dsm=no
if [ -e /etc.defaults/VERSION ] || [ -d /usr/syno ]; then
    dsm=yes
    for system in /usr /usr/syno /usr/syno/bin /usr/syno/bin/synoacltool; do
        root_mode "$system" || { echo "DSM ACL tooling must be trusted." >&2; exit 1; }
    done
fi

path=/
rest=${python#/}
while :; do
    root_mode "$path" || break
    if [ "$dsm" = yes ]; then
        acl=$(/usr/syno/bin/synoacltool -get "$path" 2>&1) || :
        case "$acl" in "(synoacltool.c, "*")It"?"s Linux mode") ;; *) break ;; esac
    fi
    if [ "$path" = "$python" ]; then
        if [ -f "$path" ] && [ -x "$path" ]; then
            exec "$python" -I -S -B - "$@"
        fi
        break
    fi
    [ -d "$path" ] || break
    path=${path%/}/${rest%%/*}
    rest=${rest#*/}
done
echo "Python and its ancestors must be trusted root-owned paths." >&2
exit 1
'

exec /usr/bin/env -i PATH=/usr/bin:/bin LC_ALL=C HOME=/root \
    /bin/sh -c "$launcher" ik-install "$2" "$launcher" "$action" "$visudo" "$@" <<'PYTHON'
import fcntl
import pwd
import shlex
import signal
import tempfile
from contextlib import contextmanager

# Also embedded in both wrappers so edits to NAS configuration or permissions
# are checked every time. Only the existing release CLI performs operations.
trust_checks = '''\
import json
import os
import re
import stat
import subprocess
import sys
from functools import cache
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


@cache
def trusted(path, directory=False):
    require(isinstance(path, str) and path.startswith("/") and not path.startswith("//"),
            "Expected an absolute path")
    item = Path(path)
    require(str(item) == path and ".." not in item.parts, "Expected a canonical path")
    if item != item.parent:
        trusted(str(item.parent), directory=True)
    info = item.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    require(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
            f"Unsafe ownership, permissions or file type: {item}")
    require(not any("acl" in name.lower() for name in os.listxattr(item, follow_symlinks=False)),
            f"Extended ACL present: {item}")
    if Path("/etc.defaults/VERSION").exists() or Path("/usr/syno").is_dir():
        acl = subprocess.run(["/usr/syno/bin/synoacltool", "-get", path],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        require(re.fullmatch(r"[(]synoacltool[.]c, [0-9]+[)]It's Linux mode\\n?", acl.stdout),
                f"DSM did not confirm Linux permissions: {item}")
    return info


def private(path, directory=False):
    info = trusted(path, directory=directory)
    require(not info.st_mode & 0o077 and (directory or info.st_nlink == 1),
            f"Expected a private root-owned path: {path}")


def trusted_system_path(path, directory=False):
    # Inspect every directory traversed by an OS symlink, including links
    # that ultimately resolve to a trusted file via an unsafe intermediate.
    remaining = Path(path).parts[1:]
    current = Path("/")
    links = 0
    while remaining:
        trusted(str(current), directory=True)
        component, *remaining = remaining
        if component == "..":
            current = current.parent
            continue
        item = current / component
        if item.is_symlink():
            links += 1
            require(links <= 40, f"Too many system symlinks: {path}")
            target = current / os.readlink(item)
            remaining = [*target.parts[1:], *remaining]
            current = Path("/")
        else:
            current = item
    trusted(str(current), directory=directory)


def check_system_commands():
    # Match the fixed PATH in deploy-release.py. DSM uses BusyBox links.
    search = [Path(entry) for entry in (os.defpath + ":/usr/local/bin:/usr/syno/bin").split(":")]
    for location in search:
        existing = location
        while not os.path.lexists(existing):
            existing = existing.parent
        trusted_system_path(str(existing), directory=True)
    for command in ("sh", "id", "sed", "tail", "mktemp", "cat", "rm", "timeout", "grep", "seq", "sleep"):
        for directory in search:
            candidate = directory / command
            if os.path.lexists(candidate):
                trusted_system_path(str(candidate))
                if os.access(candidate, os.X_OK):
                    break
        else:
            raise ValueError(f"Missing required Core shell command: {command}")


def check_release(python, release_dir, config_path):
    require(sys.version_info >= (3, 11), "Python 3.11 or newer is required")
    trusted(python)
    trusted(release_dir, directory=True)
    for name in ("deploy-release.py", "release_common.py", "release_github.py",
                 "install-image.sh", "cutover.sh"):
        trusted(str(Path(release_dir) / name))

    private(config_path)
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    require(isinstance(config, dict) and config.get("target") == "core",
            "Expected a Core release configuration")
    private(config["control_dir"], directory=True)
    private(config["token_file"])
    trusted(config["env_file"])
    trusted(config["core_root"], directory=True)
    trusted(config["docker"])
    require(os.access(config["docker"], os.X_OK), "Docker CLI is not executable")
    trusted(os.environ["HOME"], directory=True)
    check_system_commands()

    control = Path(config["control_dir"])
    # status takes the existing lock. Verify must not create it or recover
    # a pending cutover. The release CLI still owns all state transitions.
    private(str(control / "deploy.lock"))
    state = str(control / "deployment.json")
    if os.path.lexists(state):
        private(state)
'''
exec(trust_checks)

run_release = '''\
from types import ModuleType

python, release_dir, config_path, operation = sys.argv[1:]
check_release(python, release_dir, config_path)
directory = Path(release_dir)
# Load only these reviewed source files. Isolated Python keeps the caller's
# environment, user packages and local bytecode off the import path.
for name in ("release_common", "release_github"):
    source = directory / (name + ".py")
    module = ModuleType(name)
    module.__file__ = str(source)
    sys.modules[name] = module
    exec(compile(source.read_bytes(), str(source), "exec"), vars(module))
source = directory / "deploy-release.py"
program = compile(source.read_bytes(), str(source), "exec")
sys.argv[:] = [str(source), config_path, operation]
exec(program, {"__name__": "__main__", "__file__": str(source)})
'''

sudo = "/usr/bin/sudo"
sudoers = "/etc/sudoers"
policy = Path("/etc/sudoers.d/investkitchen-deploy-core")
wrappers = {operation: Path(f"/usr/local/sbin/ik-deploy-core-{operation}")
            for operation in ("status", "poll")}


def wrapper_content(launcher, python, release_dir, config_path, operation):
    command = shlex.join(["/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LC_ALL=C", "HOME=/root",
                          "/bin/sh", "-c", launcher, wrappers[operation].name, python,
                          python, release_dir, config_path, operation])
    return (f"#!/bin/sh\n"
            f"if [ \"$#\" -ne 0 ]; then\n"
            f"    echo 'Usage: {wrappers[operation]}' >&2\n"
            f"    exit 64\n"
            f"fi\n"
            f"# Preserve controller stdout, including its sanitized status JSON.\n"
            f"if {command} 2>/dev/null <<'IK_RELEASE_PYTHON'\n"
            f"{trust_checks}\n{run_release}IK_RELEASE_PYTHON\n"
            f"then\n"
            f"    exit 0\n"
            f"else\n"
            f"    result=$?\n"
            f"    echo 'Core release command failed. Ask the NAS owner to check the release controller.' >&2\n"
            f"    exit \"$result\"\n"
            f"fi\n").encode("utf-8")


def run(*args):
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True)


def check_policy(operator, visudo):
    result = run(visudo, "-cf", sudoers)
    require(result.returncode == 0 and f"{policy}: parsed OK" in result.stdout.splitlines(),
            "Full sudoers configuration failed validation or omitted the Core rule")

    as_operator = (sudo, "-n", "-u", operator, "--", sudo, "-n", "-k", "-u", "root")
    for wrapper in map(str, wrappers.values()):
        require(run(wrapper, "--verify-denied").returncode == 64
                and run(wrapper, "").returncode == 64, "Wrapper failed its argument guard")
        require(run(*as_operator, "-l", "--", wrapper).returncode == 0,
                "Operator cannot use a bare Core wrapper")
        require(run(*as_operator, "-l", "--", wrapper, "--verify-denied").returncode == 1,
                "Sudo policy did not reject arguments for a Core wrapper")
    require(run(*as_operator, "--", str(wrappers["status"])).returncode == 0,
            "Noninteractive Core status failed for the intended operator")


def present(path, expected, mode):
    if not os.path.lexists(path):
        return False
    info = trusted(str(path))
    require(info.st_gid == 0 and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == mode
            and path.read_bytes() == expected, f"Existing file does not match the expected install: {path}")
    return True


def stage(directory, name, contents, mode):
    path = directory / name
    with path.open("xb") as file:
        os.fchown(file.fileno(), 0, 0)
        os.fchmod(file.fileno(), mode)
        file.write(contents)
        file.flush()
        os.fsync(file.fileno())
    trusted(str(path))
    return path


def publish(source, destination):
    require(not os.path.lexists(destination), f"Destination appeared during install: {destination}")
    os.replace(source, destination)


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def install_lock(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def install(action, operator, launcher, python, release_dir, config_path, visudo):
    require(operator != "ALL" and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", operator),
            "Use a literal local operator username")
    trusted("/etc/passwd")
    local = [line.split(":") for line in Path("/etc/passwd").read_text().splitlines()
             if line.split(":", 1)[0] == operator]
    require(len(local) == 1 and int(local[0][2]) > 0
            and pwd.getpwnam(operator).pw_uid == int(local[0][2]),
            "Operator must be an existing non-root local account")
    check_release(python, release_dir, config_path)
    for executable in (sudo, visudo):
        trusted(executable)
        require(os.access(executable, os.X_OK), f"Required executable is unavailable: {executable}")
    trusted(sudoers)
    trusted(str(policy.parent), directory=True)
    sbin = wrappers["status"].parent
    trusted(str(sbin), directory=True)

    commands = ", ".join(f'{wrapper} ""' for wrapper in wrappers.values())
    rule = f"{operator} ALL=(root) NOPASSWD: NOSETENV: {commands}\n".encode("ascii")
    contents = {path: wrapper_content(launcher, python, release_dir, config_path, operation)
                for operation, path in wrappers.items()}

    with install_lock(policy.parent):
        have_policy = present(policy, rule, 0o440)
        missing = [path for path, content in contents.items() if not present(path, content, 0o755)]
        if action == "verify" or have_policy:
            require(have_policy and not missing, "The Core wrapper installation is incomplete")
            require(run(visudo, "-cf", str(policy)).returncode == 0, "Invalid installed Core rule")
            check_policy(operator, visudo)
            return

        require(run(visudo, "-cf", sudoers).returncode == 0, "Existing sudoers configuration is invalid")
        # Stage on each destination filesystem. The hidden staging directory
        # is skipped by sudoers' includedir processing.
        with tempfile.TemporaryDirectory(prefix=".ik-deploy-", dir=policy.parent) as rules, \
             tempfile.TemporaryDirectory(prefix=".ik-deploy-", dir=sbin) as scripts:
            candidate = stage(Path(rules), policy.name, rule, 0o440)
            require(run(visudo, "-cf", str(candidate)).returncode == 0, "Invalid candidate Core rule")
            for path in missing:
                publish(stage(Path(scripts), path.name, contents[path], 0o755), path)
            sync_directory(sbin)

            # Publish the grant last. On verification failure remove only our
            # newly published grant. The exact wrappers are safe to reuse.
            info = candidate.stat()
            try:
                publish(candidate, policy)
                sync_directory(policy.parent)
                check_policy(operator, visudo)
            except BaseException:
                if os.path.lexists(policy) and os.path.samestat(info, policy.lstat()):
                    policy.unlink()
                    sync_directory(policy.parent)
                raise


def interrupted(signum, frame):
    raise InterruptedError("Core wrapper installation interrupted")


for name in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
    signal.signal(name, interrupted)

launcher, action, visudo, operator, python, release_dir, config_path = sys.argv[1:]
try:
    install(action, operator, launcher, python, release_dir, config_path, visudo)
except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
    sys.exit(f"Core wrapper {action} failed: {error}")
print("Core on-demand wrappers verified.")
PYTHON
