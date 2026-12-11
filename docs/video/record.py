"""Record the fulfillment demo with Playwright, Chromium, and ffprobe."""

from __future__ import annotations

import argparse
import json
import os
import re
import runpy
import socket
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from io import BytesIO
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from PIL import Image
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "examples" / "app.py"
OUTPUT = Path(
    os.environ.get("OPENUI_VIDEO_OUTPUT", ROOT.parent / "openui-streamlit-videos" / "footage")
)
SCREENSHOTS = ROOT / "docs" / "screenshots"
BROWSERS = Path(os.environ.get("OPENUI_PLAYWRIGHT_BROWSERS") or "/nonexistent")
CHROME_LIBS = Path(os.environ.get("OPENUI_CHROME_LIBS") or "/nonexistent")
FRAME = {"width": 1920, "height": 1080}
LIVE = "Live · Mistral GLM Flash"
REPLAY = "Replay (offline)"
EXAMPLE = runpy.run_path(str(APP))
PROMPTS = EXAMPLE["LIVE_PROMPTS"]
CHAT = "stChatMessage"
CHART = "stVegaLiteChart"
GRID = "stDataFrame"


@contextmanager
def streamlit() -> Iterator[str]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "OPENUI_BASE_URL": EXAMPLE["DEMO_BASE_URL"],
        "OPENUI_MODEL": EXAMPLE["DEMO_MODEL"],
        "OPENUI_API_KEY": os.environ.get("OPENUI_API_KEY") or "x",
    }
    with (OUTPUT / ".streamlit.log").open("w") as log:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                str(APP),
                "--server.headless=true",
                "--server.address=127.0.0.1",
                f"--server.port={port}",
                "--browser.gatherUsageStats=false",
                "--server.fileWatcherType=none",
            ],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = monotonic() + 30
            opener = build_opener(ProxyHandler({}))
            while server.poll() is None and monotonic() < deadline:
                try:
                    with opener.open(f"{url}/_stcore/health", timeout=1):
                        break
                except URLError:
                    sleep(0.2)
            else:
                raise RuntimeError(f"Streamlit startup failed. See {log.name}")
            yield url
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


