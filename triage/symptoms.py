"""Turns what the user is seeing into a ranked list of likely causes.

A cause is ranked by measured evidence first and by the user's answers second.
There are no percentages, because nothing here could justify one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

from .model import Finding, Severity, Step, TestResult


class Likelihood(IntEnum):
    RULED_OUT = 0
    POSSIBLE = 1
    SUSPECTED = 2
    FOUND = 3

    @property
    def word(self) -> str:
        return ("Looks fine", "Possible", "Fits your answers", "Evidence found")[self]


@dataclass(frozen=True)
class Cause:
    id: str
    title: str
    why: str
    checks: tuple[str, ...] = ()
    test: str = ""
    steps: tuple[Step, ...] = ()


@dataclass(frozen=True)
class Question:
    text: str
    options: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class Symptom:
    id: str
    title: str
    hint: str
    causes: tuple[str, ...]
    questions: tuple[Question, ...] = ()
    other_pc: bool = False


@dataclass
class Match:
    cause: Cause
    likelihood: Likelihood
    findings: list[Finding] = field(default_factory=list)
    unchecked: list[Finding] = field(default_factory=list)


CAUSES = {c.id: c for c in (
    Cause("busy", "Something is using the whole processor", "One busy program can slow everything else down.", ("cpu_load", "runaway")),
    Cause("low_memory", "Not enough memory for what's open", "The computer shuffles data to the drive and stutters.", ("memory", "memory_stall", "leak", "oom", "no_swap")),
    Cause("heat", "It is getting too hot", "A hot processor slows down, and switches off if that isn't enough.", ("heat", "throttle", "fan"), "cpu",
          (Step("Feel for warm air at the vents. Weak airflow means dust or a dying fan"),)),
    Cause("drive_failing", "The drive is failing", "A failing drive freezes the system, loses files and gets slower.", ("smart", "disk_errors", "filesystem", "readonly"), "disk"),
    Cause("drive_slow", "The drive can't keep up", "Hard disks and worn SSDs are the usual reason older machines feel slow.", ("disk_busy",), "disk",
          (Step("If it's a hard disk, moving to an SSD is the best upgrade you can make"),)),
    Cause("drive_full", "The drive is full", "Programs can't save and updates fail.", ("space", "inodes")),
    Cause("bad_memory", "A memory module is faulty", "Bad memory causes random crashes that never look the same twice.", ("hardware", "crashes"), "memory",
          (Step("Take out one module at a time and see whether the crashes stop"),)),
    Cause("software", "A program or an update is broken", "If it's always the same program, the hardware is probably fine.", ("crashes", "services", "restart")),
    Cause("graphics", "The graphics chip or its driver is crashing", "Causes black screens, glitches and freezes in games.", ("gpu_hang", "gpu_heat")),
    Cause("power", "The power supply or battery is giving out", "Power dips switch a computer off instantly, with no message.", ("battery_wear", "battery_low", "shutdown"), "cpu",
          (Step("On a laptop, try with only the charger. On a desktop, try another power supply"),)),
    Cause("worn_battery", "The battery is worn out", "Batteries lose capacity with every charge.", ("battery_wear",)),
    Cause("charger", "The charger or charging port is faulty", "The battery drains or charges very slowly while plugged in.", ("battery_low",), "",
          (Step("Wiggle the plug gently. If charging cuts in and out, the port or cable is worn"),)),
    Cause("background", "Something is working in the background", "It keeps the fan running and drains the battery.", ("cpu_load", "runaway")),
    Cause("weak_wifi", "The Wi-Fi signal is weak", "Distance and walls cost speed and cause dropouts.", ("wifi",), "network"),
    Cause("no_link", "The computer isn't connected to the router", "Without a route to the router, nothing else can work.", ("network", "net_errors"), "network"),
    Cause("isp", "The router or internet provider has a problem", "Then other devices on the same network are affected too.", ("network",), "network",
          (Step("Check whether your phone works on the same Wi-Fi"), Step("Unplug the router for 30 seconds"))),
    Cause("dns", "Names of websites can't be looked up", "You're connected, but addresses such as example.com don't resolve.", (), "network",
          (Step("Try 1.1.1.1 or 9.9.9.9 as the DNS server"),)),
    Cause("clock_wrong", "The clock is wrong", "Secure websites refuse to load when the date is off.", ("clock",)),
    Cause("panel", "The screen itself is damaged", "Dead pixels, lines and stains that show up in every program.", (), "display",
          (Step("Connect another screen. If that one is fine, the panel or its cable is at fault"),)),
    Cause("screen_cable", "The screen cable is loose or worn", "The picture flickers or changes when you move the lid or cable.", (), "display",
          (Step("Move the lid slowly. If the picture changes, the hinge cable is worn"), Step("On a desktop, swap the cable and try another port"))),
    Cause("keys", "Keys are stuck, dirty or broken", "A stuck key can look like a software fault.", (), "keyboard",
          (Step("Plug in a USB keyboard. If that one works, the fault is in the built-in one"),)),
    Cause("speakers", "A speaker is broken or muted", "The test plays each side separately.", (), "sound",
          (Step("Check that the right output is selected and not muted"), Step("Try headphones. If they work, the speakers are at fault"))),
    Cause("fan_noise", "The fan is dirty or its bearing is worn", "Dust makes it work harder. Rattling means the bearing.", ("fan", "heat"), "cpu",
          (Step("Clean the fan. Replace it if it still rattles"),)),
    Cause("clicking", "A hard disk is dying", "Repeated clicking is the drive failing to read. Every hour of use makes it worse.", ("smart", "disk_errors"), "",
          (Step("Switch the computer off now and get the data copied before using it again"),)),
    Cause("usb_fault", "A USB port or device is faulty", "One bad device can disturb the others.", ("usb",), "",
          (Step("Unplug everything, then add devices back one at a time"),)),
    Cause("no_power", "No power is reaching the computer", "Nothing at all happens when you press the button.", (), "",
          (Step("Try another wall socket and another charger or power cable"),
           Step("Laptop: unplug it, hold the power button for 30 seconds, then try with only the charger"),
           Step("Desktop: check the switch on the back of the power supply"))),
    Cause("post_memory", "Memory is loose or faulty", "The most common reason for beeps or a black screen at startup.", (), "",
          (Step("Take the memory out and push it back in until it clicks"), Step("Try each module alone, in each slot"))),
    Cause("post_display", "The picture isn't reaching the screen", "The computer runs, but you can't see it.", (), "",
          (Step("Shine a torch at the screen. A faint picture means the backlight is broken"),
           Step("Connect another screen, plugged into the graphics card and not the motherboard"))),
    Cause("post_board", "The motherboard or processor is faulty", "Likely only when everything above is ruled out.", (), "",
          (Step("Count the beeps or blinks and look the pattern up for that model"),
           Step("Start with only the processor, one memory module and power connected"))),
    Cause("boot_drive", "The system can't start from the drive", "The maker's logo appears, then an error or a black screen.", (), "",
          (Step("Check in the BIOS that the drive is listed and first in the boot order"),
           Step("Start from a live USB stick. If that works, repair or reinstall the system"))),
)}

SYMPTOMS = (
    Symptom("slow", "It's slow", "Programs take ages to open or respond", ("busy", "low_memory", "drive_slow", "heat", "drive_failing", "drive_full"), (
        Question("When is it slow?", (("All the time", ("drive_slow", "low_memory")), ("After a while", ("heat", "low_memory")),
                                     ("In games or heavy work", ("heat", "busy")), ("When opening or saving", ("drive_slow", "drive_failing")))),
        Question("Does the fan get loud?", (("Yes", ("busy", "heat")), ("No", ("drive_slow",)), ("Not sure", ()))))),
    Symptom("shuts_off", "It switches off or restarts", "Without warning, sometimes in the middle of work", ("heat", "power", "bad_memory", "drive_failing", "graphics"), (
        Question("When does it happen?", (("Under heavy load", ("heat", "power")), ("On battery only", ("power",)),
                                          ("At random", ("bad_memory", "power")), ("When I move it", ("power",)))),
        Question("Is the case hot when it happens?", (("Yes", ("heat",)), ("No", ("power", "bad_memory")), ("Not sure", ()))))),
    Symptom("freezes", "It freezes", "The picture stays, but nothing reacts", ("low_memory", "drive_failing", "graphics", "bad_memory", "heat"), (
        Question("Does it recover?", (("After some seconds", ("low_memory", "drive_failing")), ("Never, I have to force it off", ("graphics", "bad_memory")))),
        Question("Does the mouse pointer still move?", (("Yes", ("low_memory", "drive_failing")), ("No", ("graphics", "bad_memory")), ("Not sure", ()))))),
    Symptom("programs_crash", "Programs crash", "Windows vanish or show errors", ("software", "low_memory", "bad_memory", "drive_full", "drive_failing"), (
        Question("Which programs?", (("Always the same one", ("software",)), ("All sorts", ("bad_memory", "low_memory")), ("Only games", ("software",)))),)),
    Symptom("hot", "It's hot or loud", "The fan never rests or the case burns", ("heat", "background", "fan_noise"), (
        Question("What does it sound like?", (("Rushing air", ("heat", "background")), ("Rattling or grinding", ("fan_noise",)), ("Silent but hot", ("heat", "fan_noise")))),)),
    Symptom("battery", "The battery doesn't last", "Drains fast or won't charge", ("worn_battery", "background", "charger"), (
        Question("What happens?", (("It empties quickly", ("worn_battery", "background")), ("It dies with charge left", ("worn_battery",)),
                                   ("It won't charge", ("charger",)), ("It drains while plugged in", ("charger",)))),)),
    Symptom("internet", "The internet is bad", "Slow, dropping out or gone", ("weak_wifi", "no_link", "isp", "dns", "clock_wrong"), (
        Question("Do other devices work?", (("Yes", ("weak_wifi", "no_link", "dns")), ("No, they fail too", ("isp",)), ("Not sure", ()))),
        Question("What's wrong with it?", (("Nothing loads", ("no_link", "isp", "dns")), ("It's slow", ("weak_wifi",)), ("It keeps dropping", ("weak_wifi", "isp")))))),
    Symptom("storage", "Files or drives", "No space, missing files or save errors", ("drive_full", "drive_failing", "clicking", "usb_fault"), (
        Question("What do you notice?", (("No space left", ("drive_full",)), ("Files are damaged or missing", ("drive_failing",)),
                                         ("The drive clicks", ("clicking", "drive_failing")), ("An external drive drops out", ("usb_fault",)))),)),
    Symptom("screen", "The screen looks wrong", "Flicker, lines, spots or glitches", ("graphics", "panel", "screen_cable"), (
        Question("What does it look like?", (("Fixed spots or lines", ("panel",)), ("Flickers when I move it", ("screen_cable",)), ("Glitches or black in games", ("graphics",)))),)),
    Symptom("input", "Keyboard, sound or USB", "Keys, speakers or devices misbehave", ("keys", "speakers", "usb_fault"), (
        Question("Which one?", (("Keyboard", ("keys",)), ("Sound", ("speakers",)), ("A USB device", ("usb_fault",)))),)),
    Symptom("wont_start", "Another PC won't start", "A guide for a computer Triage can't run on",
            ("no_power", "post_memory", "post_display", "boot_drive", "clicking", "post_board"), (
        Question("What happens when you press the power button?", (
            ("Nothing at all", ("no_power",)), ("It beeps or blinks", ("post_memory", "post_board")),
            ("Fans spin, screen stays black", ("post_display", "post_memory")), ("A logo, then an error", ("boot_drive",)),
            ("It clicks", ("clicking",)))),), other_pc=True),
)


TEST_CAUSES = {
    "cpu": ("heat", "fan_noise"), "memory": ("bad_memory",), "disk": ("drive_failing", "drive_slow"),
    "network": ("weak_wifi", "no_link", "isp", "dns"), "display": ("panel", "screen_cable"), "keyboard": ("keys",), "sound": ("speakers",),
}


def rank(symptom: Symptom, answers: dict[int, int], findings: list[Finding],
         tests: dict[str, TestResult] | None = None) -> list[Match]:
    """Orders the symptom's causes. `answers` maps question index to option index."""
    by_id = {} if symptom.other_pc else {finding.id: finding for finding in findings}
    tests = {} if symptom.other_pc else tests or {}
    votes: dict[str, int] = {}
    for question, option in answers.items():
        for cause in symptom.questions[question].options[option][1]:
            votes[cause] = votes.get(cause, 0) + 1

    matches = []
    for order, cause_id in enumerate(symptom.causes):
        cause = CAUSES[cause_id]
        related = [by_id[check] for check in cause.checks if check in by_id]
        firing = [f for f in related if f.severity >= Severity.WARN]
        unknown = [f for f in related if f.severity == Severity.UNKNOWN]
        tested = tests.get(cause.test) if cause_id in TEST_CAUSES.get(cause.test, ()) else None
        if tested and tested.severity >= Severity.WARN:
            firing.append(Finding("tests", tested.severity, tested.headline, evidence=tested.details, page="tests", area="Hardware tests"))
        if firing:
            likelihood = Likelihood.FOUND
        elif votes.get(cause_id):
            likelihood = Likelihood.SUSPECTED
        elif (related or tested) and not unknown and (tested or not cause.test):
            likelihood = Likelihood.RULED_OUT
        else:
            likelihood = Likelihood.POSSIBLE
        severity = max((f.severity for f in firing), default=Severity.OK)
        matches.append(((-likelihood, -severity, -votes.get(cause_id, 0), order), Match(cause, likelihood, firing, unknown)))
    return [match for _, match in sorted(matches, key=lambda m: m[0])]
