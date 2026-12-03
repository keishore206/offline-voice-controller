"""Plans a command as a workflow, asks the user to approve it, then executes it step by step.

    command -> plan (rules / local AI) -> show + speak the workflow -> "Is this workflow correct?"
            -> yes: run it (risky steps still need a second spoken OK)
            -> no: cancel, nothing is touched
            -> a change ("change 3pm to 4pm", "no, open notepad instead"): re-plan and ask again
"""
from __future__ import annotations

import inspect
import json
import re
import time

from . import rules, workflow
from .safety import Guard, quiet_before_listening
from .tools import ToolBox, ToolError


class Declined(Exception):
    pass


class Events:
    """Hooks a display (the GUI) can implement. The console needs none of them."""

    def plan(self, command: str, lines: list[str], risky: list[bool], source: str) -> None: ...
    def question(self, kind: str) -> None: ...                # a question is about to be spoken
    def add_step(self, line: str) -> int: return -1          # a step the local AI adds while running
    def step(self, index: int, state: str, detail: str = "") -> None: ...  # running|ok|failed|cancelled
    def before_action(self, name: str, args: dict) -> None: ...
    def after_action(self, name: str, args: dict) -> None: ...
    def finished(self, ok: bool) -> None: ...
    def should_stop(self) -> bool: return False                # the user pressed Stop


