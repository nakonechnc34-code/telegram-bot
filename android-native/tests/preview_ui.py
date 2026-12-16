"""Android launcher smoke: two real app UIDs, isolated synthetic data and separate vaults."""
import re
import subprocess as sp
import sys
import time
import xml.etree.ElementTree as ET

ADB = sys.argv[1]
WORK = "ru.wokker.nativepilot"
TEST = WORK + ".test"
ACTIVITY = "ru.wokker.nativepilot.MainActivity"


def shell(*args):
    return sp.check_output([ADB, "shell", *args], timeout=30, text=True)


def launch(pkg, *, fresh_process=False):
    if fresh_process:
        shell("am", "force-stop", pkg)
    shell("am", "start", "-W", "-n", f"{pkg}/{ACTIVITY}", "-a", "android.intent.action.MAIN",
          "-c", "android.intent.category.LAUNCHER")


def nodes():
    dump = "/sdcard/wokker-preview.xml"
    shell("rm", "-f", dump)
    try:
        shell("uiautomator", "dump", dump)
        return list(ET.fromstring(shell("cat", dump)).iter("node"))
    except (sp.CalledProcessError, ET.ParseError):
        return []


def labels(n):
    return n.get("text", ""), n.get("content-desc", "")


def find(label, *, scroll=False):
    end = time.monotonic() + 45
    while time.monotonic() < end:
        current = nodes()
        for n in current:
            if label.casefold() in (text.casefold() for text in labels(n)):
                return n
        if scroll:
            height = 800
            shell("input", "swipe", "180", str(height*3//4), "180", str(height//4), "350")
        time.sleep(.2)
    raise AssertionError((label, [x for n in current for x in labels(n) if x]))


def tap(label, *, scroll=False):
    l, t, r, b = map(int, re.findall(r"\d+", find(label, scroll=scroll).get("bounds")))
    shell("input", "tap", str((l+r)//2), str((t+b)//2))
    time.sleep(.3)


def expect_no(*names):
    present={name.casefold() for node in nodes() for name in labels(node) if name}
    assert present and not present.intersection(name.casefold() for name in names), present


def logout():
    tap("Профиль")
    tap("Выйти из Wokker", scroll=True)
    tap("Выйти")


def main():
    shell("wm", "size", "360x800")
    shell("settings", "put", "system", "font_scale", "1.0")
    shell("settings", "put", "system", "screen_off_timeout", "600000")
    found = dict(re.findall(r"^package:(\S+) uid:(\d+)", shell("pm", "list", "packages", "-U"), re.M))
    assert found[WORK] != found[TEST], found
    launch(WORK)
    find("Вход для сотрудников")
    tap("Рабочий логин")
    shell("input", "text", "fixture12")
    tap("Рабочий пароль")
    shell("input", "text", "testOnly42")
    shell("input", "keyevent", "4")
    tap("Войти", scroll=True)
    find("Разделы")

    launch(TEST)
    find("Wokker Тест")
    expect_no("Рабочий логин", "Рабочий пароль", "Проверить обновления")
    # Turn off emulator network after work sign-in. Test preview must not need a connection.
    shell("svc", "wifi", "disable")
    shell("svc", "data", "disable")
    try:
        tap("Войти как ТУ")
        find("Wokker Тест · демоданные")
        tap("Рестораны")
        tap("Северный")
        find("Открыть на карте")
        tap("Позвонить")
        find("Открыть на карте")  # Still in our sheet; no Intent left the app.
        tap("Закрыть")
        tap("Главная")
        tap("Заказы", scroll=True)
        tap("Лидер", scroll=True)
        find("Назад к заказам")
        tap("Назад к заказам")
        tap("На портал")
        tap("Моя команда", scroll=True)
        find("Анна Л.", scroll=True)
        tap("Профиль")
        find("Алексей К. · демо")
        find("Рабочий канал обновлений недоступен", scroll=True)
        expect_no("Проверить обновления", "Обновить")
        launch(TEST, fresh_process=True)
        find("Wokker Тест · демоданные")
        logout()
        find("Войти как ТУ")
    finally:
        shell("svc", "wifi", "enable")
        shell("svc", "data", "enable")

    launch(WORK, fresh_process=True)
    find("Разделы")  # Preview logout did not clear the work vault or invalidate its fixture ticket.
    tap("Профиль")
    find("Проверить обновления", scroll=True)
    logout()
    find("Вход для сотрудников")
    launch(TEST, fresh_process=True)
    tap("Войти как ТУ")
    find("Wokker Тест · демоданные")
    launch(WORK, fresh_process=True)
    find("Вход для сотрудников")  # Preview login did not recreate work state.
    print("PASS: two launchers and UIDs; offline TU preview, preserved work session, unrelated logout, no shared updater")


if __name__ == "__main__":
    main()
