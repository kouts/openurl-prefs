#!/usr/bin/env python3
"""Run the OpenURL ReAction functional smoke on a disposable Linux WinUAE disk."""

import argparse
from contextlib import nullcontext
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[2]
AMIGA = ROOT.parent
BENCHMARK_RUNS = AMIGA / 'launcher-benchmarks/local-runs/standalone'
SESSION_TOOLS = AMIGA / 'fblit-prefs/tests/winuae'
BCWB = AMIGA / 'best-classic-wb-work'
PROFILE_SHA256 = '100d6a3f800326ec012632a91ca2439a7d209568091a2b2965c1c429069044d8'
PREFS = 'Prefs/Env-Archive/OpenURL.prefs'
INPUTS = {
    'Libs/openurl.library': '4e17f5eee0423240aa315770e0bb33fac6e081d62dec76e9796412d080c2947d',
    'C/OpenURL': 'd82123564e4cf978e9d2bf872306cf7d5d409f37c6a3dfe12b2e026d50110191',
    PREFS: '529e9ba436dc9896f32654589c491e3ec731181fc84f422c0862e701d9594108',
}

STARTUP = """FailAt 21
Stack 65536
Echo "boot" >>LauncherTest:boots.txt
C:Version >LauncherTest:guest.txt
C:Version muimaster.library >LauncherTest:mui.txt
Echo "ready" >LauncherTest:ready
Lab commands
If EXISTS LauncherTest:step
  Rename LauncherTest:step LauncherTest:active
  If NOT WARN
    Execute LauncherTest:active
    Delete LauncherTest:active QUIET
  EndIf
EndIf
Wait 1
Skip commands BACK
"""


def load_session(directory):
    """Use the same lease and process ownership checks as the coordinator."""
    path = (directory / 'session.py').resolve(strict=True)
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location('amiga_winuae_session', path)
    session = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(session)
    return session


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage(args, work, control):
    assets = args.bcwb / 'src/BestClassicWB/BCWB_Files'
    template = args.benchmark_runs.parents[1] / 'profiles/blizzard-1230iv.uae.in'
    if sha256(template) != PROFILE_SHA256:
        raise RuntimeError(f'The benchmark profile changed: {template}')
    for path, digest in INPUTS.items():
        if sha256(assets / path) != digest:
            raise RuntimeError(f'The BestClassicWB input changed: {path}')

    disk = work / 'guest.hdf'
    subprocess.run(['cp', '--reflink=auto', '--sparse=always',
                    args.kit / 'fixtures/boot-500.hdf', disk], check=True)
    disk.chmod(0o600)
    xdf = [sys.executable, '-I', '-B', args.kit / 'host/amitools/bin/xdftool']
    startup = subprocess.check_output([*xdf, '-r', disk, 'open', 'part=0', '+',
                                       'type', 'S/Startup-Sequence'])
    bench_lock = b'C:Lock BENCH: ON >NIL:\n'
    if startup.count(bench_lock) != 1 or b'Execute LauncherTest:run' not in startup:
        raise RuntimeError('Unexpected benchmark startup sequence')
    (work / 'startup').write_bytes(startup.replace(bench_lock, b''))
    sources = {path: assets / path for path in INPUTS}
    sources['S/Startup-Sequence'] = work / 'startup'
    sources['Prefs/OpenURL'] = args.editor
    sources['Prefs/OpenURL.info'] = assets / 'Prefs/OpenURL.info'
    commands = ['delete', 'S/Startup-Sequence']
    for path, source in sources.items():
        commands.extend(['+', 'write', source, path])
    subprocess.run([*xdf, disk, 'open', 'part=0', '+', *commands],
                   check=True, stdout=subprocess.DEVNULL)
    readback = work / 'staged-OpenURL'
    subprocess.run([*xdf, '-r', disk, 'open', 'part=0', '+', 'read',
                    'Prefs/OpenURL', readback], check=True, stdout=subprocess.DEVNULL)
    if readback.read_bytes() != args.editor.read_bytes():
        raise RuntimeError('The staged OpenURL executable differs from the prebuilt input')
    print(f'Staged OpenURL SHA-256 {sha256(readback)}', flush=True)

    shutil.copyfile(args.kit / 'guest/probes/ui-control', control / 'ui-control')
    (control / 'run').write_text(STARTUP, encoding='ascii')
    profile = template.read_text(encoding='cp1252')
    mounts = {'KICKSTART': args.kit / 'roms/kickstart.rom',
              'BLIZZARD': args.kit / 'roms/blizzard.rom',
              'DISK': f':{disk}', 'CONTROL': control}
    if any(re.search(r'[,"\r\n]', str(path)) for path in mounts.values()):
        raise RuntimeError('WinUAE fixture and work paths cannot contain commas, quotes or newlines')
    profile = re.sub(r'@(KICKSTART|BLIZZARD|DISK|CONTROL)@',
                     lambda match: str(mounts[match[1]]), profile)
    profile = profile.replace('scsi=true\n', 'scsi=false\n')
    (work / 'guest.uae').write_text(profile, encoding='cp1252')
    return (assets / PREFS).read_bytes()


