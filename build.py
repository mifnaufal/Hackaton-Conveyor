"""Build the three controller variants for the host or for QNX SDP 8.0 x86-64."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
# variant -> preprocessor define. The two bug builds exist only to show what the tests catch.
VARIANTS = {'fixed': None, 'restart-bug': 'DEMO_HELD_START_BUG', 'sort-bug': 'DEMO_TRACKING_BUG'}


def binary_name(variant):
    return 'controller' if variant == 'fixed' else f'controller-{variant}'


def msvc_environment():
    if shutil.which('cl'):
        return os.environ
    base = os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')
    vswhere = Path(base) / 'Microsoft Visual Studio/Installer/vswhere.exe'
    if not vswhere.is_file():
        raise RuntimeError('Launch an x64 Visual Studio Developer Command Prompt first.')
    install = subprocess.check_output([vswhere, '-latest', '-products', '*', '-requires',
                                       'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                                       '-property', 'installationPath'], text=True).strip()
    if not install:
        raise RuntimeError('Visual C++ Build Tools (x64) were not found.')
    vcvars = Path(install) / 'VC/Auxiliary/Build/vcvars64.bat'
    output = subprocess.check_output(f'cmd.exe /d /c call "{vcvars}" >nul && set', text=True)
    return dict(line.split('=', 1) for line in output.splitlines()
                if re.match(r'^[^=]+=.*', line))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qnx', action='store_true')
    args = parser.parse_args()
    output = ROOT / ('build/qnx' if args.qnx else 'build')
    output.mkdir(parents=True, exist_ok=True)
    source = ROOT / 'controller/controller.c'
    msvc = os.name == 'nt' and not args.qnx
    env = msvc_environment() if msvc else os.environ
    for variant, define in VARIANTS.items():
        name = binary_name(variant) + ('.exe' if msvc else '')
        if msvc:
            cmd = [shutil.which('cl', path=env.get('Path', env.get('PATH'))) or 'cl', '/nologo', '/W4', '/WX', '/TC',
                   '/D_CRT_SECURE_NO_WARNINGS', f'/Fe:{name}', f'/Fo:{name}.obj', str(source)]
            if define:
                cmd.append('/D' + define)
        else:
            compiler = ['qcc', '-Vgcc_ntox86_64'] if args.qnx else [os.getenv('CC', 'cc')]
            cmd = compiler + ['-std=c11', '-Wall', '-Wextra', '-Werror', '-o', name, str(source)]
            if define:
                cmd.append('-D' + define)
        subprocess.run(cmd, cwd=output, env=env, check=True)
        print(f'Built {output / name}', flush=True)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f'Build failed: {exc}', file=sys.stderr)
        sys.exit(2)
