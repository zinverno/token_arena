import shutil
import socket
import threading
import time
import pytest
import uvicorn
from playwright.sync_api import sync_playwright, expect
from token_arena.backend import app
from token_arena.analytics import atlas
from token_arena.engine import Engine


@pytest.fixture(scope="module")
def address(full):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app(full.path), log_level="error"))
        th = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        th.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
        server.should_exit = True
        th.join(timeout=4)


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_dashboard_and_replay(full, address, width, height):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(viewport={"width": width, "height": height})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(address)
        expect(page.get_by_text("Синтетические данные", exact=True)).to_be_visible()
        expect(page.get_by_text("144 / 144")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.get_by_role("link", name="Атлас слабостей").click()
        cell = page.locator(".cell").first
        a = atlas(Engine(full).names, full.all("trial"))
        value = a["w"]["Kimi K3"]["Kimi K3"]
        expect(cell).to_contain_text(f"{value['n']} / {value['d']}")
        cell.click()
        page.locator("#drill [data-task]").first.click()
        expect(page.get_by_role("dialog")).to_be_visible()
        page.get_by_role("button", name="Скрыть авторство ответов").click()
        expect(page.get_by_role("heading", name="Ответ 1", exact=True)).to_be_visible()
        page.get_by_role("button", name="Закрыть").click()
        page.locator("#ac").select_option("control")
        expect(cell).to_contain_text(" / 2")
        page.get_by_role("link", name="Конструктор союза").click()
        page.locator("#delta").select_option("down")
        expect(page.locator("#cases tbody tr").first).to_contain_text("Испорчено")
        page.get_by_role("link", name="Цена дружбы").click()
        expect(page.locator("tbody tr")).to_have_count(6)
        requests = []
        page.on("request", lambda r: requests.append(r.url))
        page.get_by_role("link", name="Повтор", exact=True).click()
        page.locator("#repeat").select_option("R2-01")
        seq = int(page.locator("#eventnum").input_value())
        page.locator("#speed").select_option("16")
        page.get_by_role("button", name="Воспроизвести").click()
        page.wait_for_function(f'document.getElementById("eventnum").value > {seq}')
        page.get_by_role("button", name="Пауза", exact=True).click()
        page.locator("#act").select_option("alliance")
        expect(page.locator("#frame")).to_contain_text("Назначение ролей")
        assert not requests
        page.get_by_role("link", name="Для статьи").click()
        page.locator("#fig").select_option("5")
        page.get_by_role("button", name="Скрыть навигацию").click()
        expect(page.locator("nav")).to_be_hidden()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors
        browser.close()


def test_manual_demo_blind_ballot_from_browser(full, address):
    import re

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page()
        page.goto(address + "#control")
        page.locator("#mode").select_option("manual")
        page.get_by_role("button", name="Создать эксперимент").click()
        page.wait_for_url(re.compile("run=demo-"))
        for rd in (3, 1):
            page.get_by_role("button", name="Продолжить демо").click()
            expect(page.locator(f'[data-review^="R{rd}-"]')).to_have_count(
                12, timeout=20000
            )
            for i in range(12):
                b = page.locator("[data-review]").nth(i)
                b.click()
                expect(page.locator("tbody tr").nth(i)).to_contain_text("Утверждено")
        page.get_by_role("button", name="Продолжить демо").click()
        expect(page.get_by_role("heading", name="Слепая оценка")).to_be_visible(
            timeout=20000
        )
        assert not any(
            m in page.locator("body").inner_text() for m in Engine(full).names
        )
        for option in page.locator('input[value="yes"]').all():
            option.check()
        page.locator('input[value="no"]').last.check()
        with page.expect_response(
            lambda r: (
                "/api/ballot" in r.url
                and r.request.method == "POST"
                and r.status == 200
            )
        ):
            page.get_by_role("button", name="Сохранить оценку").click()
        browser.close()