class Shot:
    def __init__(self, page: Page, started: float):
        self.page = page
        self.started = started
        self.cues: dict[str, float] = {}

    def cue(self, label: str, *, at: float | None = None) -> None:
        self.cues[label] = round(monotonic() - self.started if at is None else at, 3)
        print(f"  {self.cues[label]:.3f}s  {label}", flush=True)

    def hold(self, seconds: float = 1.25) -> None:
        self.page.wait_for_timeout(seconds * 1000)

    def screenshot(self, name: str) -> None:
        SCREENSHOTS.mkdir(parents=True, exist_ok=True)
        with Image.open(BytesIO(self.page.screenshot())) as screenshot:
            screenshot.thumbnail((1440, 810), Image.Resampling.LANCZOS)
            screenshot.save(SCREENSHOTS / f"{name}.png", optimize=True)

    def sidebar_choice(self, label: str) -> None:
        self.page.get_by_test_id("stSidebar").get_by_text(label, exact=True).click()

    def ask(self, name: str) -> None:
        expect(
            self.page.get_by_text(f"Live model · {EXAMPLE['DEMO_MODEL']}", exact=True)
        ).to_be_visible()
        chat = self.page.get_by_placeholder("Ask OpenUI")
        chat.fill(PROMPTS[name])
        self.hold(0.8)
        self.cue("Prompt submitted")
        chat.press("Enter")

    def answer(self, turn: int = 1) -> Locator:
        return self.page.get_by_test_id(CHAT).nth(turn * 2 - 1)

    def expander(
        self, label: str | re.Pattern[str], scope: Page | Locator | None = None
    ) -> Locator:
        return (
            (scope or self.page)
            .get_by_test_id("stExpander")
            .filter(has_text=label)
            .locator("summary")
        )

    def finished(self, turn: int = 1) -> None:
        answer = self.answer(turn)
        expect(self.expander("Edit this answer", answer)).to_be_visible(timeout=45_000)
        expect(answer.get_by_test_id("stException")).to_have_count(0)
        expect(answer.get_by_text(re.compile(r"Answer failed|Parser diagnostics"))).to_have_count(0)

    def dashboard(self) -> None:
        page = self.page
        # Capture when each section first draws, including short-lived previews.
        page.evaluate(
            """() => {
                window.openuiStages = {};
                const check = () => {
                    const answer = document.querySelectorAll('[data-testid="stChatMessage"]')[1];
                    if (!answer) return;
                    const selectors = {
                        'KPI cards visible': '[data-testid="stMetric"]',
                        'Bar chart visible': '[data-testid="stVegaLiteChart"] .mark-rect path',
                        'Hub table visible': '[data-testid="stDataFrame"] canvas',
                    };
                    for (const [name, selector] of Object.entries(selectors)) {
                        if (answer.querySelectorAll(selector).length >=
                            (name === 'KPI cards visible' ? 3 : 1)) {
                            window.openuiStages[name] ??= performance.now();
                        }
                    }
                };
                new MutationObserver(check).observe(document.body, {
                    subtree: true, childList: true, attributes: true,
                    attributeFilter: ['class'],
                });
            }"""
        )
        self.ask("dashboard")
        self.finished()
        page.wait_for_function("Object.keys(window.openuiStages).length === 3")
        stages, now = page.evaluate("() => [window.openuiStages, performance.now()]")
        elapsed = monotonic() - self.started
        for label, at in sorted(stages.items(), key=lambda item: item[1]):
            self.cue(label, at=elapsed - (now - at) / 1000)
        metrics = stages["KPI cards visible"]
        chart = stages["Bar chart visible"]
        table = stages["Hub table visible"]
        if not metrics < chart < table:
            raise RuntimeError(f"The dashboard did not stream in the requested order: {stages}")
        answer = self.answer()
        answer.get_by_test_id("stMetric").first.scroll_into_view_if_needed()
        self.screenshot("dashboard")
        self.hold(2)
        button = answer.get_by_role("button", name="Show the Reno shift checklist", exact=True)
        button.scroll_into_view_if_needed()
        button.hover()
        self.hold()
        self.cue("Follow-up button clicked")
        button.click()
        self.finished(2)
        followup = self.answer(2)
        for value in ("07:30", "07:45", "08:00"):
            expect(followup.get_by_text(value, exact=False).first).to_be_visible()
        followup.scroll_into_view_if_needed()
        self.cue("Reno shift checklist visible")

    def form(self) -> None:
        self.ask("form")
        self.finished()
        answer = self.answer()
        note = answer.get_by_role("textbox", name="Handoff note")
        email = answer.get_by_role("textbox", name="Email (optional)")
        submit = answer.get_by_role("button", name="Send handoff", exact=True)
        expect(submit).to_be_disabled()
        note.press_sequentially("Too short", delay=95)
        note.press("Tab")
        expect(answer.get_by_text("Must be at least 10", exact=False)).to_be_visible()
        expect(submit).to_be_disabled()
        self.cue("Short note blocks submission")
        self.hold()
        note.fill("")
        note.press_sequentially("Check the Portland backlog.", delay=65)
        note.press("Tab")
        email.press_sequentially("wrong-email", delay=75)
        email.press("Tab")
        expect(answer.get_by_text("Please enter a valid email", exact=False)).to_be_visible()
        expect(submit).to_be_disabled()
        self.cue("Invalid email blocks submission")
        self.screenshot("validation")
        self.hold(2)
        email.fill("")
        email.press_sequentially("shift@example.com", delay=65)
        email.press("Tab")
        expect(submit).to_be_enabled()
        self.cue("Valid fields enable submission")
        self.hold()
        submit.click()
        self.finished(2)
        received = self.answer(2).get_by_text(re.compile("handoff received", re.I)).first
        expect(received).to_be_visible()
        expect(
            self.answer(2).get_by_text("Check the Portland backlog.", exact=False).first
        ).to_be_visible()
        received.scroll_into_view_if_needed()
        self.cue("Assistant confirms the submitted note")

    def query(self) -> None:
        self.ask("query")
        self.finished()
        page, answer = self.page, self.answer()
        selector = answer.get_by_role("combobox")
        table = answer.get_by_test_id(GRID)

        def select(region: str) -> None:
            selector.click()
            page.get_by_role("option", name=region, exact=True).click()

        expect(answer.get_by_text("Hubs: 3", exact=True)).to_be_visible()
        expect(table).to_be_visible()
        self.cue("All three hubs loaded")
        self.hold()
        self.cue("Coastal filter selected")
        select("Coastal")
        expect(answer.get_by_text("Hubs: 2", exact=True)).to_be_visible()
        expect(table).to_be_visible()
        self.cue("Coastal refetch shows two hubs")
        self.screenshot("query")
        self.hold(2)
        self.expander("Demo controls", page.get_by_test_id("stSidebar")).click()
        page.get_by_role("button", name="Fail next shipment query").click()
        expect(page.get_by_text("The next shipment request will fail once.")).to_be_visible()
        self.cue("Inland filter selected with one-shot failure armed")
        select("Inland")
        error = answer.get_by_text("Simulated shipment service outage", exact=False)
        expect(error).to_be_visible()
        retry = answer.get_by_role("button", name=re.compile(r"^Retry "))
        expect(retry).to_be_enabled()
        self.cue("Query error and Retry visible")
        self.hold(2)
        self.cue("Retry clicked")
        retry.click()
        expect(error).to_be_hidden()
        expect(answer.get_by_text("Hubs: 1", exact=True)).to_be_visible()
        expect(table).to_be_visible()
        self.cue("Retry recovers and shows one hub")

    def edit(self) -> None:
        self.ask("dashboard")
        self.finished()
        answer = self.answer()
        chart = answer.get_by_test_id(CHART)
        expect(chart.locator(".mark-rect path").first).to_be_visible()
        note = answer.get_by_role("textbox", name="Draft handoff note")
        draft = "Keep the Portland handoff note."
        note.press_sequentially(draft, delay=70)
        note.press("Tab")
        expect(note).to_have_value(draft)
        self.cue("Draft note entered beside the original bar chart")
        self.hold()
        self.expander("Edit this answer", answer).click()
        edit = answer.get_by_role("textbox", name="Describe the change")
        edit.fill(EXAMPLE["EDIT_PROMPT"])
        self.hold()
        self.cue("Chart edit submitted")
        answer.get_by_role("button", name="Apply edit", exact=True).click()
        expect(chart.locator(".mark-line path").first).to_be_visible(timeout=45_000)
        expect(note).to_have_value(draft)
        expect(self.page.get_by_test_id(CHAT)).to_have_count(2)
        chart.evaluate("(node) => node.scrollIntoView({block: 'center'})")
        self.cue("Line chart visible and draft note preserved")
        self.screenshot("edit")

    def custom(self) -> None:
        self.sidebar_choice("Custom component")
        page = self.page
        expect(page.get_by_text("Doubled score: 6", exact=True)).to_be_visible()
        self.cue("Custom feedback component visible")
        self.hold()
        slider = page.get_by_role("slider")
        slider.press("ArrowRight")
        expect(page.get_by_text("Doubled score: 8", exact=True)).to_be_visible()
        self.cue("Custom function recomputes the score")
        page.get_by_role("button", name="Record score").click()
        expect(page.get_by_text("Recorded score: 4", exact=True)).to_be_visible()
        self.cue("Custom action records the score")
        self.hold()
        self.expander("System prompt").click()
        code = page.get_by_test_id("stCode").locator("code")
        expect(code).to_contain_text("Feedback(label: string")
        code.evaluate(
            """code => {
                const walker = document.createTreeWalker(code, NodeFilter.SHOW_TEXT);
                for (let node = walker.nextNode(); node; node = walker.nextNode()) {
                    const start = node.textContent.indexOf('Feedback(label:');
                    if (start < 0) continue;
                    const row = document.createRange();
                    row.setStart(node, start);
                    row.setEnd(node, start + 'Feedback'.length);
                    let box = code.parentElement;
                    while (box && !(
                        box.scrollHeight > box.clientHeight &&
                        /auto|scroll/.test(getComputedStyle(box).overflowY)
                    )) box = box.parentElement;
                    if (!box) throw new Error('Missing system prompt scroll container');
                    box.scrollTop += row.getBoundingClientRect().top -
                        box.getBoundingClientRect().top - 30;
                    return;
                }
                throw new Error('Missing Feedback declaration');
            }"""
        )
        self.cue("System prompt shows the registered component")
        self.screenshot("custom-component")

    def theme(self) -> None:
        page = self.page
        sidebar = page.get_by_test_id("stSidebar")
        sidebar.get_by_role("combobox").click()
        page.get_by_role("option", name="Sample replay · Fulfillment and handoff").click()
        expect(page.get_by_test_id(CHART).locator(".mark-rect path").first).to_be_visible()
        expect(page.get_by_text("✓ report · Complete", exact=True)).to_be_visible()
        main = page.get_by_role("main")
        main.evaluate("(element) => element.scrollTo(0, 0)")
        app = page.get_by_test_id("stApp")
        light = app.evaluate("(node) => getComputedStyle(node).backgroundColor")
        expect(sidebar.get_by_role("radio", name=REPLAY)).to_be_checked()
        self.cue("Sample dashboard in light mode")
        self.hold(2)
        page.emulate_media(color_scheme="dark")
        page.wait_for_function(
            """light => getComputedStyle(document.querySelector('[data-testid="stApp"]'))
                .backgroundColor !== light""",
            arg=light,
        )
        expect(page.get_by_test_id(CHART).locator(".mark-rect path").first).to_be_visible()
        main.evaluate("(element) => element.scrollTo(0, 0)")
        self.cue("Same sample dashboard in dark mode")
        self.screenshot("dark-theme")

    def diagnostics(self) -> None:
        self.sidebar_choice("Diagnostics")
        report = self.page.get_by_text("Oakland shipped 512 orders.", exact=True)
        expect(report).to_be_visible()
        self.cue("Valid shipment UI visible")
        self.hold()
        self.expander(re.compile(r"Parser diagnostics · 1 rejected statement")).click()
        expect(self.page.get_by_text(re.compile(r"3:1 +Expected an expression"))).to_be_visible()
        self.cue("Parser reports the rejected third line")
        self.hold()
        self.expander("OpenUI debug").click()
        expect(self.page.get_by_text("broken = @", exact=False)).to_be_visible()
        expect(report).to_be_visible()
        self.cue("Inspector shows the bad source alongside valid UI")


