"""PUBG Lobby Helper for Windows and Steam. Verify public lobby assets before launching Steam.
Only the temporary hosts entries require administrator privileges.
"""

import base64
import concurrent.futures
import ctypes as ct
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess as sp
import sys
import threading
import time
import zlib

if sys.platform != "win32" or sys.version_info < (3, 11) or ct.sizeof(ct.c_void_p) != 8:
    raise SystemExit("Requires Windows and 64-bit Python 3.11+.")


def system_directory():
    buf = ct.create_unicode_buffer(32768)
    length = ct.windll.kernel32.GetSystemDirectoryW(buf, len(buf))
    if not 0 < length < len(buf):
        raise OSError("Не найден системный каталог Windows.")
    return Path(buf.value)


SYS = system_directory()
HOSTS = SYS / "drivers/etc/hosts"
FRONT, IMAGES, ENTRY = DOMAINS = tuple(
    "prod-live-" + x + ".playbattlegrounds.com" for x in ("front", "images", "cfentry")
)
DNS = [("dns.google", "8.8.8.8", "/resolve"), ("cloudflare-dns.com", "1.1.1.1", "/dns-query")]
K = ct.WinDLL("kernel32", use_last_error=True)
S = ct.WinDLL("shell32", use_last_error=True)
PTR = ct.c_void_p
STR = ct.c_wchar_p
K.CreateEventW.restype = K.OpenEventW.restype = S.ShellExecuteW.restype = PTR
K.OpenEventW.argtypes = [ct.c_uint32, ct.c_int, STR]
K.CreateEventW.argtypes = [PTR, ct.c_int, ct.c_int, STR]
K.SetEvent.argtypes = K.CloseHandle.argtypes = [PTR]
S.ShellExecuteW.argtypes = [PTR, STR, STR, STR, STR, ct.c_int]
LOCK = threading.RLock()
PREFIX = b"\r\n# BEGIN PUBG-LOBBY-HELPER-V1\r\n"
SUFFIX = b"# END PUBG-LOBBY-HELPER-V1\r\n"


def public(ip):
    if not isinstance(ip, str):
        return False
    a = ipaddress.IPv4Address(ip)
    return a.is_global and not a.is_multicast and not a.is_reserved


def request(host, ip, path, ws=False, limit=131072):
    if host not in (*DOMAINS, "dns.google", "cloudflare-dns.com") or not public(ip):
        raise ValueError("Недопустимый адрес")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
        raw.settimeout(4)

        raw.connect((ip, 443))
        context = ssl.create_default_context()
        with context.wrap_socket(raw, server_hostname=host) as s:
            extra = "Connection: close\r\nAccept-Encoding: gzip\r\nAccept: */*\r\n"
            if host in ("dns.google", "cloudflare-dns.com"):
                extra = "Connection: close\r\nAccept: application/dns-json\r\n"
            if ws:
                key = base64.b64encode(secrets.token_bytes(16)).decode()
                extra = (
                    "Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"
                    "Sec-WebSocket-Key: " + key + "\r\nOrigin: https://" + FRONT + "\r\n"
                )
            s.sendall(
                ("GET " + path + " HTTP/1.1\r\nHost: " + host + "\r\n" + extra + "\r\n").encode(
                    "ascii"
                )
            )
            with http.client.HTTPResponse(s) as resp:
                resp.begin()
                if ws:
                    check = base64.b64encode(
                        hashlib.sha1(
                            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()
                        ).digest()
                    ).decode()
                    if resp.status != 101 or resp.getheader("Sec-WebSocket-Accept") != check:
                        raise ValueError("Сервер входа не установил WebSocket")
                    return b"101"
                if resp.status != 200:
                    raise ValueError("HTTP " + str(resp.status))
                data = bytearray()
                until = time.monotonic() + 12
                while True:
                    if time.monotonic() > until:
                        raise TimeoutError("Медленная загрузка")
                    chunk = resp.read1(65536)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > limit:
                        raise ValueError("Слишком большой ответ")
                if resp.length not in (0, None):
                    raise ValueError("Неполный ответ")
                if resp.getheader("Content-Encoding", "").lower() == "gzip":
                    decoder = zlib.decompressobj(31)
                    data = decoder.decompress(data, limit + 1)
                    if not decoder.eof or len(data) > limit:
                        raise ValueError("Неполный архив")
                return bytes(data)


