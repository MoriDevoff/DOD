"""Optional browser regression checks. Uses installed Chrome and a temporary SQLite database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter

from flask_migrate import upgrade
from playwright.sync_api import sync_playwright
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

from whereiam import create_app
from whereiam.seed import seed_if_empty
from whereiam.models import Account
from whereiam.storage import db


def check_game(page, base, mode, player):
    dialogs = []
    errors = []
    def accept(dialog):
        dialogs.append(dialog.message)
        dialog.accept()

    def fits():
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), page.url

    page.on("console", lambda msg: errors.append(msg.text) if "Content Security Policy" in msg.text else None)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", accept)
    page.goto(base, wait_until="domcontentloaded")
    fits()
    if player:
        page.click('a[href="/player/register"]')
        page.fill("[name=username]", "Profile")
        page.fill("[name=password]", "testing-only")
        page.fill("[name=repeat]", "testing-only")
        page.click("form button")
        page.wait_for_url(base + "/")
    page.click('a[href="/play/"]')
    fits()
    if not player:
        page.route("**/photo/*", lambda route: route.abort(), times=1)
    page.click(f'form[action="/play/start/{mode}/"] button')
    page.wait_for_url(base + f"/play/{mode}/")
    seen = set()
    timings = []
    for number in range(1, 6):
        page.locator("canvas.leaflet-tile-loaded[data-block]").first.wait_for()
        fits()
        photo = page.locator(".photo-section img")
        if number == 1 and not player:
            page.locator("#retry-photo").wait_for()
            page.locator("#map").click(position={"x": 85, "y": 123})
            assert page.locator("#confirm-btn").is_disabled()
            page.click("#retry-photo")
        page.wait_for_function("document.querySelector('.photo-section img').naturalWidth > 0")
        src = photo.get_attribute("src")
        assert src not in seen
        seen.add(src)
        page.locator("#map").click(position={"x": 145, "y": 153})
        if number == 1 and not player:
            page.locator("#confirm-btn").dblclick(delay=85)
        else:
            page.click("#confirm-btn")
        page.locator("#round-result:not(.hidden)").wait_for()
        assert page.locator(".leaflet-overlay-pane path").count() == 3
        if number < 5:
            def drop_reply(route):
                # Commit on the temporary server, but lose the response in transit.
                route.fetch()
                route.abort()

            total = page.inner_text("#sum")
            if number == 1 and not player:
                page.route(base + f"/play/{mode}/", drop_reply, times=1)
                page.click("#confirm-btn")
                page.get_by_text("Нет ответа от игры", exact=False).wait_for()
            started = perf_counter()
            with page.expect_navigation(wait_until="domcontentloaded"):
                page.click("#confirm-btn")
            page.locator(".photo-section img").wait_for()
            timings.append(perf_counter() - started)
            assert page.inner_text("#sum") == total
            assert f"Раунд {number + 1} из 5" in page.inner_text(".round-info")
            if number == 1 and not player:
                source = photo.get_attribute("src")
                page.go_back(wait_until="domcontentloaded")
                page.click(".resume")
                page.wait_for_url(base + f"/play/{mode}/")
                assert photo.get_attribute("src") == source
                assert page.inner_text("#sum") == total
    print("Next button including browser", timings)
    page.click("#confirm-btn")
    if player:
        assert page.input_value("#player-name") == "Profile"
    else:
        page.fill("#player-name", "   ")
        page.press("#player-name", "Enter")
        page.get_by_text("Введите имя от 1", exact=False).wait_for()
        page.fill("#player-name", "W" * 50)
    page.click("#submit-name")
    page.locator("#confirmation").wait_for()
    assert page.inner_text("#confirmation").endswith("Место: 1")
    assert page.locator(".modal-content").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    receipt = page.inner_text("#confirmation").split(". ", 1)[1]
    page.reload(wait_until="domcontentloaded")
    page.click("#confirm-btn")
    assert page.inner_text("#confirmation").endswith(receipt)
    assert not page.locator("#save-form").is_visible()
    page.click('#receipt a[href="/play/records/"]')
    page.wait_for_url(base + "/play/records/")
    fits()
    name = "Profile" if player else "W" * 50
    assert page.locator(".cell-name").filter(has_text=name).count() == 1
    assert not dialogs, dialogs
    for path in ["/play/how-to-play/", "/authors/"]:
        page.goto(base + path, wait_until="domcontentloaded")
        fits()
        if path == "/authors/":
            page.click("#authors-sources-btn")
            page.locator("#authors-sources-modal a").first.wait_for()
            page.click("#authors-sources-close")
        page.click(".howto-back-btn")
        page.wait_for_url(base + "/")
    assert not errors, errors
    print(mode, page.viewport_size, "OK")


def check_outage(page, base, data):
    page.route("**/map/**", lambda route: route.abort())
    page.goto(base + "/play/", wait_until="domcontentloaded")
    page.click('form[action="/play/start/sfu/"] button')
    page.locator("#retry-map").wait_for()
    photo = page.locator(".photo-section img")
    source = photo.get_attribute("src")
    page.unroute("**/map/**")
    page.click("#retry-map")
    page.locator("canvas.leaflet-tile-loaded[data-block]").first.wait_for()
    assert photo.get_attribute("src") == source
    page.locator("#map").click(position={"x": 120, "y": 138})
    page.reload(wait_until="domcontentloaded")
    page.locator("#confirm-btn:enabled").wait_for()
    page.click("#confirm-btn")
    page.locator("#round-result:not(.hidden)").wait_for()
    total = page.locator("#sum").inner_text()
    page.route("**/leaflet.js", lambda route: route.abort())
    page.reload(wait_until="domcontentloaded")
    page.locator("#retry-map").wait_for()
    assert page.locator("#sum").inner_text() == total
    assert page.locator("#round-result").is_visible()
    page.unroute("**/leaflet.js")
    page.click("#retry-map")
    page.locator(".leaflet-overlay-pane path").first.wait_for()
    assert page.locator(".leaflet-overlay-pane path").count() == 3
    assert photo.get_attribute("src") == source
    assert page.locator("#sum").inner_text() == total
    page.click("#exit-btn")
    page.wait_for_url(base + "/")
    page.route("**/leaflet.js", lambda route: route.abort())
    page.goto(base + "/admin/login")
    page.fill("input[name=username]", "fixture")
    page.fill("input[name=password]", "fixture-only")
    page.locator("form button").click()
    page.goto(base + "/admin/new")
    assert page.locator("#map").is_hidden()
    page.select_option("#mode", "sfu")
    page.fill("#latitude", "56.005")
    page.fill("#longitude", "92.78")
    page.set_input_files("input[type=file]", next((data / "media/photos").glob("*.jpg")))
    page.locator("form.editor button").click()
    page.wait_for_url(base + "/admin/")
    page.unroute("**/leaflet.js")
    page.goto(base + "/admin/new")
    page.locator("canvas.leaflet-tile-loaded[data-block]").first.wait_for()
    page.select_option("#mode", "sfu")
    # Fitting the entire campus on a phone can start at overview zoom 13.
    page.locator(".leaflet-control-zoom-in").click()
    page.locator("canvas[data-block^='13/']").first.wait_for()
    page.locator("#map").click()
    assert page.input_value("#latitude") and page.input_value("#longitude")
    page.locator(".leaflet-marker-icon").wait_for()
    print("Map recovery, manual input and catalog marker OK")


def run(data):
    app = create_app(data)
    with app.app_context():
        upgrade()
        seed_if_empty()
        db.session.add(Account(username="fixture", role="admin",
                               password_hash=generate_password_hash("fixture-only")))
        db.session.commit()
    with make_server("127.0.0.1", 0, app, threaded=True) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", headless=True, args=[
                    "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                ])
                external = []
                loaded = set()

                def local_only(route):
                    if route.request.url.startswith(base + "/"):
                        route.continue_()
                    else:
                        external.append(route.request.url)
                        route.abort()

                def new_page(width, height):
                    page = browser.new_page(viewport={"width": width, "height": height},
                                            service_workers="block")
                    page.context.route("**/*", local_only)
                    page.on("response", lambda r: loaded.add(r.url) if r.ok else None)
                    return page
                print("Chrome", browser.version)
                for width, height, mode in [(390, 844, "sfu"), (1440, 900, "kras")]:
                    page = new_page(width, height)
                    check_game(page, base, mode, player=mode == "kras")
                    page.close()
                page = new_page(390, 844)
                check_outage(page, base, data)
                browser.close()
                assert not external, external
                for path in ["/map/10/", "/map/13/", "/leaflet.js", "/leaflet.css",
                             "/offline-map.js", "cyrillic-wght-normal.woff2"]:
                    assert any(path in url for url in loaded), path
                print("Offline OK: only local requests, both map levels, Leaflet and fonts")
        finally:
            server.shutdown()
            thread.join()
            with app.app_context():
                db.engine.dispose()


if __name__ == "__main__":
    started = perf_counter()
    with TemporaryDirectory() as folder:
        run(Path(folder))
    print("Elapsed seconds", perf_counter() - started)
