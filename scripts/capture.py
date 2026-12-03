"""Capture real local screens, or record a short segment of the persisted replay."""

import argparse
from pathlib import Path
import shutil
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect


def capture(url, out, record=False):
    target = urlsplit(url)
    if target.scheme != "http" or target.hostname not in (
        "127.0.0.1",
        "localhost",
        "::1",
    ):
        raise ValueError("Требуется локальный URL Token Arena")
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        for size, views in [
            (
                (1440, 900),
                [
                    "arena",
                    "atlas",
                    "alliance",
                    "price",
                    "replay",
                    "library",
                    "article",
                    "control",
                ],
            ),
            ((390, 844), ["arena", "atlas", "alliance", "price"]),
        ]:
            context = browser.new_context(viewport=dict(zip(("width", "height"), size)))
            page = context.new_page()
            page.goto(url)
            expect(page.locator("#mark .badge")).to_be_visible()
            for view in views:
                page.evaluate("v=>location.hash=v", view)
                expect(page.locator('nav a[aria-current="page"]')).to_have_attribute(
                    "href", "#" + view
                )
                if view == "arena":
                    expect(
                        page.get_by_role("heading", name="Арена", exact=True)
                    ).to_be_visible()
                if view == "atlas":
                    expect(page.locator(".matrix")).to_be_visible()
                if view == "replay":
                    page.locator("#repeat").select_option("R2-01")
                if view == "library":
                    expect(page.locator("#results tbody tr").first).to_be_visible()
                page.evaluate(
                    "Promise.all(Array.from(document.images,im=>im.decode().catch(()=>{})))"
                )
                page.screenshot(
                    path=out / f"{view}-{size[0]}.png", animations="disabled"
                )
            context.close()
        if record:
            context = browser.new_context(
                viewport={"width": 1280, "height": 800},
                record_video_dir=out,
                record_video_size={"width": 1280, "height": 800},
            )
            page = context.new_page()
            page.goto(url + "#replay")
            page.locator("#repeat").select_option("R2-01")
            page.locator("#speed").select_option("4")
            page.locator("#play").click()
            page.wait_for_timeout(4500)
            video = page.video
            context.close()
            video.path().replace(out / "replay.webm")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--out", type=Path, default=Path("evidence"))
    parser.add_argument("--record", action="store_true")
    a = parser.parse_args()
    capture(a.url, a.out, a.record)