def resolve(domain, service):
    try:
        server, ip, path = service
        data = json.loads(request(server, ip, path + "?name=" + domain + "&type=A"))
        return [r["data"] for r in data["Answer"] if r["type"] == 1 and public(r["data"])]
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException, zlib.error):
        return []


def inspect_server(domain, ip):
    start = time.monotonic()

    def get(path, **kw):
        return request(domain, ip, path, **kw)

    if domain == FRONT:
        root = get("/?provider=steam")
        folder = re.search(rb"(/app/[A-Za-z0-9._-]+/)index\.html", root)
        if not folder:
            raise ValueError("Не найдена версия лобби")
        prefix = folder.group(1).decode("ascii")
        html = get(prefix + "index.html?provider=steam")
        js = re.search(rb'src="(?:\./)?(main[.][a-zA-Z0-9_-]+[.]js)"', html)
        if not js or ENTRY.encode() not in html:
            raise ValueError("Изменилась страница входа")
        payload = get(prefix + js.group(1).decode("ascii"), limit=24 * 1024 * 1024)
        if len(payload) < 250000 or b"<html" in payload[:500].lower():
            raise ValueError("Не загрузились файлы лобби")
        note = f"лобби {prefix.split('/')[2]}, {len(payload) // 1024} КБ после распаковки"
    elif domain == ENTRY:
        get("/userproxy", ws=True)
        note = "WebSocket входа открыт"
    else:
        if not get("/"):
            raise ValueError("Нет ответа сервера изображений")
        note = "сервер изображений доступен"
    return round(time.monotonic() - start, 2), note


def select_ips():
    print("Проверяю адреса PUBG через Google DNS и Cloudflare DNS по HTTPS.", flush=True)
    options = {d: [] for d in DOMAINS}
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        queries = {(d, n): pool.submit(resolve, d, s) for d in DOMAINS for n, s in enumerate(DNS)}
        for d in DOMAINS:
            lists = [queries[d, n].result() for n in range(2)]
            for i in range(4):
                for values in lists:
                    if len(values) > i and values[i] not in options[d]:
                        options[d].append(values[i])

    def choose(domain):
        for ip in options[domain][:3]:
            try:
                duration, note = inspect_server(domain, ip)
                print(f"  {ip}  ·  {note}  ·  {duration} с", flush=True)
                return ip
            except (OSError, ValueError, http.client.HTTPException, zlib.error) as exc:
                print(f"  {domain}  {ip}  {str(exc)[:100]}", flush=True)
        return None

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        selected = dict(zip(DOMAINS, pool.map(choose, DOMAINS)))
    missing = [d for d in DOMAINS if not selected[d]]
    if missing:
        raise RuntimeError("Не удалось проверить " + ", ".join(missing) + ". Игра не запускалась.")
    return selected


def safe_read(file):
    if (
        (file.stat(follow_symlinks=False).st_file_attributes & 0x400)
        or not file.is_file()
        or file.stat().st_nlink != 1
        or file.stat().st_size > 4 * 1024 * 1024
    ):
        raise RuntimeError("Необычный файл hosts, оставляю без изменений.")
    data = file.read_bytes()
    if b"\0" in data:
        raise RuntimeError("Неизвестная кодировка hosts.")
    return data


def block(ips):
    if set(ips) != set(DOMAINS) or not all(public(ip) for ip in ips.values()):
        raise ValueError("Неверные адреса")
    return PREFIX + b"".join(f"{ips[d]} {d}\r\n".encode("ascii") for d in DOMAINS) + SUFFIX


def backup(file, data):
    name = file.with_name("hosts.pubg-" + hashlib.sha256(data).hexdigest()[:16] + ".bak")
    if not name.exists():
        with name.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    if safe_read(name) != data:
        raise RuntimeError("Не удалось проверить резервную копию.")
    return name