SHOTS = {
    "dashboard": ("a-live-dashboard", LIVE, Shot.dashboard),
    "form": ("b-live-form", LIVE, Shot.form),
    "query": ("c-live-query", LIVE, Shot.query),
    "edit": ("d-live-edit", LIVE, Shot.edit),
    "custom": ("e-custom-component", "Offline example", Shot.custom),
    "theme": ("f-theme", REPLAY, Shot.theme),
    "diagnostics": ("g-diagnostics", "Offline example", Shot.diagnostics),
}


def duration(video: Path) -> float:
    return float(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video),
            ],
            text=True,
        )
    )


def record(browser: Browser, url: str, scene: str) -> None:
    name, source, action = SHOTS[scene]
    print(f"Recording {name}", flush=True)
    context = browser.new_context(
        viewport=FRAME, color_scheme="light", record_video_dir=OUTPUT, record_video_size=FRAME
    )
    started = monotonic()
    page = context.new_page()
    shot = Shot(page, started)
    page.set_default_timeout(15_000)
    expect.set_options(timeout=15_000)
    succeeded = False
    try:
        page.goto(url + ("?source=live" if source == LIVE else ""), wait_until="domcontentloaded")
        choice = "Live LLM" if source == LIVE else REPLAY
        expect(page.get_by_role("radio", name=choice, exact=True)).to_be_checked()
        action(shot)
        shot.hold(2)
        succeeded = True
    except Exception:
        with suppress(Exception):
            page.screenshot(path=OUTPUT / f".failed-{name}.png", timeout=3000)
        raise
    finally:
        context.close()
        assert page.video is not None
        if succeeded:
            page.video.save_as(OUTPUT / f"{name}.webm")
        page.video.delete()
    clip = {
        "file": f"{name}.webm",
        "source": source,
        "viewport": FRAME,
        "duration_seconds": duration(OUTPUT / f"{name}.webm"),
        "cues": shot.cues,
    }
    (OUTPUT / f"{name}.timing.json").write_text(json.dumps(clip, indent=2) + "\n")