def wait_for(process, marker, seconds):
    deadline = time.monotonic() + seconds
    while not marker.is_file():
        if process.poll() is not None:
            raise RuntimeError(f'WinUAE exited with status {process.returncode}')
        if time.monotonic() >= deadline:
            raise RuntimeError(f'Guest did not produce {marker.name}')
        time.sleep(0.1)


def step(process, control, name, commands):
    marker = control / f'{name}.done'
    script = control / f'{name}.script'
    script.write_text('\n'.join([*commands, f'Echo "ok" >LauncherTest:{marker.name}']) + '\n',
                      encoding='ascii')
    script.rename(control / 'step')
    wait_for(process, marker, 35)


def first_browser_toggled(seed):
    offset = 12
    while offset < len(seed):
        tag, size = struct.unpack_from('>4sI', seed, offset)
        start = offset + 8
        if tag == b'BRWS' and size >= 4:
            flags = int.from_bytes(seed[start:start + 4], 'big') ^ 2
            return seed[:start] + flags.to_bytes(4, 'big') + seed[start + 4:]
        offset = start + size + size % 2
    raise RuntimeError('The fixture has no browser record')


def click(x, y):
    return f'LauncherTest:ui-control click {x} {y} >NIL:'


def exercise(process, control, seed):
    wait_for(process, control / 'ready', 60)
    version = (control / 'guest.txt').read_text().strip()
    if 'Kickstart 47.111, Workbench 47.4' not in version:
        raise RuntimeError(f'Unexpected guest version: {version}')
    if b'object not found' not in (control / 'mui.txt').read_bytes():
        raise RuntimeError('The ReAction smoke requires a guest without MUI')
    step(process, control, 'open', ['Run >NIL: SYS:Prefs/OpenURL', 'Wait 3',
                                    'LauncherTest:ui-control windows >LauncherTest:open.windows'])
    window = rb'^WINDOW .* \| OpenURL \| (\d+) (\d+) (\d+) (\d+)$'
    match = re.search(window, (control / 'open.windows').read_bytes(), re.M)
    if not match:
        raise RuntimeError('The ReAction preferences window did not open')
    x, y, width, height = map(int, match.groups())
    toggle = click(x + 19, y + 55)
    apply = click(x + width * 2 // 3 - 10, y + height - 17)
    save = click(x + 30, y + height - 15)
    step(process, control, 'apply', [toggle, 'Wait 1', apply, 'Wait 1',
          'Copy ENV:OpenURL.prefs LauncherTest:applied.prefs QUIET',
          'Copy ENVARC:OpenURL.prefs LauncherTest:archive-before-save.prefs QUIET'])
    if (control / 'applied.prefs').read_bytes() != first_browser_toggled(seed):
        raise RuntimeError('Apply did not toggle exactly the first browser flag')
    if (control / 'archive-before-save.prefs').read_bytes() != seed:
        raise RuntimeError('Apply changed the fixture archive')
    step(process, control, 'save', [toggle, 'Wait 1', save, 'Wait 1',
          'Copy ENV:OpenURL.prefs LauncherTest:saved-env.prefs QUIET',
          'Copy ENVARC:OpenURL.prefs LauncherTest:saved-archive.prefs QUIET',
          'LauncherTest:ui-control windows >LauncherTest:closed.windows'])
    for path in ('saved-env.prefs', 'saved-archive.prefs'):
        if (control / path).read_bytes() != seed:
            raise RuntimeError(f'Save did not restore the exact seed in {path}')
    if re.search(window, (control / 'closed.windows').read_bytes(), re.M):
        raise RuntimeError('Save did not close the editor')
    if (control / 'boots.txt').read_bytes().splitlines() != [b'boot']:
        raise RuntimeError('The guest rebooted during the smoke test')
    print('PASS MUI-free launch, Apply changed only the browser flag in ENV, and Save restored the seed.',
          flush=True)


def smoke(args, session, work, coordinated):
    control = work / 'control'
    control.mkdir()
    seed = stage(args, work, control)
    env = dict(os.environ, SDL_VIDEODRIVER='x11', SDL_AUDIODRIVER='dummy',
               LD_LIBRARY_PATH=str(args.kit / 'host/lib'))
    for key in ('WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', session.LEASE_ENV):
        env.pop(key, None)
    if not coordinated:
        for key in ('TMPDIR', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME',
                    'XDG_STATE_HOME', 'XDG_RUNTIME_DIR'):
            directory = work / key.lower()
            directory.mkdir(mode=0o700)
            env[key] = str(directory)
    logfile = work / 'winuae.log'
    try:
        with logfile.open('wb') as log, session.owned_winuae(
                args.kit / 'host/winuae', work / 'guest.uae', cwd=work, env=env, log=log) as process:
            exercise(process, control, seed)
    except Exception:
        print(logfile.read_text(errors='replace')[-3000:], file=sys.stderr)
        raise


def interrupt(_number, _frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--editor', type=Path, required=True, help='prebuilt 68k ReAction executable')
    parser.add_argument('--benchmark-runs', type=Path, default=BENCHMARK_RUNS)
    parser.add_argument('--kit', type=Path, help='standalone asset kit beside the benchmark run directory by default')
    parser.add_argument('--bcwb', type=Path, default=BCWB)
    parser.add_argument('--session-tools', type=Path, default=SESSION_TOOLS)
    parser.add_argument('--lock-timeout', type=int, default=120)
    parser.add_argument('--private-display', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != 'linux':
        parser.error('This smoke test requires native Linux WinUAE')
    signal.signal(signal.SIGTERM, interrupt)
    try:
        session = load_session(args.session_tools)
        coordinated = session.LEASE_ENV in os.environ
        if not coordinated and not args.private_display:
            os.execvp('xvfb-run', ['xvfb-run', '-a', '-s', session.DISPLAY_OPTIONS,
                                   sys.executable, '-B', __file__, *sys.argv[1:], '--private-display'])
        args.benchmark_runs = args.benchmark_runs.resolve(strict=True)
        root = session.validate_worker(args.benchmark_runs) if coordinated else None
        lease = nullcontext() if coordinated else session.shared_locks(args.benchmark_runs, args.lock_timeout)
        with lease:
            if not coordinated:
                session.require_idle_linux()
            args.editor = args.editor.resolve(strict=True)
            args.bcwb = args.bcwb.resolve(strict=True)
            args.kit = (args.kit or args.benchmark_runs.parent / 'standalone-assets-v1').resolve(strict=True)
            with tempfile.TemporaryDirectory(prefix='openurl-functional-', dir=root) as work:
                smoke(args, session, Path(work), coordinated)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')
    except KeyboardInterrupt:
        parser.exit(130, 'OpenURL WinUAE test interrupted.\n')


if __name__ == '__main__':
    main()