def install(file, ips):
    with LOCK:
        original = safe_read(file)
        for line in original.splitlines():
            words = line.split(b"#")[0].lower().split()
            if {word.rstrip(b".") for word in words}.intersection(d.encode() for d in DOMAINS):
                raise RuntimeError("В hosts уже есть адрес PUBG. Существующие записи сохранены.")
        if PREFIX in original or SUFFIX in original:
            raise RuntimeError("Найдены старые записи.")
        addition = block(ips)
        saved = backup(file, original)
        print("Резервная копия:", saved, flush=True)
        with file.open("r+b") as f:
            if f.read() != original:
                raise RuntimeError("Файл hosts изменился во время проверки.")
            try:
                f.write(addition)
                f.flush()
                os.fsync(f.fileno())
            except BaseException:
                f.truncate(len(original))
                raise
        if safe_read(file) != original + addition:
            raise RuntimeError("Не удалось проверить hosts.")


def remove_entries(file):
    """Remove only our exact three-line block. Preserve changes outside the markers."""
    with LOCK:
        data = safe_read(file)
        if PREFIX not in data and SUFFIX not in data:
            return False
        if data.count(PREFIX) != 1 or data.count(SUFFIX) != 1:
            raise RuntimeError("Проверь метки PUBG в hosts.")
        before, inside = data.split(PREFIX, 1)
        rows, after = inside.split(SUFFIX, 1)
        try:
            ips = {line.split()[1].decode(): line.split()[0].decode() for line in rows.splitlines()}
        except (IndexError, UnicodeError) as exc:
            raise RuntimeError("Повреждён блок PUBG. Проверь hosts вручную.") from exc
        if block(ips) != PREFIX + rows + SUFFIX:
            raise RuntimeError("Записи PUBG изменены вручную.")
        with file.open("r+b") as f:
            if f.read() != data:
                raise RuntimeError("Файл hosts сейчас меняется.")
            f.seek(len(before))
            f.write(after)
            f.truncate()
            f.flush()
            os.fsync(f.fileno())
        if safe_read(file) != before + after:
            raise RuntimeError("Проверь восстановление hosts.")
        return True