def write_shot_list() -> None:
    lines = [
        "# Streamlit demo footage",
        "",
        "| Capture | Duration | Source | Cue times |",
        "| --- | ---: | --- | --- |",
    ]
    for name, _, _ in SHOTS.values():
        timings = OUTPUT / f"{name}.timing.json"
        if timings.exists():
            clip = json.loads(timings.read_text())
            cues = "<br>".join(f"{value:.3f}s · {label}" for label, value in clip["cues"].items())
            lines.append(
                f"| [{name}.webm]({name}.webm) | {clip['duration_seconds']:.2f}s | "
                f"{clip['source']} | {cues} |"
            )
    (OUTPUT / "SHOTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenes", nargs="*", metavar="SCENE", help=", ".join(SHOTS))
    parser.add_argument("--chromium", type=Path, help="Path to a Chromium executable")
    options = parser.parse_args()
    scenes = options.scenes or list(SHOTS)
    if unknown := set(scenes) - SHOTS.keys():
        parser.error(f"Unknown scenes: {', '.join(sorted(unknown))}")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    if BROWSERS.exists():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(BROWSERS))
    env = dict(os.environ)
    if CHROME_LIBS.is_dir():
        env["LD_LIBRARY_PATH"] = os.pathsep.join(
            filter(None, (str(CHROME_LIBS), env.get("LD_LIBRARY_PATH")))
        )
    bundled = sorted(BROWSERS.glob("chromium_headless_shell-*/chrome-*/chrome-headless-shell"))
    chromium = options.chromium or next(iter(reversed(bundled)), None)
    failed = []
    with streamlit() as url, sync_playwright() as playwright:
        with playwright.chromium.launch(
            executable_path=chromium, env=env, args=["--no-proxy-server", "--disable-dev-shm-usage"]
        ) as browser:
            for scene in scenes:
                try:
                    record(browser, url, scene)
                except Exception as error:
                    failed.append(scene)
                    print(f"{scene}: {error}", file=sys.stderr, flush=True)
                else:
                    write_shot_list()
    if failed:
        raise SystemExit(f"Capture failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