class Agent:
    def __init__(self, cfg: dict, toolbox: ToolBox, guard: Guard, speaker, llm=None, events: Events | None = None,
                 memory=None):
        self.cfg = cfg
        self.tb = toolbox
        self.guard = guard
        self.speaker = speaker
        self.llm = llm
        self.events = events or Events()
        self.memory = memory
        self._current = -1

    def _llm_ready(self) -> bool:
        return bool(self.llm and self.cfg["llm"]["enabled"] and self.llm.available())

    # ------------------------------------------------------------------ planning
    def plan(self, command: str) -> tuple[list | None, str]:
        """Return (steps, source). steps=None with source 'live' means the AI works it out on screen."""
        planner = self.cfg["agent"]["planner"]
        remembered = self._from_memory(command)
        if remembered:
            return remembered
        steps = rules.plan(command) if planner in ("auto", "rules") else None
        if steps:
            return steps, "rule planner"
        if planner == "rules" or not self._llm_ready():
            return None, ""
        if planner == "auto":
            # Let the local LLM translate free-form speech into phrasing the rules understand.
            try:
                simple = self.llm.rewrite(command)
            except Exception as e:
                simple = ""
                print(f"  llm rewrite failed: {e}")
            if simple:
                print(f"  llm rewrite: {simple}")
                steps = self._tidy(rules.plan(simple))
                if steps:
                    return steps, "local AI + rule planner"
        try:
            steps = self._valid(self.llm.plan(command, self.tb.describe()))
        except Exception as e:
            print(f"  llm plan failed: {e}")
            steps = None
        if steps:
            return steps, "local AI"
        return None, "live"

    # ------------------------------------------------------------------ memory: routines, again, plans
    REPEAT = re.compile(r"^(?:do (?:that|it|this|the same(?: thing)?) (?:again|once more)|repeat(?: that| it| the last"
                        r" (?:task|one|command|workflow))?|again|one more time|same again|do it again please)$")

    def _from_memory(self, command: str):
        if not self.memory:
            return None
        c = rules.normalize(command).strip(" .")
        if self.REPEAT.match(c):
            last = self.memory.last()
            return (last[1], f"your last task ({last[0]})") if last else None
        name = re.sub(r"^(?:run|start|do|begin|play|open|switch to|activate)\s+(?:my\s+|the\s+)?", "", c)
        name = re.sub(r"\s+(?:routine|mode|workflow)$", "", name) if not self.memory.routine(name) else name
        for n in (c, name, name + " mode", name + " routine"):
            r = self.memory.routine(n)
            if r:
                return r[1], f"your routine '{n}'"
        steps = self.memory.plan(command)
        if steps:
            return steps, "remembered plan (you approved it before)"
        return None

    def memory_command(self, command: str) -> bool:
        """'save this as study mode' / 'list my routines' / 'forget study mode'. True if handled."""
        if not self.memory:
            return False
        c = rules.normalize(command).strip(" .")
        m = re.match(r"^(?:save|remember|store|keep)\s+(?:this|that|it|the last (?:task|workflow|one|command))\s+as\s+"
                     r"(?:a\s+|my\s+)?(?:routine\s+)?(?:called\s+|named\s+)?(?P<n>.+?)$", c)
        if m:
            last = self.memory.last()
            if not last:
                self.speaker.say("There's no finished task to save yet. Do a task first, then say save this as a name.")
                return True
            name = self.memory.save_routine(m["n"], *last)
            self.speaker.say(f"Saved {len(last[1])} step{'s' if len(last[1]) != 1 else ''} as {name}. "
                             f"Say {name} any time to run it.")
            return True
        if re.match(r"^(?:list|show|what are|tell me|read)\s+(?:all\s+)?(?:my\s+|the\s+)?(?:routines|saved tasks|"
                    r"shortcuts|saved routines)$", c):
            names = self.memory.routines()
            self.speaker.say("Your routines: " + ", ".join(names) + "." if names else
                             "You have no routines yet. Do a task, then say save this as a name.")
            return True
        m = re.match(r"^(?:delete|remove|forget)\s+(?:the\s+|my\s+)?(?:routine\s+)?(?P<n>.+?)(?:\s+routine)?$", c)
        if m and self.memory.routine(m["n"]):
            self.memory.delete_routine(m["n"])
            self.speaker.say(f"Okay, I forgot the routine {m['n']}.")
            return True
        return False

    def _valid(self, steps):
        """Keep an AI-made workflow only if every step is a real tool with real arguments."""
        out = []
        for name, args in steps or []:
            if name == "done":
                continue
            tool = self.tb.get(name)
            if tool is None:
                print(f"  llm plan rejected: unknown tool '{name}'")
                return None
            try:
                inspect.signature(tool.func).bind(**args)
            except TypeError as e:
                print(f"  llm plan rejected: {name} {e}")
                return None
            out.append((name, args))
        return self._tidy(out)

    @staticmethod
    def _tidy(steps):
        """Drop small-model slips: request words typed as text ("in notepad", "for me") and duplicates.
        A plan that would TYPE an action ("draw a house", "download it") is rejected outright."""
        if not steps:
            return steps
        out = []
        for name, args in steps:
            if name == "type_text":
                t = args.get("text", "").strip().lower()
                if re.match(r"(?:draw|sketch|download|select|choose|save|click|open|search|find|go to|play|"
                            r"delete|send|copy|paste|close)\b", t):
                    print(f"  rejected plan: it would type the action '{t}' instead of doing it")
                    return None
                if re.fullmatch(r"(?:(?:in|into|on|for|to)\s+)?(?:notepad|word|it|me|the app|this)", t):
                    continue
            if out and out[-1] == (name, args):
                continue
            out.append((name, args))
        return out

    def _risk(self, name: str, args: dict) -> str | None:
        tool = self.tb.get(name)
        return self.guard.check(tool, args, self.tb.ctx) if tool else None

    # ------------------------------------------------------------------ the approval loop
    def agree_on_workflow(self, command: str):
        """Plan, show, ask. Returns (command, steps, source) once approved, or None if cancelled."""
        for _ in range(4):
            t0 = time.time()
            steps, source = self.plan(command)
            if steps is None and source != "live":
                hint = "" if self.cfg["agent"]["planner"] == "rules" else \
                    " For free-form requests, start Ollama so the local AI can help."
                self.speaker.say(f"Sorry, I don't know how to do that yet.{hint}")
                return None
            if steps:
                lines = workflow.describe(steps)
                risky = [bool(self._risk(n, a)) for n, a in steps]
            else:
                lines = [f"Let the local AI work out \"{command}\" step by step on screen"]
                risky = [True]
            print(f"\n  WORKFLOW  ({source}, {(time.time() - t0) * 1000:.0f} ms)")
            for i, line in enumerate(lines, 1):
                print(f"    {i}. {line}{'   [will ask you again]' if risky[i - 1] else ''}")
            if steps:
                for i, (n, a) in enumerate(steps, 1):
                    print(f"       {i}) {n} {json.dumps(a)}")
            self.events.plan(command, lines, risky, source)

            if not self.cfg["agent"].get("confirm_workflow", True):
                return command, steps, source
            verdict, change = self._ask(lines, risky, live=not steps)
            if verdict == "yes":
                self.speaker.say("Okay, starting now.")
                return command, steps, source
            if verdict == "no":
                self.speaker.say("Okay, I cancelled it. Nothing was changed.")
                return None
            if verdict == "none":
                self.speaker.say("I didn't get an answer, so I cancelled it. Nothing was changed.")
                return None
            new = self._revise(command, change, steps)
            if not new:
                self.speaker.say("Sorry, I couldn't work out that change. Please tell me the whole task again.")
                return None
            print(f"  revised command: {new}")
            self.speaker.say("Okay, I updated the workflow.")
            command = new
        self.speaker.say("Let's start over. Please tell me the whole task again.")
        return None

    def _ask(self, lines: list[str], risky: list[bool], live: bool) -> tuple[str, str]:
        if live:
            intro = ("I don't have a fixed plan for this, so the local AI will work it out on the screen "
                     "step by step, and ask you before anything risky.")
        else:
            n = len(lines)
            intro = f"Here is the workflow, {n} step{'s' if n != 1 else ''}. {workflow.spoken(lines)}"
            if any(risky):
                intro += " I will ask you again before the risky step."
            if any("needs internet" in line for line in lines):
                online, why = self.tb.internet()
                if not online:
                    intro += f" Note: {why}, so the internet steps won't work right now."
        if self.tb.dry_run:
            intro += " Practice mode is on, so nothing will really happen."
        self.events.question("workflow")  # the display shows Yes/No now, so you can answer while I talk
        self.speaker.say(intro + " Is this workflow correct? Say yes to go ahead, no to cancel, "
                                 "or tell me what to change.")
        for attempt in range(2):
            quiet_before_listening(self.guard.listener, self.speaker)
            answer = self.guard.listener.listen("workflow correct? (yes / no / what to change) > ")
            verdict, change = workflow.classify_reply(answer, self.cfg)
            if verdict != "none":
                return verdict, change
            if attempt == 0:
                self.speaker.say("Sorry, I didn't catch that. Is the workflow correct?")
        return "none", ""

    def _revise(self, command: str, change: str, steps=None) -> str | None:
        new = workflow.apply_change(command, change, steps)  # "change 3pm to 4pm" - no model needed
        if new:
            return new
        if self._llm_ready():
            try:
                new = self.llm.revise(command, change)
            except Exception as e:
                print(f"  llm revise failed: {e}")
                new = ""
            if new:
                return new
            return change if len(change.split()) >= 2 else None  # probably a whole new task
        return change if rules.plan(change) else None  # the user restated the task

    # ------------------------------------------------------------------ execution
    def execute(self, name: str, args: dict) -> tuple[bool, str]:
        tool = self.tb.get(name)
        if tool is None:
            return False, f"unknown tool '{name}'"
        reason = self.guard.check(tool, args, self.tb.ctx)
        if reason and not self.guard.confirm(reason):
            raise Declined(reason)
        self.events.before_action(name, args)
        try:
            return True, tool.func(**args)
        except ToolError as e:
            return False, str(e)
        except TypeError as e:
            return False, f"bad arguments for {name}: {e}"
        except Exception as e:  # never let one failing step crash the assistant
            if type(e).__name__ == "FailSafeException":
                return False, ("safety stop: the mouse pointer is in a corner of the screen. "
                               "Move it away from the corner and try again")
            return False, f"{type(e).__name__}: {e}"
        finally:
            self.events.after_action(name, args)

    def handle(self, command: str) -> list[dict]:
        command = command.strip()
        history: list[dict] = []
        if not command:
            return history
        ok = False
        try:
            if self.memory_command(command):
                self.events.plan(command, ["Your routines (saved on this PC)"], [False], "your memory")
                self.events.step(0, "ok", "")
                ok = True
                return history
            agreed = self.agree_on_workflow(command)
            if agreed is None:
                history.append({"tool": "-", "args": {}, "ok": False, "observation": "user declined"})
                return history
            command, steps, source = agreed
            if steps:
                ok = self._run_plan(steps, history)
                if ok and self.memory and not self.tb.dry_run:
                    self.memory.remember_last(command, steps)
                    if "local AI" in source:  # approved + worked: next time no need to wait for the AI
                        self.memory.remember_plan(command, steps)
                elif not ok and self.memory and source.startswith("remembered"):
                    self.memory.forget_plan(command)  # it doesn't work any more: plan afresh next time
                if not ok and self.cfg["agent"]["planner"] == "auto" and self._llm_ready() \
                        and not self.events.should_stop() and self._ok_to_improvise(history[-1]["observation"]):
                    ok = self._run_llm(command, history)
            else:
                ok = self._run_llm(command, history)
        except Declined as e:
            stopped = str(e) == "stopped by the user"
            self.events.step(self._current, "cancelled", "you pressed Stop" if stopped else "you said no")
            if stopped:
                self.speaker.say("Okay, I stopped. Nothing more was done.")
            history.append({"tool": "-", "args": {}, "ok": False, "observation": "user declined"})
        finally:
            self.events.finished(ok)
        return history

    def _ok_to_improvise(self, problem: str) -> bool:
        """A step failed. Trying 'another way' means steps you never approved - so ask first."""
        self.events.question("retry")
        self.speaker.say(f"That step didn't work: {problem}. Should I let the local AI try another way? "
                         "It decides each step itself. Say yes to let it try, or no to stop here.")
        quiet_before_listening(self.guard.listener, self.speaker)
        answer = self.guard.listener.listen("try another way? (yes / no) > ")
        if workflow.classify_reply(answer, self.cfg)[0] == "yes":
            self.speaker.say("Okay, I'll look at the screen and try another way.")
            return True
        self.speaker.say("Okay, I stopped here.")
        return False

    def _narrate(self, i: int, n: int, name: str, args: dict) -> None:
        """Say what's happening while it happens (the voice runs alongside the work)."""
        if n < 2 or not self.cfg["tts"].get("narrate_steps", True):
            return
        line = workflow.say_step(workflow.describe_step(name, args))
        try:
            self.speaker.say(f"Step {i + 1}: {line}", narration=True)
        except TypeError:  # a simple speaker without narration support
            pass

    def _run_plan(self, steps, history: list[dict]) -> bool:
        for i, (name, args) in enumerate(steps):
            self._current = i
            if self.events.should_stop():
                raise Declined("stopped by the user")
            self._narrate(i, len(steps), name, args)
            self.events.step(i, "running")
            ok, obs = self.execute(name, args)
            history.append({"tool": name, "args": args, "ok": ok, "observation": obs})
            self.events.step(i, "ok" if ok else "failed", obs)
            print(f"    {'ok ' if ok else 'ERR'} {name}: {obs}")
            if not ok:
                if not self._llm_ready() or self.cfg["agent"]["planner"] != "auto":
                    self.speaker.say(f"I couldn't finish: {obs}.")
                return False
        self.speaker.say(self._summarize(history) + (
            " (Practice mode: nothing really happened on your PC.)" if self.tb.dry_run else ""))
        return True

    def _run_llm(self, command: str, history: list[dict]) -> bool:
        tool_text = self.tb.describe()
        repeats: dict[str, int] = {}
        for _ in range(int(self.cfg["agent"]["max_steps"])):
            if self.events.should_stop():
                raise Declined("stopped by the user")
            try:
                decision = self.llm.next_step(command, tool_text, self.tb.state(), history)
            except Exception as e:
                self.speaker.say(f"The local model had a problem: {e}")
                return False
            name, args = decision["tool"], decision["args"]
            print(f"  llm: {decision.get('thought', '')}\n    -> {name} {json.dumps(args)}")
            if name == "done":
                self.speaker.say(args.get("summary") or self._summarize(history))
                return True
            key = name + json.dumps(args, sort_keys=True)
            # Small models often redo a step that already worked; treat that as "finished".
            one_shot = {"open_file", "open_folder", "open_app", "find_file", "copy_table", "compose_message"}
            last_ok = next((h for h in reversed(history) if h["ok"]), None)
            if (name in one_shot and last_ok and last_ok["tool"] == name) or any(
                    h["ok"] and h["tool"] + json.dumps(h["args"], sort_keys=True) == key
                    for h in history if h["tool"] in one_shot):
                self.speaker.say(self._summarize(history))
                return True
            repeats[key] = repeats.get(key, 0) + 1
            if repeats[key] > 2:
                self.speaker.say("I'm going in circles, so I stopped. Please try rephrasing.")
                return False
            # Small models redo a step that already worked ("search mr.beast channel" x3): don't
            # run it again - tell the model it's done and make it pick something else.
            similar = [h for h in history if h["ok"] and h["tool"] == name and
                       json.dumps(h["args"], sort_keys=True) == json.dumps(args, sort_keys=True)]
            if similar:
                history.append({"tool": name, "args": args, "ok": False,
                                "observation": "ALREADY DONE - this exact step already worked. Do a different "
                                               "step (e.g. web_click on a result) or call done."})
                print("    skipped: already done")
                if sum(1 for h in history if h["observation"].startswith("ALREADY DONE")) >= 2:
                    self.speaker.say("I'm going in circles, so I stopped. Please try rephrasing.")
                    return False
                continue
            idx = self.events.add_step(workflow.describe_step(name, args))
            self._current = idx
            self.events.step(idx, "running")
            ok, obs = self.execute(name, args)
            history.append({"tool": name, "args": args, "ok": ok, "observation": obs})
            self.events.step(idx, "ok" if ok else "failed", obs)
            print(f"    {'ok ' if ok else 'ERR'} {obs[:300]}")
        self.speaker.say("I reached my step limit before finishing.")
        return False

    @staticmethod
    def _summarize(history: list[dict]) -> str:
        if history and history[-1]["ok"] and history[-1]["tool"] == "web_read":
            lines = history[-1]["observation"].splitlines()
            title = lines[0].replace("page:", "").strip() if lines else "the page"
            body = " ".join(lines[1:4])[:300]
            return f"This page is {title}. It starts with: {body}"
        if history and history[-1]["ok"] and history[-1]["tool"] == "read_screen":
            obs = history[-1]["observation"]
            first = obs.splitlines()[0].replace("active window:", "").strip()
            title = first.split(" - ")[0].strip() or "your screen"
            lines = max(0, len(obs.splitlines()) - 2)
            return f"I can see {title} in front, and I read {lines} lines of text on the screen."
        done = [h["observation"] for h in history if h["ok"] and h["tool"] not in ("wait", "read_screen", "say")]
        if not done:
            return "Done."
        text = "; ".join(done[-3:])
        return text[0].upper() + text[1:] + "."
