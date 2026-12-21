"""Hold N signed-in dashboard sessions without a browser (a browser per session does not fit on one laptop).

Speaks Streamlit's websocket protocol, so each session is a real server-side session: it signs in through the login form,
gets the full dashboard rendered, then reloads it every --think seconds. Page-load time as seen by a person is measured
separately with real browsers (experiments/dashboard_load.py) while these sessions are held.

Runs inside the dashboard image (it has the Streamlit message types):

    docker compose run --rm --no-deps -v ./experiments:/exp -e DASH_PASSWORD dashboard \
        python /exp/dashboard_ws.py --sessions 32 --hold 120
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
import statistics
import time

import websockets
from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

MARKER = "VMs monitored"


class Session:
    def __init__(self, url: str, origin: str) -> None:
        self.url, self.origin = url, origin
        self.widgets: dict[str, str] = {}          # label -> widget id

    async def open(self) -> None:
        self.ws = await websockets.connect(self.url, subprotocols=["streamlit"], origin=self.origin,
                                           max_size=None, open_timeout=60, ping_interval=None)

    async def run(self, values: dict[str, str] | None = None, press: str = "", want: str = "") -> float:
        """Ask for one script run and read until it finishes (and `want` has been rendered). Returns seconds."""
        msg = BackMsg()
        msg.rerun_script.query_string = ""
        for label, value in (values or {}).items():
            state = msg.rerun_script.widget_states.widgets.add()
            state.id, state.string_value = self.widgets[label], value
        if press:
            state = msg.rerun_script.widget_states.widgets.add()
            state.id, state.trigger_value = self.widgets[press], True
        t0 = time.perf_counter()
        await self.ws.send(msg.SerializeToString())
        seen = not want
        while True:
            fwd = ForwardMsg.FromString(await asyncio.wait_for(self.ws.recv(), 120))
            kind = fwd.WhichOneof("type")
            if kind == "delta" and fwd.delta.WhichOneof("type") == "new_element":
                element = fwd.delta.new_element
                name = element.WhichOneof("type")
                body = getattr(element, name)
                label = getattr(body, "label", "")
                if name in ("text_input", "button"):
                    self.widgets[label] = body.id
                if name == "exception":
                    raise RuntimeError(f"dashboard raised: {body.message[:200]}")
                seen = seen or label == want
            elif kind == "script_finished" and seen and fwd.script_finished == ForwardMsg.FINISHED_SUCCESSFULLY:
                return time.perf_counter() - t0

    async def sign_in(self, user: str, password: str) -> float:
        await self.open()
        await self.run()
        ids = {label.split(" (")[0]: label for label in self.widgets}
        return await self.run({ids["API key or username"]: user, ids["Password"]: password},
                              press="Sign in", want=MARKER)


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ws://nginx:8501/_stcore/stream")
    ap.add_argument("--origin", default="http://nginx:8501")
    ap.add_argument("--user", default="dash-analyst")
    ap.add_argument("--sessions", type=int, required=True)
    ap.add_argument("--think", type=float, default=60.0, help="seconds between reloads in each session")
    ap.add_argument("--ramp", type=float, default=1.0, help="seconds between sign-ins")
    ap.add_argument("--hold", type=float, default=120.0, help="seconds to stay signed in after the last sign-in")
    a = ap.parse_args()
    password = os.environ["DASH_PASSWORD"]
    logins: list[float] = []
    reloads: list[float] = []
    failures: list[str] = []
    stop = asyncio.Event()

    async def one(i: int) -> None:
        await asyncio.sleep(i * a.ramp)
        s = Session(a.url, a.origin)
        try:
            logins.append(await s.sign_in(a.user, password))
            await asyncio.sleep(random.uniform(0, a.think))
            while not stop.is_set():
                reloads.append(await s.run(want=MARKER))
                try:
                    await asyncio.wait_for(stop.wait(), a.think)
                except TimeoutError:
                    pass
            await s.ws.close()
        except Exception as e:                        # count, keep the others going
            failures.append(f"session {i + 1}: {type(e).__name__} {str(e)[:200]}")

    tasks = [asyncio.create_task(one(i)) for i in range(a.sessions)]
    await asyncio.sleep(a.sessions * a.ramp + 5)
    print(f"READY signed_in={len(logins)} failed={len(failures)}", flush=True)
    await asyncio.sleep(a.hold)
    stop.set()
    await asyncio.gather(*tasks)
    for label, xs in (("sign-in render", logins), ("reload", reloads)):
        if xs:
            print(f"{label}: n={len(xs)} median={statistics.median(xs):.2f}s p95={pct(xs, 0.95):.2f}s max={max(xs):.2f}s")
    print(f"sessions={a.sessions} failed={len(failures)}")
    print("\n".join(failures[:5]))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