def game_running():
    p = sp.run(
        [SYS / "tasklist.exe", "/FI", "IMAGENAME eq TslGame.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        timeout=10,
        creationflags=sp.CREATE_NO_WINDOW,
    )
    if p.returncode:
        raise RuntimeError("Не удалось проверить процесс PUBG.")
    return b'"tslgame.exe"' in p.stdout.lower()


def check_network():
    code = """$ErrorActionPreference='Stop'
if (Get-Process -Name winws,winws2 -ErrorAction SilentlyContinue) {exit 10}
if ([Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | Where-Object { $_.OperationalStatus -eq 'Up' -and $_.Name -like 'happ*' }) {exit 11}
if (Get-Process -Name TslGame,ExecPubg,TslGame_BE,TslGame_ZK -ErrorAction SilentlyContinue) {exit 12}
exit 0"""
    result = sp.run(
        [
            SYS / "WindowsPowerShell/v1.0/powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            code,
        ],
        timeout=15,
        creationflags=sp.CREATE_NO_WINDOW,
    )
    messages = {
        10: "Закрой окно «Запрета» и запусти ярлык заново.",
        11: "Отключи подключение Happ и запусти ярлык заново.",
        12: "Сначала выйди из запущенной игры.",
    }
    if result.returncode:
        raise RuntimeError(messages.get(result.returncode, "Не удалось проверить сеть."))


# A random local event signals readiness. Steam always runs in the unelevated parent.
def notify(token, suffix):
    ev = K.OpenEventW(2, False, "Local\\PUBGLobbyHelper_" + token + suffix)
    if not ev:
        return False
    try:
        return bool(K.SetEvent(ev))
    finally:
        K.CloseHandle(ev)


def wait_dns(ips):
    for attempt in range(10):
        try:
            if all(
                {a[4][0] for a in socket.getaddrinfo(d, 443, socket.AF_INET, socket.SOCK_STREAM)}
                == {ips[d]}
                for d in DOMAINS
            ):
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError("Windows не применила адреса. Настройки будут возвращены.")


def monitor():
    start = time.monotonic()
    while not game_running():
        if time.monotonic() - start > 210:
            raise RuntimeError("Steam не запустил PUBG за 3,5 минуты.")
        time.sleep(3)
    print("Игра запущена. Можно свернуть это окно. После выхода верну hosts.", flush=True)
    misses = 0
    while misses < 2:
        time.sleep(6)
        misses = 0 if game_running() else misses + 1


def worker(token, restore):
    K.CreateMutexW.restype = PTR
    K.CreateMutexW.argtypes = [PTR, ct.c_int, STR]
    guard = K.CreateMutexW(None, False, "Global\\PUBGLobbyHelperSessionV1")
    if not guard:
        raise ct.WinError(ct.get_last_error())
    try:
        if ct.get_last_error() == 183:
            raise RuntimeError("Ярлык уже запущен. Дождись закрытия первого окна.")
        run_session(token, restore)
    finally:
        K.CloseHandle(guard)


def run_session(token, restore):
    if not S.IsUserAnAdmin():
        raise RuntimeError("Нужны права администратора для hosts.")
    if not restore:
        check_network()
    elif game_running():
        raise RuntimeError("Выйди из PUBG перед восстановлением.")
    if remove_entries(HOSTS):
        print("Убраны предыдущие записи ярлыка.")
    if restore:
        notify(token, "ok")
        return
    ips = select_ips()
    check_network()
    control = ct.WINFUNCTYPE(ct.c_int, ct.c_uint32)

    @control
    def on_close(event):
        try:
            remove_entries(HOSTS)
        except Exception:
            return 0
        return 0

    if not K.SetConsoleCtrlHandler(on_close, True):
        raise ct.WinError(ct.get_last_error())
    try:
        install(HOSTS, ips)
        wait_dns(ips)
        if not notify(token, "ok"):
            raise RuntimeError("Окно запуска уже закрыто.")
        print("Адреса проверены. Жду запуск через Steam. Оставь это окно открытым.", flush=True)
        monitor()
    finally:
        try:
            if remove_entries(HOSTS):
                print("Временные адреса удалены.", flush=True)
        finally:
            K.SetConsoleCtrlHandler(on_close, False)


def launch(restore):
    if S.IsUserAnAdmin():
        raise RuntimeError("Открой ярлык обычным двойным щелчком.")
    if not restore:
        check_network()
    token = secrets.token_hex(16)
    events = [
        K.CreateEventW(None, True, False, "Local\\PUBGLobbyHelper_" + token + s)
        for s in ("ok", "done")
    ]
    if not all(events):
        raise ct.WinError(ct.get_last_error())
    action = "restore" if restore else "play"
    params = sp.list2cmdline(
        ["-I", "-S", "-X", "utf8", str(Path(__file__).resolve()), action, token]
    )
    print("Подтверди запрос Windows от Python для временных записей PUBG в hosts.", flush=True)
    result = S.ShellExecuteW(None, "runas", sys.executable, params, str(SYS), 1)
    if not result or result <= 32:
        raise RuntimeError("Запуск отменён.")
    state = K.WaitForMultipleObjects(2, (PTR * 2)(*events), False, 160000)
    for ev in events:
        K.CloseHandle(ev)
    if state == 1:
        return 1
    if state != 0:
        raise RuntimeError("Проверка заняла слишком много времени.")
    if restore:
        print("Временных записей PUBG в hosts нет.")
        time.sleep(3)
    else:
        os.startfile("steam://rungameid/578080")
    return 0


def main():
    K.SetConsoleTitleW("PUBG | Прямое подключение без VPN и Запрета")
    restore = sys.argv[1:2] == ["restore"]
    elevated = (
        len(sys.argv) == 3
        and sys.argv[1] in ("restore", "play")
        and bool(re.fullmatch("[0-9a-f]{32}", sys.argv[2]))
    )
    try:
        if sys.argv[1:] in ([], ["check"]):
            if S.IsUserAnAdmin():
                raise RuntimeError("Для проверки открой обычное окно без прав администратора.")
            check_network()
            select_ips()
            print("Все три проверки пройдены. Файл hosts не менялся. Для игры запусти Play.cmd.")
            return
        if not elevated and sys.argv[1:] not in (["play"], ["restore"]):
            raise ValueError("Использование: pubg_lobby.py [check | play | restore]")
        if elevated:
            worker(sys.argv[2], restore)
        else:
            sys.exit(launch(restore))
    except (KeyboardInterrupt, EOFError):
        pass
    except Exception as exc:
        print("Ошибка.", exc, flush=True)
        if elevated and sys.stdin.isatty():
            input("Нажми Enter, чтобы закрыть окно.")
        sys.exit(1)
    finally:
        if elevated:
            notify(sys.argv[2], "done")


if __name__ == "__main__":
    main()
