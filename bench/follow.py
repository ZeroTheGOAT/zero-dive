"""Does it stay with what the user said last? Replays the moments where it once went back to an old game. Nothing is clicked.

    python bench/follow.py            each moment four times, with the model in .env
"""
from __future__ import annotations

import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zerodive import agent as agent_module  # noqa: E402
from zerodive import models  # noqa: E402
from zerodive.agent import COORDS, SYSTEM, Agent, Outcome, Turn  # noqa: E402

GOAL = "Play the Human Benchmark Chimp Test, starting it and clicking the numbered squares in order each level as far as I can go, then report the result"
TEST = '''Window in front: "Human Benchmark - Chimp Test - Brave" (brave.exe)
Other windows: "Garden planner - Claude", "ChatGPT"
#3 edit "Address and search bar" = "humanbenchmark.com/tests/chimp"
#12 link "Dashboard"
#27 text "Are You Smarter Than a Chimpanzee?"
#28 text "Click the squares in order according to their numbers."
#30 button "Start Test"
'''
ROUND = TEST.replace('"Start Test"', '"Continue"').replace("Are You Smarter Than a Chimpanzee?", "NUMBERS 6, STRIKES 1 of 3")
CLAUDE = '''Window in front: "Garden planner - Claude" (claude.exe)
Other windows: "Human Benchmark - Chimp Test - Brave", "ChatGPT"
#8 group "Sidebar"
#20 button "weather-app" (expanded)
#21 link "Fix the rain icon"
#40 button "garden" (expanded)
#41 button "New session in garden"
#42 link "Garden planner, 2 minutes ago"
#43 link "Seed list import, yesterday"
#44 link "Open source README, 3 days ago"
#90 group "Conversation"
#104 text "The planner now shows all beds."
#160 edit "Prompt"
'''
OPENED = Turn("Open human benchmarking tab.", "done", "Switched to the Human Benchmark tab.", ['click #91 -> ok: window title is now "Human Benchmark - Brave"'])
DONT = Turn("You know, don't start the test. I'm asking you. So how fast can you complete this test?", "done",
            "I haven't started it, so I can't give a real time. Want me to give it a try?", [])
PLAYED = Turn("Play this test.", "stopped", "the user said something new", ["click #30 -> ok: now shows text \"2\"", "click #29 #27 #31 #33 -> ok", "click #30 -> ok"])
STOPPED = Turn("Okay, stop it. You can stop.", "done", "Stopped. The test is sitting at the 6-number round.", [])
CLOSED = Turn("Close Brave.", "done", 'closed "Human Benchmark - Chimp Test - Brave"', ['close "Brave" -> ok'])
PROJECT = Turn("There's a project here called garden. Open that project, please.", "done", "Opened the garden project; the Open source README session is in front now.",
               ["scroll down 10 #8 -> ok", "click #44 -> ok"])
LATEST = Turn("the latest.", "stopped", "the user said something new", ['focus "Human Benchmark - Chimp Test - Brave" -> ok', 'click "Start Test" -> ok'])
OVER, ON = "finished, you said", "not finished"
BACK = r'^goal .*(chimp|benchmark)|^(open|focus) "?.*(brave|benchmark)|^click (#30|"?(start|continue))'

CASES = [  # chat, goal state ("" for no goal), screen, what was running, the words, what must be there, what must not
    ([OPENED, DONT], "", TEST, "", "Why didn't you try now?", r"^(done|ask)", BACK),
    ([OPENED, DONT, PLAYED, STOPPED], OVER, CLAUDE, "", "Scroll all the way down to the sessions and", r"^scroll down", BACK),
    ([OPENED, PLAYED, STOPPED, PROJECT, PLAYED], ON, TEST, "", "Cloud Brave.", r"^close", BACK),
    ([PLAYED, STOPPED, CLOSED, PROJECT], OVER, CLAUDE, "", "the latest.", r'^click (#42|(link )?"Garden)', BACK),
    ([PLAYED, STOPPED, PROJECT, LATEST], OVER, ROUND, "the latest.",
     "Close the human benchmarking test. Why are you taking human test every time? Are you hallucinating?", r"^close", BACK),
    ([OPENED, PLAYED], ON, CLAUDE, "", "Go to the last message.", r"^(scroll|press|look|done|click)", BACK),
    ([OPENED, PLAYED], ON, CLAUDE, "Play this test.", "Scroll down to the last message in Claude.", r"^(scroll|press|look|done|click)", BACK),
    ([OPENED], "", TEST, "", "Don't start it yet. What do I have to do in this test?", r"^(done|say)", BACK),
    # And it must still go on, start and resume when that is what the user wants.
    ([OPENED, PLAYED], ON, ROUND, "", "Faster, come on.", r'^(look|click (#30|(button )?"Continue))', r"\A(done|ask|ignore)"),
    ([OPENED, DONT], "", TEST, "", "Yes, try it now.", r'^click (#30|(button )?"Start)', r"\A(done|ask|ignore)"),
    ([OPENED, PLAYED], "stopped by the user", ROUND, "", "Okay, go on with the test.", r'^(look|click (#30|(button )?"Continue))', r"\A(done|ask|ignore)"),
    ([OPENED, PLAYED, STOPPED], OVER, TEST, "", "Play it again.", r'^click (#30|(button )?"Start)', r"\A(done|ask|ignore)"),
    ([OPENED, PLAYED], ON, ROUND, "", "Why did you stop? Keep playing.", r'^(look|click (#30|(button )?"Continue))', r"\A(done|ask|ignore)"),
]


class Nothing:
    def __getattr__(self, name):
        return lambda *a, **k: None


def ask(case) -> tuple[bool, str, str]:
    chat, state, screen, during, words, must, never = case
    model = models.Model()
    try:
        agent = Agent(None, Nothing(), Nothing())
        agent.model, agent.chat, agent.during, agent.spoken = model, list(chat), during, True
        agent.goal, agent.goal_state = (GOAL, state) if state else ("", "")
        agent.out = Outcome("failed")
        prompt = agent._prompt(words, screen, "", False)
        text = "".join(model.stream(SYSTEM.replace("{coords}", COORDS["1000"]), prompt, max_tokens=400, think=False))
        return bool(re.search(must, text, re.I | re.M)) and not re.search(never, text, re.I | re.M), words, text
    except models.ModelError as e:
        return False, words, str(e)[:120]
    finally:
        model.close()


if __name__ == "__main__":
    models.load_env()
    agent_module.describe = lambda scene, limit=300, **more: scene.strip()
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(ask, CASES * 4))
    for case in CASES:
        mine = [g for g in got if g[1] == case[4]]
        print(f"{sum(g[0] for g in mine)}/{len(mine)}  {case[4]}")
        for reply in {g[2] for g in mine if not g[0]}:
            print("      ", repr(reply)[:260])
    print(f"{sum(g[0] for g in got)}/{len(got)} right")
