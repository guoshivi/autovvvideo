"""桌面启动器：拉起工作台服务并在浏览器里打开（Windows / macOS 通用）。

Windows 上用 Edge/Chrome 的 --app 无边框窗口；macOS 上交给系统默认浏览器
（open 命令），不需要用户预先安装特定浏览器。
"""
import json, os, shutil, subprocess, sys, time, urllib.request
from pathlib import Path

IS_WIN = os.name == 'nt'
root = Path(__file__).resolve().parent
cfg = root / 'config' / 'workbench.config.json'
if not cfg.is_file():
    cfg = root / 'workbench.config.json'
log = root / 'logs'
log.mkdir(exist_ok=True)

# Windows 的 venv 在 Scripts\，macOS/Linux 在 bin/。
py = root / '.runtime' / 'embedding' / ('Scripts/python.exe' if IS_WIN else 'bin/python')
if not py.exists():
    py = Path(sys.executable)


def _read_config():
    try:
        return json.loads(cfg.read_text(encoding='utf-8-sig'))
    except Exception:
        return {'host': '127.0.0.1', 'port': 8765}


def _browser():
    """Windows: 返回可用的 Edge/Chrome 可执行文件；其他平台返回 None。"""
    if not IS_WIN:
        return None
    pf = os.environ.get('ProgramFiles', '')
    pf86 = os.environ.get('ProgramFiles(x86)', '')
    la = os.environ.get('LOCALAPPDATA', '')
    candidates = [
        pf + r'\Microsoft\Edge\Application\msedge.exe',
        pf86 + r'\Microsoft\Edge\Application\msedge.exe',
        la + r'\Microsoft\Edge\Application\msedge.exe',
        pf + r'\Google\Chrome\Application\chrome.exe',
        pf86 + r'\Google\Chrome\Application\chrome.exe',
        la + r'\Google\Chrome\Application\chrome.exe',
    ]
    for name in ('msedge.exe', 'chrome.exe'):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    return next((x for x in candidates if x and Path(x).is_file()), None)


def _open_url(url):
    if IS_WIN:
        browser = _browser()
        if browser:
            subprocess.Popen([browser, f'--app={url}'], cwd=root,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return True
        try:
            os.startfile(url)  # noqa: 仅 Windows 存在
            return True
        except Exception:
            return False
    opener = 'open' if sys.platform == 'darwin' else 'xdg-open'
    try:
        subprocess.Popen([opener, url], cwd=root)
        return True
    except Exception:
        return False


cfg_data = _read_config()
host = str(cfg_data.get('host') or '127.0.0.1')
port = int(cfg_data.get('port') or 8765)
# A wildcard bind address is not a browsable URL: open the local loopback.
browse_host = host if host not in ('0.0.0.0', '::') else '127.0.0.1'
url = f'http://{browse_host}:{port}/'

with (log / 'launcher.log').open('a', encoding='utf8') as f:
    popen_kwargs = {'cwd': root, 'stdout': f, 'stderr': subprocess.STDOUT}
    if IS_WIN:
        popen_kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    else:
        # 与终端解绑，关掉终端不会带走服务。
        popen_kwargs['start_new_session'] = True
    proc = subprocess.Popen([str(py), str(root / 'boot_workbench.py'), '--config', str(cfg)], **popen_kwargs)
    ready = False
    for _ in range(120):
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(url, timeout=0.5) as response:
                ready = response.status == 200
            if ready:
                break
        except Exception:
            time.sleep(0.25)
    if ready:
        if not _open_url(url):
            f.write('没有找到可用的浏览器；服务已就绪，请手动打开 ' + url + '\n')
    else:
        f.write('Workbench did not become ready; inspect launcher.log\n')
